"""车载声音情绪与声学感知引擎（支持松果 CAM 本机 ONNX 离线推理 + GX10 GPU 协同推理）.

与 robot_ai/brain/hazard_detector.py 保持一致的双引擎设计：
- engine="edge" : 松果 CAM 本机 onnxruntime 离线运行 assets/edge_models/voice_emotion_edge_v1.onnx
- engine="gx10" : 调用华硕 GX10 实时 WavLM GPU 服务 (http://172.20.10.5:8088/v1/voice/emotion)
- engine="auto" : 优先使用配置的引擎，不可用时自动无缝降级到另一引擎
"""

from __future__ import annotations

import gc
import importlib.util
import json
import logging
import threading
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import numpy as np
except ImportError:  # pragma: no cover - optional on host environments without numpy
    np = None  # type: ignore[assignment]

from robot_ai.brain.voice_emotion_schema import (
    EMOTION_REACTIONS,
    SAMPLE_RATE,
    VOICE_EMOTION_CLASSES,
    build_reaction_payload,
    compute_audio_stats,
    decode_wav_bytes,
    encode_wav_bytes,
    extract_logmel_3ch,
    prepare_waveform_3s,
)
from robot_ai.net_utils import urlopen_smart

logger = logging.getLogger("starcone.voice_emotion")


class VoiceEmotionDetector:
    """7 类车载声音情绪与声学感知器."""

    def __init__(
        self,
        edge_model_path: Optional[Path] = None,
        gx10_url: str = "http://172.20.10.5:8088/v1/voice/emotion",
        default_engine: str = "edge",
        timeout_sec: float = 4.0,
    ) -> None:
        base_root = Path(__file__).resolve().parent.parent.parent
        self.edge_model_path = (
            Path(edge_model_path)
            if edge_model_path is not None
            else (base_root / "assets" / "edge_models" / "voice_emotion_edge_v1.onnx")
        )
        self.edge_meta_path = self.edge_model_path.with_suffix(".json")
        self.gx10_url = gx10_url.rstrip("/")
        self.default_engine = default_engine
        self.timeout_sec = timeout_sec

        self._ort_sess = None
        self._ort_lock = threading.Lock()
        self._unload_timer: Optional[threading.Timer] = None
        self._ort_last_used = 0.0
        self._ort_idle_unload_sec = 90.0
        self._ort_available = False
        self._ort_in_name = "mel_3ch"
        self.meta: Dict[str, Any] = {}
        self._latency_samples_ms: list[float] = []
        self._load_edge()

    def _load_edge(self) -> None:
        if self.edge_meta_path.exists():
            try:
                self.meta = json.loads(self.edge_meta_path.read_text(encoding="utf-8"))
            except Exception as e:
                logger.warning("Failed to read edge meta %s: %s", self.edge_meta_path, e)
        if np is None:
            logger.info("numpy not installed on host; offline voice emotion ONNX disabled")
            self._ort_sess = None
            return
        if not self.edge_model_path.exists():
            logger.info("Edge ONNX not found at %s (will rely on GX10 if configured)", self.edge_model_path)
            return
        try:
            self._ort_available = importlib.util.find_spec("onnxruntime") is not None
        except Exception:
            self._ort_available = False
        # 懒加载：此处不创建 InferenceSession，首次推理才加载，空闲 90s 后释放（省 RAM）。

    def _ensure_session(self) -> bool:
        with self._ort_lock:
            if self._ort_sess is not None:
                self._ort_last_used = time.monotonic()
                return True
            if not self._ort_available:
                return False
            try:
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.intra_op_num_threads = 1
                opts.inter_op_num_threads = 1
                opts.enable_cpu_mem_arena = False
                opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                self._ort_sess = ort.InferenceSession(
                    str(self.edge_model_path),
                    sess_options=opts,
                    providers=["CPUExecutionProvider"],
                )
                self._ort_in_name = self._ort_sess.get_inputs()[0].name
                self._ort_last_used = time.monotonic()
                logger.info("Loaded offline voice emotion ONNX (lazy): %s", self.edge_model_path)
                return True
            except Exception as e:
                logger.warning("Failed to load ONNXRuntime session: %s", e)
                self._ort_sess = None
                self._ort_available = False
                return False

    def _schedule_unload(self) -> None:
        with self._ort_lock:
            t = self._unload_timer
            if t is not None and t.is_alive():
                return
            t = threading.Timer(self._ort_idle_unload_sec + 1.0, self._unload_tick)
            t.daemon = True
            self._unload_timer = t
            t.start()

    def _unload_tick(self) -> None:
        if not self.maybe_unload_idle() and self._ort_sess is not None:
            self._schedule_unload()

    def maybe_unload_idle(self) -> bool:
        """空闲超过 90s 释放 ONNX 会话（下次调用自动重载）."""
        with self._ort_lock:
            if self._ort_sess is None:
                return False
            if time.monotonic() - self._ort_last_used < self._ort_idle_unload_sec:
                return False
            self._ort_sess = None
        gc.collect()
        logger.info("Voice emotion ONNX session released after idle")
        return True

    @property
    def edge_ready(self) -> bool:
        # 模型文件 + onnxruntime + numpy 可用即视为就绪（会话可尚未创建）
        return (np is not None) and (self._ort_sess is not None or self._ort_available)

    def get_model_meta(self) -> Dict[str, Any]:
        metrics = self.meta.get("edge_metrics") if isinstance(self.meta, dict) else None
        metrics = metrics if isinstance(metrics, dict) else {}
        acc = metrics.get("real_human_acc", metrics.get("accuracy_7class", 0.0))
        if self._latency_samples_ms:
            avg_ms = sum(self._latency_samples_ms) / len(self._latency_samples_ms)
        else:
            avg_ms = float(self.meta.get("avg_ms", 0.0) if isinstance(self.meta, dict) else 0.0)
        size_mb = float(self.meta.get("size_mb", 0.0) if isinstance(self.meta, dict) else 0.0)
        if size_mb <= 0.0 and self.edge_model_path.exists():
            size_mb = round(self.edge_model_path.stat().st_size / (1024.0 * 1024.0), 2)
        return {
            "model_file": str(
                (self.meta.get("model_file") if isinstance(self.meta, dict) else "")
                or self.edge_model_path.name
            ),
            "size_mb": round(size_mb, 2),
            "arch": str(
                (self.meta.get("arch") if isinstance(self.meta, dict) else "")
                or "mobilenet_v2_mel3ch_kd"
            ),
            "accuracy": round(float(acc or 0.0), 4),
            "avg_ms": round(float(avg_ms), 1),
        }

    def predict_waveform_edge(self, wav: Any, sr: int = SAMPLE_RATE) -> Dict[str, Any]:
        if not self.edge_ready:
            raise RuntimeError("edge_onnx_unavailable_on_host")
        if not self._ensure_session():
            raise RuntimeError("edge_onnx_unavailable_on_host")
        t0 = time.perf_counter()
        wav_3s = prepare_waveform_3s(wav, sr, random_crop=False)
        stats = compute_audio_stats(wav_3s)
        mel = extract_logmel_3ch(wav_3s)[None, ...]  # (1, 3, 64, 126)
        sess = self._ort_sess
        if sess is None:
            raise RuntimeError("edge_onnx_unavailable_on_host")
        logits = sess.run(None, {self._ort_in_name: mel})[0][0]
        logits = logits - float(np.max(logits))
        exp = np.exp(logits)
        p_arr = exp / float(np.sum(exp))
        probs = {VOICE_EMOTION_CLASSES[i]: float(p_arr[i]) for i in range(len(VOICE_EMOTION_CLASSES))}
        latency_ms = (time.perf_counter() - t0) * 1000.0
        self._latency_samples_ms.append(latency_ms)
        if len(self._latency_samples_ms) > 32:
            self._latency_samples_ms = self._latency_samples_ms[-32:]
        res = build_reaction_payload(
            probs=probs,
            rms_db=stats["rms_db"],
            engine="edge_onnx_offline",
            latency_ms=latency_ms,
        )
        res["audio_stats"] = stats
        self._ort_last_used = time.monotonic()
        self._schedule_unload()
        return res

    def predict_wav_bytes_gx10(self, wav_bytes: bytes, remote_engine: str = "gx10") -> Dict[str, Any]:
        sep = "&" if "?" in self.gx10_url else "?"
        url = f"{self.gx10_url}{sep}engine={remote_engine}"
        req = urllib.request.Request(
            url,
            data=wav_bytes,
            headers={"Content-Type": "audio/wav"},
            method="POST",
        )
        with urlopen_smart(req, timeout=self.timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def predict_wav_bytes(self, wav_bytes: bytes, engine: Optional[str] = None) -> Dict[str, Any]:
        mode = (engine or self.default_engine or "edge").strip().lower()
        if mode == "gx10":
            try:
                return self.predict_wav_bytes_gx10(wav_bytes, remote_engine="gx10")
            except Exception as e:
                if self.edge_ready:
                    logger.warning("GX10 unreachable (%s), falling back to offline edge ONNX", e)
                    wav, sr = decode_wav_bytes(wav_bytes)
                    res = self.predict_waveform_edge(wav, sr)
                    res["fallback_from"] = "gx10"
                    return res
                raise
        if mode == "edge":
            if self.edge_ready:
                wav, sr = decode_wav_bytes(wav_bytes)
                return self.predict_waveform_edge(wav, sr)
            raise RuntimeError("edge_onnx_unavailable_on_host")
        # mode == "auto": edge first, then GX10 fallback
        if self.edge_ready:
            wav, sr = decode_wav_bytes(wav_bytes)
            return self.predict_waveform_edge(wav, sr)
        try:
            return self.predict_wav_bytes_gx10(wav_bytes, remote_engine="gx10")
        except Exception as e:
            raise RuntimeError(f"edge_onnx_unavailable_on_host: {e}") from e

    def predict_file(self, wav_path: Path | str, engine: Optional[str] = None) -> Dict[str, Any]:
        raw = Path(wav_path).read_bytes()
        return self.predict_wav_bytes(raw, engine=engine)

    def record_mic_and_predict(
        self,
        duration_sec: float = 3.0,
        alsa_device: Optional[str] = None,
        engine: Optional[str] = None,
    ) -> Dict[str, Any]:
        """在松果 CAM / Linux 上通过 arecord 录制 3 秒 16kHz 单声道语音并推理."""
        arecord = shutil.which("arecord")
        if not arecord:
            raise RuntimeError("arecord_unavailable_on_host")
        dur_int = max(1, int(round(duration_sec)))
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tf:
            base_args = [
                "-q",
                "-f",
                "S16_LE",
                "-r",
                str(SAMPLE_RATE),
                "-c",
                "1",
                "-d",
                str(dur_int),
                tf.name,
            ]
            devices_to_try = [alsa_device] if alsa_device else [None, "plughw:0,0"]
            last_err = ""
            ok = False
            for dev in devices_to_try:
                cmd = [arecord]
                if dev:
                    cmd.extend(["-D", dev])
                cmd.extend(base_args)
                proc = subprocess.run(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=dur_int + 5,
                    check=False,
                )
                if proc.returncode == 0 and Path(tf.name).exists() and Path(tf.name).stat().st_size > 44:
                    ok = True
                    break
                last_err = (proc.stderr or f"exit={proc.returncode}").strip()
            if not ok:
                raise RuntimeError(f"arecord_failed: {last_err}")
            raw = Path(tf.name).read_bytes()
        return self.predict_wav_bytes(raw, engine=engine)
