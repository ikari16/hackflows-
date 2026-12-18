"""远距离非标突发路障低延迟识别与预警引擎（针对未被导航收录的山体滑坡、路面横倒树木、落石塌方、深积水等长尾风险）."""

from __future__ import annotations

import base64
import json
import logging
import time
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

from robot_ai.brain.llm_providers import MultiProviderAIEngine, extract_json_object
from robot_ai.net_utils import urlopen_smart
from robot_ai.protocol.schemas import Emotion, LLMIntentOutput, LightMode

logger = logging.getLogger(__name__)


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


def crop_distant_horizon_roi(jpeg_bytes: bytes, target_width: int = 384) -> bytes:
    """阶段一低延迟加速：裁剪远处道路视界 ROI（y: 22%~78%, x: 8%~92%）并压缩体积，显著降低 VLM 视觉 Token 与传输延迟."""
    if not jpeg_bytes or len(jpeg_bytes) < 512:
        return jpeg_bytes
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore

        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return jpeg_bytes
        h, w = img.shape[:2]
        roi = img[int(h * 0.22) : int(h * 0.78), int(w * 0.08) : int(w * 0.92)]
        rh, rw = roi.shape[:2]
        if rw > target_width and rw > 0:
            scale = target_width / float(rw)
            roi = cv2.resize(roi, (target_width, max(64, int(rh * scale))), interpolation=cv2.INTER_AREA)
        ok, enc = cv2.imencode(".jpg", roi, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
        return bytes(enc.tobytes()) if ok else jpeg_bytes
    except Exception:
        return jpeg_bytes


class DistantHazardDetector:
    """两阶段远距离非标路障预警器（ROI 裁剪降延迟 -> 专项微调 VLM 判别 -> 强声光报警意图编译）."""

    def __init__(self, llm_engine: MultiProviderAIEngine) -> None:
        self.llm_engine = llm_engine

    def scan_frame(
        self,
        jpeg_bytes: Optional[bytes],
        simulated_hazard: Optional[str] = None,
    ) -> HazardScanResult:
        """执行一次远距离突发路障扫描（支持真实 VLM 推理与展台专项模拟验证）."""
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

        # 真实两阶段推理：ROI 裁剪压缩 -> 优先松果内置 MiniCPM-V (LoRA) -> GX10 / 云端 VLM
        roi_jpeg = crop_distant_horizon_roi(jpeg_bytes or b"")
        candidates = self.llm_engine._build_candidate_chain(require_vision=True)

        if roi_jpeg and candidates:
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
                    # 突发预警采用更短超时确保低延迟
                    with urlopen_smart(req, timeout=min(4.0, provider.timeout_sec)) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    content = str(data["choices"][0]["message"]["content"])
                    parsed = extract_json_object(content) or {}
                    h_key = str(parsed.get("hazard", "clear")).strip().lower()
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

        # 离线/无模型配置时的安全明确提示
        latency = max(5, int((time.perf_counter() - t0) * 1000))
        return HazardScanResult(
            hazard="clear",
            label_zh="道路畅通（离线待联）",
            severity="none",
            distance_zone="far",
            confidence=0.5,
            detail="已抓取前方远景视界帧；当前离线，连上松果内置 MiniCPM-V 或云端多模态模型即可实时侦测远方滑坡与倒树。",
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
