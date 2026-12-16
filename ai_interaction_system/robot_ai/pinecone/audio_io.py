"""松果 CAM 麦克风采集与扬声器播放跨平台适配层（自动适配 Linux ALSA/sounddevice 与 Windows 开发机）."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
from typing import Generator, Optional

logger = logging.getLogger(__name__)


class AudioIO:
    """封装松果 CAM 的音频输入输出，在无声卡环境自动优雅静默降级."""

    def __init__(
        self,
        sample_rate: int = 16000,
        frame_duration_ms: int = 30,
        enable_speaker: bool = True,
    ) -> None:
        self.sample_rate = sample_rate
        self.frame_samples = (sample_rate * frame_duration_ms) // 1000
        self.enable_speaker = enable_speaker

    def has_microphone(self) -> bool:
        try:
            import sounddevice as sd  # type: ignore

            devs = sd.query_devices()
            return any(d.get("max_input_channels", 0) > 0 for d in devs)
        except Exception:
            return False

    def mic_pcm16_stream(self) -> Generator[bytes, None, None]:
        """从板载麦克风持续产出 16kHz 16-bit 单声道 PCM 帧（需安装 sounddevice）."""
        import sounddevice as sd  # type: ignore

        with sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.frame_samples,
            dtype="int16",
            channels=1,
        ) as stream:
            while True:
                data, _ = stream.read(self.frame_samples)
                yield bytes(data)

    def play_audio_bytes(self, audio_bytes: bytes, audio_format: str = "wav") -> bool:
        """在松果 CAM 板载扬声器或开发机上播放合成好的语音."""
        if not self.enable_speaker or not audio_bytes:
            return False

        suffix = ".mp3" if audio_format == "mp3" else ".wav"
        tmp_path: Optional[str] = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as f:
                f.write(audio_bytes)
                tmp_path = f.name

            # 1. Windows 开发机原生播放 WAV
            if sys.platform.startswith("win") and suffix == ".wav":
                import winsound

                winsound.PlaySound(tmp_path, winsound.SND_FILENAME)
                return True

            # 2. macOS 原生 afplay（同时原生支持 WAV 与 MP3，零额外依赖）
            if sys.platform == "darwin":
                res = subprocess.run(["afplay", tmp_path], check=False, timeout=15)
                return res.returncode == 0

            # 3. Linux (松果 CAM) 优先使用 aplay / ffplay / mpv
            for cmd in (
                ["aplay", "-q", tmp_path] if suffix == ".wav" else ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", tmp_path],
                ["mpv", "--no-video", "--really-quiet", tmp_path],
            ):
                try:
                    res = subprocess.run(cmd, check=False, timeout=15)
                    if res.returncode == 0:
                        return True
                except FileNotFoundError:
                    continue
            return False
        except Exception as exc:
            logger.debug("音频外放跳过: %s", exc)
            return False
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
