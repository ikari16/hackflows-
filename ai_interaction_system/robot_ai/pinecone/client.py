"""松果 CAM 前端语音与视觉客户端：本地离线唤醒、防回声静音锁、后台音频队列播放、后置镜头抓拍及串口桥接."""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
import urllib.request
from typing import Any, Dict, Optional

from robot_ai.brain.persona import is_vision_query
from robot_ai.hardware.transport import BaseEsp32Transport
from robot_ai.net_utils import urlopen_smart
from robot_ai.pinecone.audio_io import AudioIO
from robot_ai.pinecone.camera import RearRoadCamera
from robot_ai.pinecone.wake_vad import EnergyVADSegmenter, WakeWordEngine
from robot_ai.protocol.schemas import Esp32CommandFrame, LightCommand

logger = logging.getLogger(__name__)


class PineconeVoiceClient:
    """运行在松果 CAM 上的语音与视觉交互客户端（兼容车端本机大脑或远端 GX10 私有大脑）."""

    def __init__(
        self,
        cfg: Dict[str, Any],
        enable_speaker: bool = True,
        local_esp32_transport: Optional[BaseEsp32Transport] = None,
        camera: Optional[RearRoadCamera] = None,
    ) -> None:
        self.cfg = cfg
        self.brain_url = cfg["network"]["gx10_url_from_pinecone"].rstrip("/")
        audio_cfg = cfg.get("audio", {})

        self.wake_engine = WakeWordEngine(cfg)
        self.vad = EnergyVADSegmenter(
            sample_rate=int(audio_cfg.get("sample_rate", 16000)),
            frame_duration_ms=int(audio_cfg.get("frame_duration_ms", 30)),
            rms_threshold=float(audio_cfg.get("vad_rms_threshold", 480)),
            silence_ms=int(audio_cfg.get("vad_silence_ms", 700)),
            max_record_sec=float(audio_cfg.get("max_record_sec", 8.0)),
        )
        self.audio_io = AudioIO(
            sample_rate=int(audio_cfg.get("sample_rate", 16000)),
            frame_duration_ms=int(audio_cfg.get("frame_duration_ms", 30)),
            enable_speaker=enable_speaker,
        )
        self.post_tts_drain_sec: float = float(audio_cfg.get("post_tts_drain_sec", 0.35))
        self.camera = camera or RearRoadCamera(cfg)
        self.local_esp32_transport = local_esp32_transport

        self._followup_until: float = 0.0
        self._is_speaking = threading.Event()
        self._mute_mic_until: float = 0.0
        self._last_played_audio_id: int = 0
        self._poller_stop = threading.Event()
        self._poller_thread: Optional[threading.Thread] = None

    def _post_brain(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        req = urllib.request.Request(
            f"{self.brain_url}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen_smart(req, timeout=15.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _get_brain(self, path: str) -> Dict[str, Any]:
        with urlopen_smart(f"{self.brain_url}{path}", timeout=5.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def forward_sensor_event(self, msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """当松果 CAM 机身内直连 ESP32 串口时，将传感器事件上报给大脑并播报语音."""
        try:
            payload = dict(msg)
            payload.setdefault("synthesize_audio", True)
            res = self._post_brain("/api/v1/sensor/event", payload)
            if res.get("esp32_frame") or res.get("audio_base64"):
                self._handle_response_output(res)
            return res
        except Exception as exc:
            logger.warning("转发 ESP32 传感器事件失败: %s", exc)
            return None

    def _play_with_echo_guard(self, audio_b64: str, audio_format: str, audio_id: int = 0) -> None:
        """带防回声自激保护的语音外放：播放期间屏蔽麦克风并通知状态机回落."""
        if not audio_b64:
            return
        if audio_id > 0:
            self._last_played_audio_id = max(self._last_played_audio_id, audio_id)

        audio_bytes = base64.b64decode(audio_b64)
        self._is_speaking.set()
        try:
            self.audio_io.play_audio_bytes(audio_bytes, audio_format)
        finally:
            self._mute_mic_until = time.time() + self.post_tts_drain_sec
            self._is_speaking.clear()
            try:
                self._post_brain("/api/v1/interact/playback_done", {})
            except Exception:
                pass

    def _handle_response_output(self, res: Dict[str, Any]) -> Dict[str, Any]:
        """转发本地串口灯光帧（若开启）并带防回声锁播报 TTS 语音."""
        if self.local_esp32_transport and res.get("esp32_frame"):
            raw_f = res["esp32_frame"]
            light = LightCommand(**raw_f["light"]) if raw_f.get("light") else None
            frame = Esp32CommandFrame(
                seq=int(raw_f.get("seq", 1)),
                type=str(raw_f.get("type", "cmd")),
                light=light,
                state=str(raw_f.get("state", "IDLE")),
                emotion=str(raw_f.get("emotion", "neutral")),
                buzzer=raw_f.get("buzzer"),
            )
            self.local_esp32_transport.send_frame(frame)

        audio_b64 = res.get("audio_base64", "")
        if audio_b64:
            self._play_with_echo_guard(
                audio_b64,
                res.get("audio_format", "wav"),
                audio_id=int(res.get("audio_event_id", 0)),
            )

        window = float(res.get("followup_window_sec", 0.0))
        self._followup_until = (time.time() + window) if window > 0 else 0.0
        return res

    def start_audio_poller(self) -> None:
        """后台轮询大脑音频事件队列：确保传感器触发和 /director 遥控按钮也能在松果喇叭发声."""
        if self._poller_thread is not None and self._poller_thread.is_alive():
            return
        self._poller_stop.clear()

        def _loop() -> None:
            while not self._poller_stop.wait(0.35):
                if self._is_speaking.is_set() or not self.audio_io.enable_speaker:
                    continue
                try:
                    data = self._get_brain(f"/api/v1/audio/latest?since_id={self._last_played_audio_id}")
                    if data.get("has_new") and data.get("audio_base64"):
                        self._play_with_echo_guard(
                            data["audio_base64"],
                            data.get("audio_format", "wav"),
                            audio_id=int(data.get("audio_event_id", 0)),
                        )
                except Exception:
                    pass

        self._poller_thread = threading.Thread(target=_loop, name="PineconeAudioPoller", daemon=True)
        self._poller_thread.start()

    def stop_audio_poller(self) -> None:
        self._poller_stop.set()

    def process_text_utterance(
        self,
        raw_text: str,
        require_wake_word: bool = False,
        synthesize_audio: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """处理一行文本输入（支持唤醒词切分、免唤醒追问窗口与自动后置镜头抓拍）."""
        in_followup = time.time() <= self._followup_until
        woke, remainder = self.wake_engine.match_text_wake(raw_text)

        if require_wake_word and not woke and not in_followup:
            return None

        if woke and not remainder:
            res = self._post_brain(
                "/api/v1/interact/wake",
                {"trigger": "voice_keyword", "synthesize_audio": synthesize_audio},
            )
            self._followup_until = time.time() + 8.0
            return self._handle_response_output(res)

        query = remainder if woke else raw_text
        payload: Dict[str, Any] = {"text": query, "synthesize_audio": synthesize_audio}
        if is_vision_query(query):
            jpeg = self.camera.capture_jpeg(allow_fallback=True)
            if jpeg:
                payload["image_base64"] = base64.b64encode(jpeg).decode("ascii")

        res = self._post_brain("/api/v1/interact/text", payload)
        return self._handle_response_output(res)

    def run_microphone_loop(self) -> None:
        """在松果 CAM 上启动防回声麦克风离线唤醒 + VAD 录音上传主循环."""
        if not self.audio_io.has_microphone():
            raise RuntimeError("当前设备未检测到可用麦克风输入，请使用 UI 或命令行模式调试。")

        self.start_audio_poller()
        logger.info("松果 CAM 麦克风监听已开启，唤醒词: %s", self.wake_engine.wake_words)
        mic_gen = self.audio_io.mic_pcm16_stream()

        for frame in mic_gen:
            # 播放期间与播后残余排空窗口内直接丢弃麦克风帧，彻底杜绝自激死循环
            if self._is_speaking.is_set() or time.time() < self._mute_mic_until:
                continue

            in_followup = time.time() <= self._followup_until
            if not in_followup:
                if self.wake_engine.has_acoustic_model:
                    hit = self.wake_engine.process_pcm16_frame(frame)
                    if not hit:
                        continue
                    logger.info("检测到离线语音唤醒词: %s", hit)
                    wake_res = self._post_brain(
                        "/api/v1/interact/wake",
                        {"trigger": f"kws:{hit}", "synthesize_audio": True},
                    )
                    self._handle_response_output(wake_res)
                else:
                    # 无离线 KWS 模型时，等待触摸/屏幕点击唤醒或连续对话窗口，避免车内路噪乱触发
                    continue

            wav_bytes = self.vad.collect_utterance(mic_gen)
            if not wav_bytes:
                continue

            res = self._post_brain(
                "/api/v1/interact/voice",
                {
                    "audio_base64": base64.b64encode(wav_bytes).decode("ascii"),
                    "synthesize_audio": True,
                },
            )
            self._handle_response_output(res)
