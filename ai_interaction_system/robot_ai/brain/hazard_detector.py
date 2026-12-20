"""远距离非标突发路障低延迟识别与预警引擎（针对未被导航收录的山体滑坡、路面横倒树木、落石塌方、深积水等长尾风险）."""

from __future__ import annotations

import base64
import gc
import json
import logging
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from robot_ai.brain.llm_providers import MultiProviderAIEngine, extract_json_object
from robot_ai.net_utils import urlopen_smart
from robot_ai.protocol.schemas import Emotion, LLMIntentOutput, LightMode

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_EDGE_MODEL_SEARCH_DIRS = (
    _PROJECT_ROOT / "assets" / "edge_models",
    _PROJECT_ROOT / "models",
)


HAZARD_CATALOG: Dict[str, Dict[str, Any]] = {
    "landslide": {
        "label_zh": "山体滑坡/泥石流",
        "severity": "critical",
        "short_alert": "高危预警！前方远处疑似发生山体滑坡阻断道路，请立刻提前松油门减速，切勿强行通过！",
        "light_color": "#FF1E00",
    },
    "fallen_tree": {
        "label_zh": "横倒路面树木",
        "severity": "critical",
        "short_alert": "紧急提醒！前方远处路面横倒树木占据车道，请立即提前减速并注意观察避让！",
        "light_color": "#FF2A00",
    },
    "rockfall": {
        "label_zh": "路面落石/塌方",
        "severity": "critical",
        "short_alert": "注意前方！远处路面检测到疑似塌方落石障碍，请提前减速靠安全车道谨慎通行！",
        "light_color": "#FF3B00",
    },
    "flooded_road": {
        "label_zh": "深积水/漫水断路",
        "severity": "high",
        "short_alert": "前方远处路面疑似存在大面积深积水，燃油车涉水易熄火，请提前减速评估绕行！",
        "light_color": "#FF7A00",
    },
    "road_work": {
        "label_zh": "未标注临时施工封道",
        "severity": "medium",
        "short_alert": "提醒！前方远处出现临时施工锥桶与并道标志，请提前降速变道！",
        "light_color": "#FFA600",
    },
    "animal_crossing": {
        "label_zh": "牲畜/野生动物穿行",
        "severity": "high",
        "short_alert": "小心！前方远处路面有动物穿行，请提前减速勿鸣笛惊吓！",
        "light_color": "#FF6A00",
    },
    "clear": {
        "label_zh": "道路畅通无异常",
        "severity": "none",
        "short_alert": "前方远处视野开阔，未发现明显非标突发障碍，请保持安全车距平稳行驶。",
        "light_color": "#00FFB2",
    },
}


# 专为低延迟远距离路障识别优化的极简结构化视觉提示词（配合 GX10 LoRA 微调 MiniCPM-V 效果最佳）
HAZARD_SYSTEM_PROMPT = """你是车载远距离非标路障极速检测模型（MiniCPM-V LoRA 专精版）。
输入是车头前挡风玻璃后置镜头裁剪的远方道路视界 ROI 画面。
请以极低延迟判断是否存在未被导航收录的突发危险：
- landslide: 山体滑坡/泥石流
- fallen_tree: 横在路面的倒伏树木/粗树枝
- rockfall: 塌方落石/大块散落碎石
- flooded_road: 深积水/道路漫水
- road_work: 临时施工/封路锥桶
- animal_crossing: 牲畜/动物横穿路面
- clear: 正常道路无上述突发危险

必须且只能输出极简 JSON（不超过 60 字）：
{"hazard":"landslide|fallen_tree|rockfall|flooded_road|road_work|animal_crossing|clear","severity":"critical|high|medium|none","distance_zone":"far|mid|near","confidence":0.92,"detail":"一句话简述位置与建议"}
"""


@dataclass
class HazardScanResult:
    hazard: str
    label_zh: str
    severity: str  # critical | high | medium | none
    distance_zone: str
    confidence: float
    detail: str
    latency_ms: int
    engine: str
    timestamp: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _extract_horizon_roi_bgr(jpeg_bytes: bytes, target_width: int = 384) -> Any:
    """一次性解码并裁剪远方道路视界 ROI（BGR 矩阵），供端侧 ONNX 零二次编解码直接推理."""
    if not jpeg_bytes:
        return None
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore

        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return None
        if len(jpeg_bytes) < 512:
            return img
        h, w = img.shape[:2]
        roi = img[int(h * 0.22) : int(h * 0.78), int(w * 0.08) : int(w * 0.92)]
        rh, rw = roi.shape[:2]
        if rw > target_width and rw > 0:
            scale = target_width / float(rw)
            roi = cv2.resize(roi, (target_width, max(64, int(rh * scale))), interpolation=cv2.INTER_AREA)
        return roi
    except Exception:
        return None


def crop_distant_horizon_roi(jpeg_bytes: bytes, target_width: int = 384) -> bytes:
    """阶段一低延迟加速：裁剪远处道路视界 ROI（y: 22%~78%, x: 8%~92%）并压缩体积，显著降低 VLM 视觉 Token 与传输延迟."""
    if not jpeg_bytes or len(jpeg_bytes) < 512:
        return jpeg_bytes
    try:
        import cv2  # type: ignore

        roi = _extract_horizon_roi_bgr(jpeg_bytes, target_width=target_width)
        if roi is None:
            return jpeg_bytes
        ok, enc = cv2.imencode(".jpg", roi, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
        return bytes(enc.tobytes()) if ok else jpeg_bytes
    except Exception:
        return jpeg_bytes


class LocalEdgeHazardClassifier:
    """松果 CAM 单机 100% 离线轻量化 7 类路障推理引擎（OpenCV cv2.dnn ONNX，零超算/零网络依赖）."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._net: Any = None
        self._meta: Dict[str, Any] = {}
        self._model_path: Optional[Path] = None
        self._load_attempted = False
        self._last_used_mono: float = 0.0
        self._img_size: int = 224
        self._mean: Any = None
        self._std: Any = None
        self._classes: List[str] = [
            "landslide", "fallen_tree", "rockfall", "flooded_road", "road_work", "animal_crossing", "clear"
        ]
        self._danger_thr: float = 0.52
        self._arch: str = "edge_onnx"

    def _find_model_files(self) -> Tuple[Optional[Path], Optional[Path]]:
        for base in _EDGE_MODEL_SEARCH_DIRS:
            onnx_p = base / "hazard_edge_v1.onnx"
            meta_p = base / "hazard_edge_v1.json"
            if onnx_p.exists():
                return onnx_p, (meta_p if meta_p.exists() else None)
        return None, None

    def _ensure_loaded(self) -> bool:
        if self._net is not None:
            return True
        if self._load_attempted:
            return False
        with self._lock:
            if self._net is not None:
                return True
            self._load_attempted = True
            onnx_p, meta_p = self._find_model_files()
            if onnx_p is None:
                return False
            try:
                import cv2  # type: ignore
                import numpy as np  # type: ignore

                try:
                    cv2.setNumThreads(1)  # 板端 CPU/内存受限，单线程推理
                except Exception:
                    pass
                self._net = cv2.dnn.readNetFromONNX(str(onnx_p))
                self._last_used_mono = time.monotonic()
                self._model_path = onnx_p
                if meta_p is not None:
                    self._meta = json.loads(meta_p.read_text(encoding="utf-8"))
                self._img_size = int(self._meta.get("img_size", 224))
                self._mean = np.array(self._meta.get("mean", [0.485, 0.456, 0.406]), dtype=np.float32)
                self._std = np.array(self._meta.get("std", [0.229, 0.224, 0.225]), dtype=np.float32)
                self._classes = list(
                    self._meta.get(
                        "classes",
                        ["landslide", "fallen_tree", "rockfall", "flooded_road", "road_work", "animal_crossing", "clear"],
                    )
                )
                self._danger_thr = float(self._meta.get("danger_threshold", 0.52))
                self._arch = str(self._meta.get("arch", "edge_onnx"))
                logger.info(
                    "松果本机离线端侧路障模型已加载: %s (arch=%s)",
                    onnx_p.name,
                    self._arch,
                )
                return True
            except Exception as exc:
                logger.warning("加载本机端侧路障模型失败: %s", exc)
                self._net = None
                return False

    def is_available(self) -> bool:
        return self._ensure_loaded()

    def maybe_unload_idle(self, idle_sec: float = 120.0, patrol_enabled: bool = False) -> bool:
        """巡检关闭且 idle_sec 内无扫描时释放 DNN 会话；巡检开启时永不卸载；下次扫描自动重载."""
        if patrol_enabled or self._net is None:
            return False
        if time.monotonic() - self._last_used_mono < idle_sec:
            return False
        with self._lock:
            if self._net is None:
                return False
            self._net = None
            self._load_attempted = False
        gc.collect()
        logger.info("本机端侧路障模型空闲已释放")
        return True

    def get_info(self) -> Dict[str, Any]:
        onnx_p, meta_p = self._find_model_files()
        installed = onnx_p is not None and onnx_p.exists()
        meta: Dict[str, Any] = dict(self._meta)
        if not meta and meta_p is not None and meta_p.exists():
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        size_mb = round(onnx_p.stat().st_size / (1024 * 1024), 2) if installed and onnx_p else 0.0
        metrics = meta.get("metrics", {}) if isinstance(meta.get("metrics"), dict) else {}
        return {
            "installed": installed,
            "loaded": self._net is not None,
            "model_file": onnx_p.name if onnx_p else "",
            "arch": str(meta.get("arch", "onnx" if installed else "")),
            "img_size": int(meta.get("img_size", 288 if installed else 224)),
            "size_mb": size_mb,
            "accuracy_7class": metrics.get("accuracy_7class"),
            "danger_recall": metrics.get("danger_recall"),
            "false_alarm_rate": metrics.get("false_alarm_rate"),
        }

    def predict(self, roi_jpeg: bytes, bgr: Any = None) -> Optional[HazardScanResult]:
        if (not roi_jpeg and bgr is None) or not self._ensure_loaded():
            return None
        t0 = time.perf_counter()
        self._last_used_mono = time.monotonic()
        try:
            import cv2  # type: ignore
            import numpy as np  # type: ignore

            if bgr is None:
                arr = np.frombuffer(roi_jpeg, dtype=np.uint8)
                bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if bgr is None:
                return None

            img_size = self._img_size
            mean = self._mean if self._mean is not None else np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = self._std if self._std is not None else np.array([0.229, 0.224, 0.225], dtype=np.float32)
            classes = self._classes
            danger_thr = self._danger_thr

            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            resized = cv2.resize(rgb, (img_size, img_size), interpolation=cv2.INTER_AREA)
            x = resized.astype(np.float32) / 255.0
            x = (x - mean) / std
            blob = np.transpose(x, (2, 0, 1))[np.newaxis, :, :, :].astype(np.float32)

            with self._lock:
                self._net.setInput(blob)
                logits = self._net.forward().reshape(-1).astype(np.float32)

            logits = logits - float(np.max(logits))
            probs = np.exp(logits)
            probs = probs / float(np.sum(probs))

            top_idx = int(np.argmax(probs))
            top_prob = float(probs[top_idx])
            pred_key = classes[top_idx] if top_idx < len(classes) else "clear"

            # 若最高类为危险但置信度未达阈值，保守判定为 clear 防误报
            if pred_key != "clear" and top_prob < danger_thr:
                clear_idx = classes.index("clear") if "clear" in classes else -1
                clear_prob = float(probs[clear_idx]) if clear_idx >= 0 else (1.0 - top_prob)
                pred_key = "clear"
                top_prob = max(clear_prob, 0.55)

            if pred_key not in HAZARD_CATALOG:
                pred_key = "clear"

            meta = HAZARD_CATALOG[pred_key]
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            return HazardScanResult(
                hazard=pred_key,
                label_zh=meta["label_zh"],
                severity=meta["severity"],
                distance_zone="far",
                confidence=round(top_prob, 3),
                detail=meta["short_alert"],
                latency_ms=latency_ms,
                engine=f"pinecam_local:{self._arch}",
                timestamp=time.time(),
            )
        except Exception as exc:
            logger.warning("本机端侧路障推理异常: %s", exc)
            return None


VALID_HAZARD_ENGINE_MODES = ("local_first", "local_only", "hybrid", "vlm_first")


class DistantHazardDetector:
    """两阶段远距离非标路障预警器（支持松果本机离线模型 / 联网微调 MiniCPM-V / 双引擎协同自由切换）."""

    def __init__(self, llm_engine: MultiProviderAIEngine, engine_mode: str = "local_first") -> None:
        self.llm_engine = llm_engine
        self.local_edge = LocalEdgeHazardClassifier()
        self.engine_mode: str = engine_mode if engine_mode in VALID_HAZARD_ENGINE_MODES else "local_first"

    def set_engine_mode(self, mode: str) -> str:
        m = str(mode or "").strip().lower()
        if m in VALID_HAZARD_ENGINE_MODES:
            self.engine_mode = m
        return self.engine_mode

    def maybe_unload_idle(self, patrol_enabled: bool = False, idle_sec: float = 120.0) -> bool:
        return self.local_edge.maybe_unload_idle(idle_sec=idle_sec, patrol_enabled=patrol_enabled)

    def get_status(self) -> Dict[str, Any]:
        return {
            "engine_mode": self.engine_mode,
            "local_model": self.local_edge.get_info(),
        }

    def _scan_via_vlm(self, roi_jpeg: bytes, t0: float) -> Optional[HazardScanResult]:
        candidates = self.llm_engine._build_candidate_chain(require_vision=True)
        if not roi_jpeg or not candidates:
            return None
        img_b64 = base64.b64encode(roi_jpeg).decode("ascii")
        messages = [
            {"role": "system", "content": HAZARD_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "快速检测前方远处路面是否有山体滑坡、倒树、落石等突发障碍，输出JSON。"},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
                ],
            },
        ]
        for provider in candidates:
            try:
                payload = {
                    "model": provider.vision_model,
                    "messages": messages,
                    "temperature": 0.1,
                    "max_tokens": 110,
                }
                headers = {"Content-Type": "application/json"}
                if provider.api_key:
                    headers["Authorization"] = f"Bearer {provider.api_key}"
                req = urllib.request.Request(
                    f"{provider.base_url}/chat/completions",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                # 突发预警兼顾本地 GX10/云端 VLM 视觉推理耗时，避免临界 4s 误超时
                with urlopen_smart(req, timeout=min(12.0, max(8.5, provider.timeout_sec))) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                content = str(data["choices"][0]["message"]["content"])
                parsed = extract_json_object(content) or {}
                h_key = str(parsed.get("hazard", "clear")).strip().lower()
                if "animal_crossing" in h_key:
                    h_key = "animal_crossing"
                if h_key not in HAZARD_CATALOG:
                    h_key = "clear"
                meta = HAZARD_CATALOG[h_key]
                latency = int((time.perf_counter() - t0) * 1000)
                return HazardScanResult(
                    hazard=h_key,
                    label_zh=meta["label_zh"],
                    severity=str(parsed.get("severity", meta["severity"])),
                    distance_zone=str(parsed.get("distance_zone", "far")),
                    confidence=float(parsed.get("confidence", 0.88)),
                    detail=str(parsed.get("detail", meta["short_alert"])).strip() or meta["short_alert"],
                    latency_ms=latency,
                    engine=f"hazard_vlm:{provider.provider_id}:{provider.vision_model}",
                    timestamp=time.time(),
                )
            except Exception as exc:
                logger.warning("远距路障 VLM [%s] 扫描失败，回退下一顺位: %s", provider.provider_id, exc)
        return None

    def scan_frame(
        self,
        jpeg_bytes: Optional[bytes],
        simulated_hazard: Optional[str] = None,
    ) -> HazardScanResult:
        """执行一次远距离突发路障扫描（支持本机离线模型、微调 MiniCPM-V 服务器与双引擎协同模式）."""
        t0 = time.perf_counter()

        # 展台快速验证模式（用于演示未接入真实滑坡画面时的声光+语音+手账联动闭环）
        if simulated_hazard and simulated_hazard in HAZARD_CATALOG:
            meta = HAZARD_CATALOG[simulated_hazard]
            latency = max(12, int((time.perf_counter() - t0) * 1000))
            return HazardScanResult(
                hazard=simulated_hazard,
                label_zh=meta["label_zh"],
                severity=meta["severity"],
                distance_zone="far",
                confidence=0.96 if simulated_hazard != "clear" else 0.99,
                detail=meta["short_alert"],
                latency_ms=latency,
                engine="hazard_vlm:lora_sim",
                timestamp=time.time(),
            )

        raw_jpeg = jpeg_bytes or b""
        mode = self.engine_mode
        roi_jpeg_cache: Optional[bytes] = None
        roi_bgr_cache: Any = None
        roi_bgr_loaded = False

        def _get_roi_bgr() -> Any:
            nonlocal roi_bgr_cache, roi_bgr_loaded
            if not roi_bgr_loaded:
                roi_bgr_loaded = True
                roi_bgr_cache = _extract_horizon_roi_bgr(raw_jpeg)
            return roi_bgr_cache

        def _get_roi_jpeg() -> bytes:
            nonlocal roi_jpeg_cache
            if roi_jpeg_cache is None:
                roi_jpeg_cache = crop_distant_horizon_roi(raw_jpeg)
            return roi_jpeg_cache

        if mode == "vlm_first":
            vlm_res = self._scan_via_vlm(_get_roi_jpeg(), t0)
            if vlm_res is not None:
                return vlm_res
            if raw_jpeg and self.local_edge.is_available():
                local_res = self.local_edge.predict(raw_jpeg, bgr=_get_roi_bgr())
                if local_res is not None:
                    return local_res
        elif mode == "hybrid":
            local_res = (
                self.local_edge.predict(raw_jpeg, bgr=_get_roi_bgr())
                if (raw_jpeg and self.local_edge.is_available())
                else None
            )
            if local_res is not None:
                if local_res.hazard != "clear":
                    vlm_res = self._scan_via_vlm(_get_roi_jpeg(), t0)
                    if vlm_res is not None:
                        vlm_res.engine = f"hybrid:{local_res.engine}+{vlm_res.engine}"
                        return vlm_res
                return local_res
            vlm_res = self._scan_via_vlm(_get_roi_jpeg(), t0)
            if vlm_res is not None:
                return vlm_res
        elif mode == "local_only":
            if raw_jpeg and self.local_edge.is_available():
                local_res = self.local_edge.predict(raw_jpeg, bgr=_get_roi_bgr())
                if local_res is not None:
                    return local_res
        else:
            # 默认 local_first：松果本机离线模型绝对优先（零二次 JPEG 编解码），仅在本机未安装模型时才回退云端/服务器 VLM
            if raw_jpeg and self.local_edge.is_available():
                local_res = self.local_edge.predict(raw_jpeg, bgr=_get_roi_bgr())
                if local_res is not None:
                    return local_res
            vlm_res = self._scan_via_vlm(_get_roi_jpeg(), t0)
            if vlm_res is not None:
                return vlm_res

        # 离线/无模型配置时的安全明确提示
        latency = max(5, int((time.perf_counter() - t0) * 1000))
        return HazardScanResult(
            hazard="clear",
            label_zh="道路畅通（离线待联）",
            severity="none",
            distance_zone="far",
            confidence=0.5,
            detail="已抓取前方远景视界帧；当前未检测到本机端侧模型且未连接云端 VLM，请在设置页检查路障识别引擎。",
            latency_ms=latency,
            engine="hazard_vlm:offline_fallback",
            timestamp=time.time(),
        )

    def build_alert_intent(self, result: HazardScanResult) -> LLMIntentOutput:
        """将路障扫描结果转化为最高优先级声光预警意图."""
        meta = HAZARD_CATALOG.get(result.hazard, HAZARD_CATALOG["clear"])
        is_danger = result.hazard != "clear" and result.severity != "none"
        if is_danger:
            return LLMIntentOutput(
                reply=result.detail or meta["short_alert"],
                emotion=Emotion.ALERT.value,
                actions=["brake_brace", "snap_focus"],
                light={
                    "mode": LightMode.ALERT_HAZARD.value,
                    "color": meta["light_color"],
                    "brightness": 85,
                    "period_ms": 220,
                },
                expect_followup=True,
                needs_vision=True,
                save_snapshot=True,
                source=f"hazard:{result.hazard}",
            )
        return LLMIntentOutput(
            reply=result.detail,
            emotion=Emotion.CURIOUS.value,
            actions=["snap_focus"],
            light={"mode": LightMode.SOLID.value, "color": "#00FFB2", "brightness": 72},
            expect_followup=False,
            needs_vision=True,
            save_snapshot=False,
            source="hazard:clear",
        )
