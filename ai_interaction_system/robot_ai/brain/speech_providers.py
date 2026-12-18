"""语音识别（ASR）与语音合成（TTS）多后端适配层（带高频台词本地 WAV 缓存与局域网免代理）."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import math
import os
import struct
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Any, Dict, Optional

from robot_ai.net_utils import urlopen_smart

logger = logging.getLogger(__name__)


def synthesize_offline_chime_wav(text: str, sample_rate: int = 16000) -> bytes:
    """离线零依赖提示音合成器：无外网且未装本地 TTS 时生成清脆机械精灵三音阶提示音."""
    duration_sec = min(1.0, max(0.32, len(text) * 0.025))
    num_samples = int(sample_rate * duration_sec)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_samples):
            t = i / sample_rate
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


def estimate_speech_duration_sec(text: str, audio_bytes: bytes = b"", audio_format: str = "wav") -> float:
    """估算语音播放时长（用于状态机 SPEAKING -> LISTENING/IDLE 自动回落）."""
    if audio_format == "wav" and len(audio_bytes) > 44:
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate() or 16000
                dur = frames / float(rate)
                if 0.2 <= dur <= 20.0:
                    return dur
        except Exception:
            pass
    # 中文正常语速约 4.2 字/秒
    return max(1.0, min(14.0, len(text.strip()) / 4.2 + 0.5))


class SpeechEngine:
    """统一管理 ASR（语音转文字）与 TTS（文字转语音 + 持久化缓存零延迟秒播）."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        ai_cfg = cfg.get("ai_backends", {})
        self.asr_cfg = ai_cfg.get("asr", {})
        self.tts_cfg = ai_cfg.get("tts", {})
        self._local_whisper = None
        self._mem_cache: Dict[str, tuple[bytes, str]] = {}

        cache_dir = self.tts_cfg.get("cache_dir", "./cache/tts")
        base_root = Path(__file__).resolve().parent.parent.parent
        self.cache_dir = Path(cache_dir) if Path(cache_dir).is_absolute() else (base_root / cache_dir)

    def _cache_key(self, text: str) -> str:
        voice = str(self.tts_cfg.get("edge_tts_voice", "default"))
        provider = str(self.tts_cfg.get("provider", "auto"))
        return hashlib.sha1(f"{provider}:{voice}:{text.strip()}".encode("utf-8")).hexdigest()[:16]

    def _read_disk_cache(self, key: str) -> Optional[tuple[bytes, str]]:
        for ext in ("mp3", "wav"):
            p = self.cache_dir / f"{key}.{ext}"
            if p.exists():
                try:
                    return p.read_bytes(), ext
                except OSError:
                    pass
        return None

    def _write_disk_cache(self, key: str, audio_bytes: bytes, fmt: str) -> None:
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            (self.cache_dir / f"{key}.{fmt}").write_bytes(audio_bytes)
        except OSError:
            pass

    def transcribe_wav(self, wav_bytes: bytes, fallback_text: str = "") -> str:
        """将 16kHz 单声道 WAV 字节流识别为中文文本."""
        if not wav_bytes:
            return fallback_text

        provider = self.asr_cfg.get("provider", "auto")

        # 1. OpenAI 兼容 ASR（松果内置 / GX10 本地 Whisper 服务 / 云端 API）
        base_url = str(self.asr_cfg.get("cloud_base_url", "")).rstrip("/")
        api_key = os.getenv(self.asr_cfg.get("api_key_env", "ROBOT_CLOUD_API_KEY"), "") or str(
            self.asr_cfg.get("api_key", "")
        )
        is_local = any(h in base_url for h in ("127.0.0.1", "localhost", "192.168.", "10."))
        if provider in ("auto", "cloud") and base_url and (api_key or is_local):
            try:
                return self._transcribe_openai_api(wav_bytes, base_url, api_key or "local")
            except Exception as exc:
                logger.warning("HTTP ASR 识别失败，尝试本地回退: %s", exc)

        # 2. 本地 faster-whisper 推理（GX10 或高配板卡）
        if provider in ("auto", "local"):
            try:
                return self._transcribe_local_whisper(wav_bytes)
            except ImportError:
                logger.debug("未安装 faster_whisper，跳过本地 Whisper 识别")
            except Exception as exc:
                logger.warning("本地 Whisper 识别异常: %s", exc)

        return fallback_text

    def _transcribe_openai_api(self, wav_bytes: bytes, base_url: str, api_key: str) -> str:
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
        with urlopen_smart(req, timeout=8.0) as resp:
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
        """将回复文本合成为音频字节流，自动命中缓存实现高频台词零延迟秒播."""
        cleaned = text.strip()
        if not cleaned:
            return b"", "wav"

        provider = self.tts_cfg.get("provider", "auto")
        if provider == "offline_chime":
            return synthesize_offline_chime_wav(cleaned), "wav"

        key = self._cache_key(cleaned)
        if key in self._mem_cache:
            return self._mem_cache[key]
        disk_hit = self._read_disk_cache(key)
        if disk_hit is not None:
            self._mem_cache[key] = disk_hit
            return disk_hit

        # 1. 尝试松果内置 / GX10 本地 / 云端 OpenAI 兼容 TTS（如 VoxCPM / OpenAI TTS）
        base_url = str(self.tts_cfg.get("cloud_base_url", "")).rstrip("/")
        api_key = os.getenv(self.tts_cfg.get("api_key_env", "ROBOT_CLOUD_API_KEY"), "") or str(
            self.tts_cfg.get("api_key", "")
        )
        is_local = any(h in base_url for h in ("127.0.0.1", "localhost", "192.168.", "10."))
        if provider in ("auto", "cloud") and base_url and (api_key or is_local):
            try:
                audio = self._synthesize_openai_tts(cleaned, base_url, api_key or "local")
                if audio:
                    self._mem_cache[key] = (audio, "wav")
                    self._write_disk_cache(key, audio, "wav")
                    return audio, "wav"
            except Exception as exc:
                logger.warning("HTTP TTS 合成失败，尝试 Edge-TTS 回退: %s", exc)

        # 2. 免 Key 高自然度 Edge-TTS
        if provider in ("auto", "edge_tts"):
            try:
                audio = self._synthesize_edge_tts(cleaned)
                if audio:
                    self._mem_cache[key] = (audio, "mp3")
                    self._write_disk_cache(key, audio, "mp3")
                    return audio, "mp3"
            except ImportError:
                logger.debug("未安装 edge_tts，使用离线精灵音效兜底")
            except Exception as exc:
                logger.warning("Edge-TTS 合成异常，使用离线精灵音效兜底: %s", exc)

        # 3. 离线和弦提示音兜底（不落盘缓存，以便恢复联网后自动拿到真声）
        return synthesize_offline_chime_wav(cleaned), "wav"

    def _synthesize_openai_tts(self, text: str, base_url: str, api_key: str) -> bytes:
        payload = {
            "model": self.tts_cfg.get("cloud_model", "tts-1"),
            "input": text,
            "voice": self.tts_cfg.get("cloud_voice", "nova"),
            "response_format": "wav",
        }
        req = urllib.request.Request(
            f"{base_url}/audio/speech",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        with urlopen_smart(req, timeout=8.0) as resp:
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
