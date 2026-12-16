"""松果 CAM 前端语音客户端：负责本地离线唤醒、VAD 录音截断、调用华硕 GX10 超算大脑及扬声器播报."""

from __future__ import annotations

import base64
import json
import logging
import time
import urllib.request
from typing import Any, Dict, Optional

from robot_ai.hardware.transport import BaseEsp32Transport
from robot_ai.pinecone.audio_io import AudioIO
from robot_ai.pinecone.wake_vad import EnergyVADSegmenter, WakeWordEngine
from robot_ai.protocol.schemas import Esp32CommandFrame, GimbalKeyframe, LightCommand

logger = logging.getLogger(__name__)


class PineconeVoiceClient:
    """运行在松果 CAM 上的语音交互循环客户端."""

    def __init__(
        self,
        cfg: Dict[str, Any],
        enable_speaker: bool = True,
        local_esp32_transport: Optional[BaseEsp32Transport] = None,
    ) -> None:
        self.cfg = cfg
        self.gx10_url = cfg["network"]["gx10_url_from_pinecone"].rstrip("/")
        audio_cfg = cfg.get("audio", {})

        self.wake_engine = WakeWordEngine(cfg)
        self.vad = EnergyVADSegmenter(
            sample_rate=int(audio_cfg.get("sample_rate", 16000)),
            frame_duration_ms=int(audio_cfg.get("frame_duration_ms", 30)),
            rms_threshold=float(audio_cfg.get("vad_rms_threshold", 450)),
            silence_ms=int(audio_cfg.get("vad_silence_ms", 700)),
            max_record_sec=float(audio_cfg.get("max_record_sec", 8.0)),
        )
        self.audio_io = AudioIO(
            sample_rate=int(audio_cfg.get("sample_rate", 16000)),
            frame_duration_ms=int(audio_cfg.get("frame_duration_ms", 30)),
            enable_speaker=enable_speaker,
        )
        # 若硬件采用“松果 CAM 机身内部 UART 直连 ESP32-S3”拓扑，可将 GX10 返回的 esp32_frame 在本地串口转发
        self.local_esp32_transport = local_esp32_transport
        self._followup_until: float = 0.0

    def _post_gx10(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        req = urllib.request.Request(
            f"{self.gx10_url}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _handle_response_output(self, res: Dict[str, Any]) -> Dict[str, Any]:
        """播放 TTS 语音并在需要时通过松果 CAM 本地串口转发指令给 ESP32-S3."""
        if self.local_esp32_transport and res.get("esp32_frame"):
            raw_f = res["esp32_frame"]
            kfs = None
            if raw_f.get("gimbal") and raw_f["gimbal"].get("keyframes"):
                kfs = [GimbalKeyframe(**k) for k in raw_f["gimbal"]["keyframes"]]
            light = LightCommand(**raw_f["light"]) if raw_f.get("light") else None
            frame = Esp32CommandFrame(
                seq=int(raw_f.get("seq", 1)),
                type=str(raw_f.get("type", "cmd")),
                keyframes=kfs,
                light=light,
            )
            self.local_esp32_transport.send_frame(frame)

        audio_b64 = res.get("audio_base64", "")
        if audio_b64:
            audio_bytes = base64.b64decode(audio_b64)
            self.audio_io.play_audio_bytes(audio_bytes, res.get("audio_format", "wav"))

        window = float(res.get("followup_window_sec", 0.0))
        self._followup_until = (time.time() + window) if window > 0 else 0.0
        return res

    def process_text_utterance(
        self,
        raw_text: str,
        require_wake_word: bool = False,
        synthesize_audio: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """处理一行文本输入（支持唤醒词检测 + 免唤醒连续追问窗口）."""
        in_followup = time.time() <= self._followup_until
        woke, remainder = self.wake_engine.match_text_wake(raw_text)

        if require_wake_word and not woke and not in_followup:
            return None

        if woke and not remainder:
            res = self._post_gx10(
                "/api/v1/interact/wake",
                {"trigger": "voice_keyword", "synthesize_audio": synthesize_audio},
            )
            self._followup_until = time.time() + 8.0
            return self._handle_response_output(res)

        query = remainder if woke else raw_text
        res = self._post_gx10(
            "/api/v1/interact/text",
            {"text": query, "synthesize_audio": synthesize_audio},
        )
        return self._handle_response_output(res)

    def run_microphone_loop(self) -> None:
        """在松果 CAM 上启动真实麦克风离线唤醒 + VAD 录音上传主循环."""
        if not self.audio_io.has_microphone():
            raise RuntimeError("当前设备未检测到可用麦克风输入，请使用 UI 控制台或 CLI 模式调试。")

        logger.info("松果 CAM 麦克风监听已开启，唤醒词: %s", self.wake_engine.wake_words)
        mic_gen = self.audio_io.mic_pcm16_stream()

        for frame in mic_gen:
            in_followup = time.time() <= self._followup_until
            if not in_followup:
                if self.wake_engine.has_acoustic_model:
                    hit = self.wake_engine.process_pcm16_frame(frame)
                    if not hit:
                        continue
                    logger.info("检测到离线语音唤醒词: %s", hit)
                    wake_res = self._post_gx10(
                        "/api/v1/interact/wake",
                        {"trigger": f"kws:{hit}", "synthesize_audio": True},
                    )
                    self._handle_response_output(wake_res)
                else:
                    # 若尚未放入 sherpa-onnx 模型目录，则按高能量说话直接触发 VAD 上传 ASR 判断唤醒词
                    pass

            wav_bytes = self.vad.collect_utterance(mic_gen)
            if not wav_bytes:
                continue

            res = self._post_gx10(
                "/api/v1/interact/voice",
                {
                    "audio_base64": base64.b64encode(wav_bytes).decode("ascii"),
                    "synthesize_audio": True,
                },
            )
            self._handle_response_output(res)
