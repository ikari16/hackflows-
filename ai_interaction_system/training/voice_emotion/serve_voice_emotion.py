#!/usr/bin/env python3
"""华硕 GX10 实时车载声音情绪感知推理服务 (FastAPI, 端口 8088).

同时支持：
- 单段音频分析：POST /v1/voice/emotion
- 连续流式滑动窗口监控：POST /v1/voice/emotion?stream=1（自动裁剪活跃语音段居中对齐训练分布，实现 0.7s 级实时心情感知）
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import onnxruntime as ort
import soundfile as sf
import torch
import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "training"))

from robot_ai.brain.voice_emotion_schema import (  # noqa: E402
    EMOTION_REACTIONS,
    SAMPLE_RATE,
    VOICE_EMOTION_CLASSES,
    build_reaction_payload,
    compute_audio_stats,
    decode_wav_bytes,
    extract_logmel_3ch,
    prepare_waveform_3s,
    resample_linear,
)
from train_voice_emotion_teacher import WavLMEmotionTeacher  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("serve_voice_emotion")

TEACHER_CKPT = ROOT / "training" / "outputs" / "voice_emotion_teacher_wavlm" / "best_teacher.pt"
TEACHER_EVAL = ROOT / "training" / "outputs" / "voice_emotion_teacher_wavlm" / "eval_teacher.json"
EDGE_ONNX = ROOT / "assets" / "edge_models" / "voice_emotion_edge_v1.onnx"
EDGE_META = ROOT / "assets" / "edge_models" / "voice_emotion_edge_v1.json"


def trim_active_speech(wav: np.ndarray, sr: int = SAMPLE_RATE) -> tuple[np.ndarray, float]:
    """从连续滑动窗口中提取活跃发声片段（带 150ms 前后余量），并返回活跃段 RMS dB.

    解决环形缓冲边缘静音导致说话前 1~2 秒被静音稀释、响应迟钝的问题。
    """
    x = np.asarray(wav, dtype=np.float32).reshape(-1)
    if sr != SAMPLE_RATE:
        x = resample_linear(x, sr, SAMPLE_RATE)
    if len(x) == 0:
        return x, -100.0
    x = x - float(np.mean(x))

    frame = 320  # 20ms
    hop = 160    # 10ms
    if len(x) < frame * 2:
        st = compute_audio_stats(x)
        return x, st["rms_db"]

    n_frames = 1 + (len(x) - frame) // hop
    energies = np.empty(n_frames, dtype=np.float32)
    for i in range(n_frames):
        seg = x[i * hop : i * hop + frame]
        energies[i] = float(np.sqrt(np.mean(seg * seg)) + 1e-12)

    # 仅剥离首尾纯静音（固定温和门限），完整保留轻笑、叹气和疑问句尾音
    thr = 0.004
    active = np.where(energies >= thr)[0]
    if len(active) < 6:  # < 60ms 活跃声音视为静音/环境底噪
        st = compute_audio_stats(x)
        return x, st["rms_db"]

    margin_frames = 25  # 250ms 余量保留自然气息与尾音
    f0 = max(0, int(active[0]) - margin_frames)
    f1 = min(n_frames - 1, int(active[-1]) + margin_frames)
    s0 = f0 * hop
    s1 = min(len(x), f1 * hop + frame)
    trimmed = x[s0:s1]
    active_rms = float(np.sqrt(np.mean(trimmed * trimmed)) + 1e-12)
    active_db = 20.0 * float(np.log10(max(active_rms, 1e-6)))
    return trimmed.astype(np.float32), round(active_db, 2)


class VoiceEmotionService:
    def __init__(self) -> None:
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.teacher: Optional[WavLMEmotionTeacher] = None
        self.ort_sess: Optional[ort.InferenceSession] = None
        self.ort_in_name: str = "mel_3ch"
        self.teacher_meta: Dict[str, Any] = {}
        self.edge_meta: Dict[str, Any] = {}
        self._load_models()

    def _load_models(self) -> None:
        if TEACHER_CKPT.exists():
            t0 = time.time()
            ckpt = torch.load(TEACHER_CKPT, map_location="cpu", weights_only=False)
            backbone = ckpt.get("backbone", "microsoft/wavlm-base-plus")
            model = WavLMEmotionTeacher(backbone, num_classes=len(VOICE_EMOTION_CLASSES))
            model.load_state_dict(ckpt["state_dict"])
            model.to(self.device).eval()
            self.teacher = model
            self.teacher_meta = ckpt.get("metrics", {})
            dummy = torch.zeros(1, SAMPLE_RATE * 3, dtype=torch.float32, device=self.device)
            with torch.no_grad(), torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(self.device.type == "cuda")):
                _ = self.teacher(dummy)
            logger.info("Loaded GX10 WavLM teacher on %s in %.2fs", self.device, time.time() - t0)
        if TEACHER_EVAL.exists() and not self.teacher_meta:
            self.teacher_meta = json.loads(TEACHER_EVAL.read_text(encoding="utf-8"))

        if EDGE_ONNX.exists():
            self.ort_sess = ort.InferenceSession(str(EDGE_ONNX), providers=["CPUExecutionProvider"])
            self.ort_in_name = self.ort_sess.get_inputs()[0].name
            if EDGE_META.exists():
                self.edge_meta = json.loads(EDGE_META.read_text(encoding="utf-8"))
            logger.info("Loaded edge ONNX model %s", EDGE_ONNX)

    def _decode_audio(self, raw_bytes: bytes) -> tuple[np.ndarray, int]:
        try:
            return decode_wav_bytes(raw_bytes)
        except Exception:
            data, sr = sf.read(io.BytesIO(raw_bytes), dtype="float32")
            if data.ndim > 1:
                data = data.mean(axis=1)
            return data.astype(np.float32), int(sr)

    def predict(self, raw_bytes: bytes, engine: str = "gx10", stream: bool = False) -> Dict[str, Any]:
        t0 = time.perf_counter()
        wav, sr = self._decode_audio(raw_bytes)
        wav_3s = prepare_waveform_3s(wav, sr, random_crop=False)
        stats = compute_audio_stats(wav_3s)
        if stream:
            _, active_db = trim_active_speech(wav_3s, SAMPLE_RATE)
            stats["active_rms_db"] = active_db
            eff_db = max(stats["rms_db"], active_db)
        else:
            eff_db = stats["rms_db"]

        use_edge = (engine == "edge") or (self.teacher is None)
        if not use_edge and self.teacher is not None:
            rms = float(np.sqrt(np.mean(wav_3s ** 2)))
            if rms > 0.003:
                x_norm = (wav_3s - float(np.mean(wav_3s))) / (float(np.std(wav_3s)) + 1e-5)
            else:
                x_norm = wav_3s * 10.0
            inp = torch.from_numpy(x_norm.astype(np.float32)).unsqueeze(0).to(self.device)
            with torch.no_grad(), torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(self.device.type == "cuda")):
                logits = self.teacher(inp).float().cpu().numpy()[0]
            used_engine = "gx10_wavlm_gpu"
        elif self.ort_sess is not None:
            mel = extract_logmel_3ch(wav_3s)[None, ...]
            logits = self.ort_sess.run(None, {self.ort_in_name: mel})[0][0]
            used_engine = "gx10_edge_onnx"
        else:
            raise RuntimeError("No voice emotion model loaded")

        logits = logits - np.max(logits)
        exp = np.exp(logits)
        p_arr = exp / np.sum(exp)
        probs = {VOICE_EMOTION_CLASSES[i]: float(p_arr[i]) for i in range(len(VOICE_EMOTION_CLASSES))}
        latency_ms = (time.perf_counter() - t0) * 1000.0

        res = build_reaction_payload(
            probs=probs,
            rms_db=eff_db,
            silence_db_threshold=-44.0 if stream else -46.0,
            engine=used_engine,
            latency_ms=latency_ms,
        )
        res["audio_stats"] = stats
        res["stream"] = stream
        return res


app = FastAPI(title="StarCone GX10 Voice Emotion Service")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
SERVICE: Optional[VoiceEmotionService] = None


@app.get("/health")
async def health() -> Dict[str, Any]:
    return {
        "ok": True,
        "device": str(SERVICE.device) if SERVICE else "none",
        "teacher_loaded": bool(SERVICE and SERVICE.teacher is not None),
        "edge_loaded": bool(SERVICE and SERVICE.ort_sess is not None),
        "streaming_trim": True,
        "classes": VOICE_EMOTION_CLASSES,
    }


@app.get("/v1/voice/meta")
async def meta() -> Dict[str, Any]:
    return {
        "ok": True,
        "classes": VOICE_EMOTION_CLASSES,
        "reactions": EMOTION_REACTIONS,
        "teacher_metrics": SERVICE.teacher_meta if SERVICE else {},
        "edge_metrics": SERVICE.edge_meta.get("edge_metrics", {}) if SERVICE else {},
        "edge_size_mb": SERVICE.edge_meta.get("size_mb") if SERVICE else None,
    }


@app.post("/v1/voice/emotion")
async def predict_emotion(request: Request, engine: str = "gx10", stream: int = 0) -> JSONResponse:
    assert SERVICE is not None
    ctype = (request.headers.get("content-type") or "").lower()
    raw_body = await request.body()
    is_stream = bool(stream)
    if "application/json" in ctype:
        data = json.loads(raw_body.decode("utf-8"))
        engine = str(data.get("engine") or engine)
        is_stream = bool(data.get("stream", is_stream))
        b64 = data.get("audio_b64") or ""
        if "," in b64 and b64.startswith("data:"):
            b64 = b64.split(",", 1)[1]
        audio_bytes = base64.b64decode(b64)
    else:
        audio_bytes = raw_body
    if not audio_bytes:
        return JSONResponse({"ok": False, "err": "empty audio"}, status_code=400)
    try:
        res = SERVICE.predict(audio_bytes, engine=engine, stream=is_stream)
        if not is_stream or res["triggered"]:
            logger.info(
                "[%s] emotion=%s(%s) conf=%.2f rms=%.1fdB -> face=%s esp=%s %.1fms",
                "STREAM" if is_stream else "CLIP",
                res["emotion"],
                res["zh_label"],
                res["confidence"],
                res["rms_db"],
                res["tuanzi_state"],
                res["esp_cmd"],
                res["latency_ms"],
            )
        return JSONResponse(res)
    except Exception as e:
        logger.exception("Inference failed")
        return JSONResponse({"ok": False, "err": str(e)}, status_code=500)


def main() -> None:
    global SERVICE
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8088)
    args = ap.parse_args()
    SERVICE = VoiceEmotionService()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
