"""松果 CAM 本地离线语音唤醒（KWS）与自适应能量端点检测（VAD）模块."""

from __future__ import annotations

import array
import io
import logging
import math
import wave
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)


def compute_pcm16_rms(pcm_bytes: bytes) -> float:
    """计算 16-bit 单声道 PCM 帧的均方根能量（RMS），纯标准库零 C 依赖."""
    if len(pcm_bytes) < 2:
        return 0.0
    samples = array.array("h")
    samples.frombytes(pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 2)])
    if not samples:
        return 0.0
    mean_sq = sum(s * s for s in samples) / len(samples)
    return math.sqrt(mean_sq)


def pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    """将录制的裸 PCM16 帧封装为标准 WAV 字节流."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class WakeWordEngine:
    """本地离线语音唤醒引擎：优先加载 sherpa-onnx 离线中文唤醒模型，同时兼容文本关键词唤醒判定."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.wake_words: List[str] = cfg.get("system", {}).get(
            "wake_words", ["你好小果", "小果小果"]
        )
        audio_cfg = cfg.get("audio", {})
        self.sample_rate: int = int(audio_cfg.get("sample_rate", 16000))
        self.model_dir = Path(
            audio_cfg.get(
                "sherpa_kws_model_dir", "./models/sherpa-onnx-kws-zipformer-wenetspeech"
            )
        )
        self._spotter = None
        self._stream = None
        self._try_init_sherpa_onnx()

    def _try_init_sherpa_onnx(self) -> None:
        """若松果 CAM 上已安装 sherpa_onnx 且模型目录存在，则启用真实声学离线唤醒."""
        if not self.model_dir.exists():
            logger.info("离线唤醒模型目录 %s 暂未放置，当前启用文本/物理唤醒模式", self.model_dir)
            return
        try:
            import sherpa_onnx  # type: ignore

            tokens = self.model_dir / "tokens.txt"
            keywords = self.model_dir / "keywords.txt"
            encoder = next(self.model_dir.glob("encoder*.onnx"), None)
            decoder = next(self.model_dir.glob("decoder*.onnx"), None)
            joiner = next(self.model_dir.glob("joiner*.onnx"), None)
            if not (tokens.exists() and keywords.exists() and encoder and decoder and joiner):
                logger.warning("sherpa-onnx 模型文件不完整，跳过声学唤醒初始化")
                return

            self._spotter = sherpa_onnx.KeywordSpotter(
                tokens=str(tokens),
                encoder=str(encoder),
                decoder=str(decoder),
                joiner=str(joiner),
                keywords_file=str(keywords),
                num_threads=2,
            )
            self._stream = self._spotter.create_stream()
            logger.info("已成功加载松果 CAM 本地离线语音唤醒引擎 (sherpa-onnx)")
        except ImportError:
            logger.info("未安装 sherpa_onnx，可在部署松果 CAM 时执行 pip install sherpa-onnx")
        except Exception as exc:
            logger.warning("初始化 sherpa-onnx 失败: %s", exc)

    @property
    def has_acoustic_model(self) -> bool:
        return self._spotter is not None and self._stream is not None

    def process_pcm16_frame(self, pcm_bytes: bytes) -> Optional[str]:
        """喂入一帧 16kHz 16-bit PCM 音频，若命中唤醒词则返回唤醒词文本."""
        if not self.has_acoustic_model:
            return None
        samples = array.array("h")
        samples.frombytes(pcm_bytes[: len(pcm_bytes) - (len(pcm_bytes) % 2)])
        float_samples = [s / 32768.0 for s in samples]
        self._stream.accept_waveform(self.sample_rate, float_samples)
        while self._spotter.is_ready(self._stream):
            self._spotter.decode_stream(self._stream)
        result = self._spotter.get_result(self._stream).strip()
        if result:
            self._spotter.reset_stream(self._stream)
            return result
        return None

    def match_text_wake(self, text: str) -> tuple[bool, str]:
        """检查输入文本是否包含唤醒词；支持“你好小果，把灯打开”一句话唤醒+指令连说切分！"""
        cleaned = text.strip()
        for kw in self.wake_words:
            if kw in cleaned:
                idx = cleaned.find(kw) + len(kw)
                remainder = cleaned[idx:].lstrip(" ，,。！!？?、")
                return True, remainder
        return False, cleaned


class EnergyVADSegmenter:
    """轻量级能量端点检测（VAD）：在松果 CAM 上实时检测用户开口与句尾停顿自动截断."""

    def __init__(
        self,
        sample_rate: int = 16000,
        frame_duration_ms: int = 30,
        rms_threshold: float = 450.0,
        silence_ms: int = 700,
        max_record_sec: float = 8.0,
    ) -> None:
        self.sample_rate = sample_rate
        self.frame_duration_ms = frame_duration_ms
        self.rms_threshold = rms_threshold
        self.silence_frames_needed = max(1, silence_ms // frame_duration_ms)
        self.max_frames = max(10, int((max_record_sec * 1000) // frame_duration_ms))

    def collect_utterance(self, frame_stream: Iterable[bytes]) -> bytes:
        """从麦克风帧迭代器中收集一句完整人声并返回 WAV 字节流；若全程静音返回空 bytes."""
        voiced_started = False
        silence_count = 0
        pre_roll: List[bytes] = []
        captured: List[bytes] = []

        for idx, frame in enumerate(frame_stream):
            if idx >= self.max_frames:
                break
            rms = compute_pcm16_rms(frame)
            is_speech = rms >= self.rms_threshold

            if not voiced_started:
                pre_roll.append(frame)
                if len(pre_roll) > 8:
                    pre_roll.pop(0)
                if is_speech:
                    voiced_started = True
                    captured.extend(pre_roll)
                    silence_count = 0
            else:
                captured.append(frame)
                if is_speech:
                    silence_count = 0
                else:
                    silence_count += 1
                    if silence_count >= self.silence_frames_needed:
                        break

        if not voiced_started or not captured:
            return b""
        return pcm16_to_wav_bytes(b"".join(captured), sample_rate=self.sample_rate)
