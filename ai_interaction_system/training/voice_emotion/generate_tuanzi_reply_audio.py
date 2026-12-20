#!/usr/bin/env python3
"""预生成团子 6 类情绪回应的高清中文语音 WAV（零延迟离线播报，用于表情联动台与松果 CAM）."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

import edge_tts
import librosa
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from robot_ai.brain.voice_emotion_schema import EMOTION_REACTIONS  # noqa: E402

OUT_DIR = ROOT / "assets" / "edge_models" / "tuanzi_reply_audio"
VOICE = "zh-CN-XiaoyiNeural"

VOICE_STYLE = {
    "happy": ("+8%", "+8Hz"),
    "angry_stress": ("+2%", "+2Hz"),
    "sad": ("-6%", "-2Hz"),
    "tired_yawn": ("+10%", "+6Hz"),
    "surprised_alert": ("+14%", "+10Hz"),
    "confused_question": ("+4%", "+4Hz"),
}


async def gen_all() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for cls, info in EMOTION_REACTIONS.items():
        replies = [r for r in info.get("replies", []) if r]
        if not replies:
            continue
        rate, pitch = VOICE_STYLE.get(cls, ("+4%", "+4Hz"))
        manifest[cls] = []
        for idx, text in enumerate(replies):
            fname = f"{cls}_{idx}.wav"
            dst = OUT_DIR / fname
            if not dst.exists():
                tmp = None
                try:
                    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
                        tmp = tf.name
                    comm = edge_tts.Communicate(
                        text,
                        voice=VOICE,
                        rate=rate,
                        pitch=pitch,
                        proxy=os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY"),
                    )
                    await comm.save(tmp)
                    data, sr = sf.read(tmp, dtype="float32")
                    if data.ndim > 1:
                        data = data.mean(axis=1)
                    if sr != 16000:
                        data = librosa.resample(data, orig_sr=sr, target_sr=16000)
                    sf.write(str(dst), data, 16000, subtype="PCM_16")
                finally:
                    if tmp and os.path.exists(tmp):
                        os.unlink(tmp)
            manifest[cls].append({"file": fname, "text": text})
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Generated reply audio:", sum(len(v) for v in manifest.values()), "files ->", OUT_DIR)


if __name__ == "__main__":
    asyncio.run(gen_all())
