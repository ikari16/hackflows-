"""语音识别（ASR）与语音合成（TTS）多后端适配层（支持云端 API、华硕 GX10 本地模型与离线音频兜底）."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import os
import struct
import urllib.error
import urllib.request
import uuid
import wave
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def synthesize_offline_chime_wav(text: str, sample_rate: int = 16000) -> bytes:
    """离线零依赖提示音合成器：当无外网且未安装本地 TTS 时，根据文本长度与情绪生成清脆双音和弦 WAV 数据，保证音频链路始终可测."""
    duration_sec = min(1.2, max(0.35, len(text) * 0.03))
    num_samples = int(sample_rate * duration_sec)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_samples):
            t = i / sample_rate
            # 双段上扬清脆机械精灵提示音 (523Hz C5 -> 659Hz E5 -> 784Hz G5)
            if t < duration_sec * 0.33:
                freq = 523.25
            elif t < duration_sec * 0.66:
                freq = 659.25
            else:
                freq = 783.99
            envelope = math.exp(-3.2 * (t % (duration_sec / 3))) * 0.35
            sample = int(32767 * envelope * math.sin(2 * math.pi * freq * t))
            frames.extend(struct.pack("<h", max(-32768, min(32767, sample))))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


class SpeechEngine:
    """统一管理 ASR（语音转文字）与 TTS（文字转语音）."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        ai_cfg = cfg.get("ai_backends", {})
        self.asr_cfg = ai_cfg.get("asr", {})
        self.tts_cfg = ai_cfg.get("tts", {})
        self._local_whisper = None

    def transcribe_wav(self, wav_bytes: bytes, fallback_text: str = "") -> str:
        """将 16kHz 单声道 WAV 字节流识别为中文文本."""
        if not wav_bytes:
            return fallback_text

        provider = self.asr_cfg.get("provider", "auto")

        # 1. 云端 OpenAI 兼容 Whisper / SenseVoice 接口
        api_key = os.getenv(self.asr_cfg.get("api_key_env", "ROBOT_CLOUD_API_KEY"), "")
        if provider in ("auto", "cloud") and api_key:
            try:
                return self._transcribe_cloud(wav_bytes, api_key)
            except Exception as exc:
                logger.warning("云端 ASR 识别失败，尝试本地回退: %s", exc)

        # 2. 华硕 GX10 本地 faster-whisper 推理（若已安装）
        if provider in ("auto", "local"):
            try:
                return self._transcribe_local_whisper(wav_bytes)
            except ImportError:
                logger.debug("未安装 faster_whisper，跳过本地 Whisper 识别")
            except Exception as exc:
                logger.warning("本地 Whisper 识别异常: %s", exc)

        return fallback_text

    def _transcribe_cloud(self, wav_bytes: bytes, api_key: str) -> str:
        base_url = self.asr_cfg.get("cloud_base_url", "https://api.openai.com/v1").rstrip("/")
        model = self.asr_cfg.get("cloud_model", "whisper-1")
        language = self.asr_cfg.get("language", "zh")

        boundary = f"----RobotAIBoundary{uuid.uuid4().hex}"
        parts = []

        def add_field(name: str, value: str) -> None:
            parts.append(f"--{boundary}\r\n".encode("utf-8"))
            parts.append(
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
            )

        add_field("model", model)
        add_field("language", language)
        parts.append(f"--{boundary}\r\n".encode("utf-8"))
        parts.append(
            b'Content-Disposition: form-data; name="file"; filename="speech.wav"\r\n'
            b"Content-Type: audio/wav\r\n\r\n"
        )
        parts.append(wav_bytes)
        parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)

        req = urllib.request.Request(
            f"{base_url}/audio/transcriptions",
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return str(data.get("text", "")).strip()

    def _transcribe_local_whisper(self, wav_bytes: bytes) -> str:
        from faster_whisper import WhisperModel  # type: ignore

        if self._local_whisper is None:
            model_size = self.asr_cfg.get("local_whisper_model", "small")
            self._local_whisper = WhisperModel(model_size, device="auto", compute_type="int8")

        segments, _ = self._local_whisper.transcribe(
            io.BytesIO(wav_bytes),
            language=self.asr_cfg.get("language", "zh"),
            vad_filter=True,
        )
        return "".join(seg.text for seg in segments).strip()

    def synthesize_speech(self, text: str) -> tuple[bytes, str]:
        """将回复文本合成为音频字节流，返回 (audio_bytes, mime_format: 'wav'|'mp3')."""
        provider = self.tts_cfg.get("provider", "auto")
        if provider == "offline_chime":
            return synthesize_offline_chime_wav(text), "wav"

        # 1. 尝试云端 OpenAI 兼容 TTS 接口
        api_key = os.getenv(self.tts_cfg.get("api_key_env", "ROBOT_CLOUD_API_KEY"), "")
        if provider in ("auto", "cloud") and api_key:
            try:
                audio = self._synthesize_cloud_tts(text, api_key)
                return audio, "wav"
            except Exception as exc:
                logger.warning("云端 TTS 合成失败，尝试 Edge-TTS 回退: %s", exc)

        # 2. 尝试免 Key 高自然度 Edge-TTS（若环境已安装 edge-tts 且联网）
        if provider in ("auto", "edge_tts"):
            try:
                audio = self._synthesize_edge_tts(text)
                if audio:
                    return audio, "mp3"
            except ImportError:
                logger.debug("未安装 edge_tts，使用离线精灵音效兜底")
            except Exception as exc:
                logger.warning("Edge-TTS 合成异常，使用离线精灵音效兜底: %s", exc)

        # 3. 离线清脆机器人和弦音兜底（保证无网/测试环境绝不报错）
        return synthesize_offline_chime_wav(text), "wav"

    def _synthesize_cloud_tts(self, text: str, api_key: str) -> bytes:
        base_url = self.tts_cfg.get("cloud_base_url", "https://api.openai.com/v1").rstrip("/")
        payload = {
            "model": self.tts_cfg.get("cloud_model", "tts-1"),
            "input": text,
            "voice": self.tts_cfg.get("cloud_voice", "nova"),
            "response_format": "wav",
        }
        req = urllib.request.Request(
            f"{base_url}/audio/speech",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return resp.read()

    def _synthesize_edge_tts(self, text: str) -> bytes:
        import edge_tts  # type: ignore

        voice = self.tts_cfg.get("edge_tts_voice", "zh-CN-XiaoxiaoNeural")

        async def _run() -> bytes:
            communicate = edge_tts.Communicate(text, voice)
            chunks = bytearray()
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    chunks.extend(chunk["data"])
            return bytes(chunks)

        return asyncio.run(_run())
