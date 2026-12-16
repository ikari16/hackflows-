"""机器人交互状态机（FSM）与具身编排器：统筹唤醒、多轮对话记忆、L0/LLM路由、动作编译、传感器反射与 UI 状态同步."""

from __future__ import annotations

import base64
import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from robot_ai.brain.action_compiler import ActionCompiler
from robot_ai.brain.fast_rules import FastRuleMatcher
from robot_ai.brain.llm_providers import HybridLLMEngine
from robot_ai.brain.persona import DEMO_SCENES, build_sensor_reflex, build_wake_greeting
from robot_ai.brain.speech_providers import SpeechEngine
from robot_ai.protocol.schemas import (
    Emotion,
    Esp32CommandFrame,
    LLMIntentOutput,
    LightMode,
    RobotState,
    SensorSnapshot,
    UIStateFrame,
)

logger = logging.getLogger(__name__)


class InteractionOrchestrator:
    """AI 交互核心编排中枢（运行于华硕 GX10 超算或本地一体化进程）."""

    def __init__(
        self,
        cfg: Dict[str, Any],
        esp32_transport: Optional[Any] = None,
    ) -> None:
        self.cfg = cfg
        self.robot_name: str = cfg.get("system", {}).get("robot_name", "星果")
        self.followup_window_sec: float = float(
            cfg.get("system", {}).get("followup_window_sec", 6.0)
        )
        self.sleep_timeout_sec: float = float(
            cfg.get("system", {}).get("sleep_timeout_sec", 300.0)
        )

        self.fast_matcher = FastRuleMatcher()
        self.llm_engine = HybridLLMEngine(cfg)
        self.compiler = ActionCompiler(cfg.get("hardware", {}))
        self.speech_engine = SpeechEngine(cfg)
        self.esp32_transport = esp32_transport

        self._lock = threading.RLock()
        self.state: RobotState = RobotState.IDLE
        self.sensor = SensorSnapshot()
        self.current_yaw: int = int(
            cfg.get("hardware", {}).get("gimbal_limits", {}).get("yaw_center", 90)
        )
        self.current_pitch: int = int(
            cfg.get("hardware", {}).get("gimbal_limits", {}).get("pitch_center", 90)
        )
        self.current_brightness: int = int(
            cfg.get("hardware", {}).get("light_limits", {}).get("default_brightness", 70)
        )
        self.current_light_hex: str = "#00B4FF"
        self.current_light_mode: str = LightMode.BREATHE.value

        self.history: List[Dict[str, str]] = []
        self.last_interaction_ts: float = time.time()
        self.last_esp32_frame: Optional[Esp32CommandFrame] = None
        self.ui_frame = UIStateFrame(
            state=RobotState.IDLE.value,
            emotion=Emotion.NEUTRAL.value,
            subtitle_ai=f"你好，我是{self.robot_name}，说“你好小果”或摸摸我的头唤醒我吧！",
        )

        # 传感器事件防抖冷却时间戳
        s_cfg = cfg.get("hardware", {}).get("sensor_thresholds", {})
        self.proximity_greet_mm: int = int(s_cfg.get("proximity_greet_mm", 350))
        self.imu_tilt_alert_deg: float = float(s_cfg.get("imu_tilt_alert_deg", 38.0))
        self.cooldowns: Dict[str, float] = {
            "touch": float(s_cfg.get("touch_cooldown_sec", 3.0)),
            "proximity": float(s_cfg.get("proximity_cooldown_sec", 25.0)),
            "imu_alert": float(s_cfg.get("imu_cooldown_sec", 5.0)),
        }
        self._last_reflex_ts: Dict[str, float] = {}
        self._ui_listeners: List[Callable[[UIStateFrame], None]] = []

    def add_ui_listener(self, callback: Callable[[UIStateFrame], None]) -> None:
        self._ui_listeners.append(callback)

    def _emit_ui(
        self,
        state: RobotState,
        emotion: str,
        subtitle_user: Optional[str] = None,
        subtitle_ai: Optional[str] = None,
        source_engine: str = "fsm",
    ) -> UIStateFrame:
        with self._lock:
            self.state = state
            frame = UIStateFrame(
                state=state.value,
                emotion=emotion,
                subtitle_user=(
                    subtitle_user if subtitle_user is not None else self.ui_frame.subtitle_user
                ),
                subtitle_ai=(
                    subtitle_ai if subtitle_ai is not None else self.ui_frame.subtitle_ai
                ),
                light_hex=self.current_light_hex,
                light_mode=self.current_light_mode,
                gimbal_yaw=self.current_yaw,
                gimbal_pitch=self.current_pitch,
                source_engine=source_engine,
                timestamp=time.time(),
            )
            self.ui_frame = frame

        for cb in list(self._ui_listeners):
            try:
                cb(frame)
            except Exception as exc:
                logger.debug("UI listener 回调忽略异常: %s", exc)
        return frame

    def _dispatch_intent(
        self,
        intent: LLMIntentOutput,
        user_text: str = "",
        synthesize_audio: bool = True,
    ) -> Dict[str, Any]:
        """将意图编译为标准 ESP32 指令帧并下发硬件、合成语音、广播屏幕 UI 状态."""
        with self._lock:
            esp_frame = self.compiler.compile(
                intent,
                current_yaw=self.current_yaw,
                current_pitch=self.current_pitch,
            )
            if esp_frame.keyframes:
                last_kf = esp_frame.keyframes[-1]
                self.current_yaw = last_kf.yaw
                self.current_pitch = last_kf.pitch
                self.sensor.yaw_servo = last_kf.yaw
                self.sensor.pitch_servo = last_kf.pitch
            if esp_frame.light:
                self.current_light_hex = esp_frame.light.hex_color
                self.current_light_mode = esp_frame.light.mode
                self.current_brightness = esp_frame.light.brightness

            self.last_esp32_frame = esp_frame
            self.last_interaction_ts = time.time()

        # 1. 下发给 ESP32-S3（若超算侧配置了直连串口/局域网传输器）
        hw_ack = None
        if self.esp32_transport is not None:
            hw_ack = self.esp32_transport.send_frame(esp_frame)

        # 2. 更新屏幕表情 UI 为 SPEAKING（或休眠 SLEEP）
        target_state = (
            RobotState.SLEEP if intent.source == "fast_rule:sleep" else RobotState.SPEAKING
        )
        ui_snapshot = self._emit_ui(
            state=target_state,
            emotion=intent.emotion,
            subtitle_user=user_text,
            subtitle_ai=intent.reply,
            source_engine=intent.source,
        )

        # 3. 合成语音
        audio_b64 = ""
        audio_format = "wav"
        if synthesize_audio and intent.reply:
            audio_bytes, audio_format = self.speech_engine.synthesize_speech(intent.reply)
            audio_b64 = base64.b64encode(audio_bytes).decode("ascii")

        return {
            "ok": True,
            "user_text": user_text,
            "intent": intent.to_dict(),
            "esp32_frame": esp_frame.to_dict(),
            "esp32_json_line": esp_frame.to_json_line().strip(),
            "hardware_ack": hw_ack,
            "ui_state": ui_snapshot.to_dict(),
            "audio_base64": audio_b64,
            "audio_format": audio_format,
            "followup_window_sec": self.followup_window_sec if intent.expect_followup else 0.0,
        }

    def handle_wake(self, trigger: str = "voice", synthesize_audio: bool = True) -> Dict[str, Any]:
        """处理语音唤醒词命中或屏幕点击唤醒."""
        intent = build_wake_greeting(self.robot_name)
        intent.source = f"wake:{trigger}"
        result = self._dispatch_intent(intent, user_text="[唤醒]", synthesize_audio=synthesize_audio)
        self._emit_ui(
            state=RobotState.LISTENING,
            emotion=Emotion.CURIOUS.value,
            subtitle_user="[正在倾听...]",
            subtitle_ai=intent.reply,
            source_engine=intent.source,
        )
        result["ui_state"] = self.ui_frame.to_dict()
        return result

    def handle_user_text(self, text: str, synthesize_audio: bool = True) -> Dict[str, Any]:
        """核心对话与动作控制入口：L0 快反直通 -> L1/L2 混合大模型 -> 动作编译 -> 语音合成."""
        cleaned = text.strip()
        if not cleaned:
            self._emit_ui(RobotState.IDLE, Emotion.NEUTRAL.value)
            return {"ok": False, "error": "empty_input", "ui_state": self.ui_frame.to_dict()}

        self._emit_ui(
            state=RobotState.THINKING,
            emotion=Emotion.THINKING.value,
            subtitle_user=cleaned,
            subtitle_ai="思考中...",
            source_engine="thinking",
        )

        # 阶段 1: L0 极速快反规则匹配 (<5ms)
        intent = self.fast_matcher.match(cleaned, current_brightness=self.current_brightness)

        # 阶段 2: 未命中纯控制快反时，路由至云端 / 华硕 GX10 本地大模型
        if intent is None:
            with self._lock:
                hist_copy = list(self.history)
                sensor_copy = SensorSnapshot(**self.sensor.__dict__)
            intent = self.llm_engine.generate(cleaned, history=hist_copy, sensor=sensor_copy)

        # 记录多轮对话滑动窗口（保留最近 8 轮 = 16 条消息）
        with self._lock:
            self.history.append({"role": "user", "content": cleaned})
            self.history.append({"role": "assistant", "content": intent.reply})
            if len(self.history) > 16:
                self.history = self.history[-16:]

        return self._dispatch_intent(intent, user_text=cleaned, synthesize_audio=synthesize_audio)

    def handle_voice_wav(
        self,
        wav_bytes: bytes,
        fallback_text: str = "",
        synthesize_audio: bool = True,
    ) -> Dict[str, Any]:
        """接收松果 CAM 上传的录音 WAV，执行 ASR 转写后进入交互管线."""
        recognized = self.speech_engine.transcribe_wav(wav_bytes, fallback_text=fallback_text)
        if not recognized:
            self._emit_ui(
                state=RobotState.IDLE,
                emotion=Emotion.CURIOUS.value,
                subtitle_user="(未听清语音)",
                subtitle_ai="咦，刚刚环境有点吵没听清，可以再说一遍吗？",
                source_engine="asr_empty",
            )
            return {
                "ok": False,
                "error": "asr_empty",
                "ui_state": self.ui_frame.to_dict(),
            }
        return self.handle_user_text(recognized, synthesize_audio=synthesize_audio)

    def handle_sensor_message(
        self,
        msg: Dict[str, Any],
        synthesize_audio: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """消费 ESP32-S3 上报的遥测与传感器触发事件（VL53L0X / MPU6050 / 触摸）."""
        msg_type = msg.get("type")
        data = msg.get("data") or {}
        now = time.time()

        if msg_type == "telemetry":
            with self._lock:
                self.sensor.distance_mm = int(data.get("distance_mm", self.sensor.distance_mm))
                self.sensor.roll_deg = float(data.get("roll", self.sensor.roll_deg))
                self.sensor.pitch_deg = float(data.get("pitch", self.sensor.pitch_deg))
                self.sensor.yaw_servo = int(data.get("yaw_servo", self.sensor.yaw_servo))
                self.sensor.pitch_servo = int(data.get("pitch_servo", self.sensor.pitch_servo))
                self.sensor.vbat = float(data.get("vbat", self.sensor.vbat))
                self.sensor.updated_at = now

            # 若遥测发现剧烈倾斜超阈值，自动升级为 imu_alert
            if (
                abs(self.sensor.roll_deg) > self.imu_tilt_alert_deg
                or abs(self.sensor.pitch_deg) > self.imu_tilt_alert_deg
            ):
                return self._trigger_reflex("imu_alert", data, synthesize_audio=synthesize_audio)
            return None

        if msg_type == "event":
            ev = str(msg.get("event", "")).strip().lower()
            with self._lock:
                if ev == "proximity" and "distance_mm" in data:
                    self.sensor.distance_mm = int(data["distance_mm"])
                elif ev == "imu_alert":
                    self.sensor.shake = bool(data.get("shake", True))
                    self.sensor.roll_deg = float(data.get("roll", self.sensor.roll_deg))
                elif ev == "touch":
                    self.sensor.touch_pressed = bool(data.get("pressed", True))
                self.sensor.updated_at = now
            return self._trigger_reflex(ev, data, synthesize_audio=synthesize_audio)

        return None

    def _trigger_reflex(
        self,
        event_name: str,
        data: Dict[str, Any],
        synthesize_audio: bool = True,
    ) -> Optional[Dict[str, Any]]:
        now = time.time()
        cd = self.cooldowns.get(event_name, 5.0)
        last_ts = self._last_reflex_ts.get(event_name, 0.0)
        if now - last_ts < cd:
            return None

        # 靠近打招呼仅在待机 IDLE 时触发，避免打断正在进行的对话
        if event_name == "proximity":
            dist = int(data.get("distance_mm", 300))
            if dist > self.proximity_greet_mm or self.state not in (
                RobotState.IDLE,
                RobotState.SLEEP,
            ):
                return None

        reflex_intent = build_sensor_reflex(event_name, data)
        if reflex_intent is None:
            return None

        self._last_reflex_ts[event_name] = now
        label_map = {
            "touch": "[传感器: 摸头触发]",
            "proximity": f"[传感器: 有人靠近 {data.get('distance_mm', 280)}mm]",
            "imu_alert": "[传感器: 姿态摇晃告警]",
        }
        return self._dispatch_intent(
            reflex_intent,
            user_text=label_map.get(event_name, f"[传感器: {event_name}]"),
            synthesize_audio=synthesize_audio,
        )

    def trigger_demo_scene(self, scene_id: str, synthesize_audio: bool = True) -> Dict[str, Any]:
        """触发比赛现场备用演示剧本（配合成员5：济宁下小雨）."""
        intent = DEMO_SCENES.get(scene_id)
        if intent is None:
            return {"ok": False, "error": f"unknown_scene:{scene_id}"}
        return self._dispatch_intent(
            intent,
            user_text=f"[演示剧本: {scene_id}]",
            synthesize_audio=synthesize_audio,
        )

    def get_status_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "robot_name": self.robot_name,
                "ui_state": self.ui_frame.to_dict(),
                "sensor": self.sensor.__dict__,
                "last_esp32_frame": (
                    self.last_esp32_frame.to_dict() if self.last_esp32_frame else None
                ),
                "history_turns": len(self.history) // 2,
                "esp32_simulator": (
                    self.esp32_transport.get_simulator_state()
                    if hasattr(self.esp32_transport, "get_simulator_state")
                    else None
                ),
            }
