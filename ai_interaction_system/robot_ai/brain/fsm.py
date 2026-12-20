"""燃油车 AI 行动副驾核心状态机（FSM）：集成远距非标路障低延迟预警、类 Muse 安全门控助理、下车防遗忘、导航协作与多模型商热切换."""

from __future__ import annotations

import base64
import copy
import io
import json
import logging
import re
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from robot_ai.brain.action_compiler import ActionCompiler
from robot_ai.brain.dashcam import DashcamRecorder
from robot_ai.brain.fast_rules import FastRuleMatcher
from robot_ai.brain.hazard_detector import DistantHazardDetector
from robot_ai.brain.journal import TripJournal
from robot_ai.brain.llm_providers import MultiProviderAIEngine
from robot_ai.brain.mcp_hub import CloudMCPAndRobotHub
from robot_ai.brain.muse_agent import MusePersonalAgent
from robot_ai.brain.navigation import NavigationCollaborator
from robot_ai.brain.persona import (
    DEMO_SCENES,
    build_sensor_reflex,
    build_wake_greeting,
    is_vision_query,
)
from robot_ai.brain.reminders import ParkingReminderManager
from robot_ai.brain.speech_providers import SpeechEngine, estimate_speech_duration_sec
from robot_ai.brain.voice_emotion import VoiceEmotionDetector
from robot_ai.brain.voice_emotion_schema import EMOTION_REACTIONS, VOICE_EMOTION_CLASSES
from robot_ai.brain.weather import LiveWeatherService
from robot_ai.config_loader import save_runtime_profile
from robot_ai.pinecone.wake_words import WakeWordManager
from robot_ai.protocol.schemas import (
    Emotion,
    Esp32CommandFrame,
    FaceMotion,
    LLMIntentOutput,
    LightMode,
    RobotState,
    SensorSnapshot,
    UIStateFrame,
    VALID_SKINS,
    resolve_tuanzi_and_esp_face,
)

logger = logging.getLogger(__name__)

_HAZARD_VOICE_KEYWORDS = ("扫描路障", "远处路障", "前面有危险", "有没有滑坡", "山体滑坡", "倒树", "塌方", "落石")
_ENGINE_OFF_VOICE_KEYWORDS = ("熄火了", "停好车了", "准备下车", "我到站了", "模拟熄火")
_MUSE_APPROVE_WORDS = ("确认", "授权", "好的", "可以", "发吧", "发送", "发出去", "发过去", "发飞书", "下单", "订吧", "执行", "同意", "没问题", "行")
_MUSE_CANCEL_WORDS = ("取消", "不用了", "算了", "别发", "不发了", "不订了", "放弃")

SCENARIO_MODES: Dict[str, Dict[str, Any]] = {
    "highway_guard": {
        "id": "highway_guard",
        "name": "长途护航",
        "desc": "开启后置镜头高频自动巡检 + 冰蓝提神灯 + 标准喊词唤醒",
        "wake_mode": "wake_word",
        "wake_threshold": 0.30,
        "patrol_enabled": True,
        "patrol_interval_sec": 2.0,
        "light_mode": LightMode.SOLID.value,
        "light_color": "#38B6FF",
        "light_brightness": 78,
        "enter_moku": False,
        "volume_pct": 85,
        "speech": "已进入长途护航模式，后置镜头前路高频巡检与冰蓝提神灯已开启，一路平安。",
    },
    "traffic_relax": {
        "id": "traffic_relax",
        "name": "堵车解压",
        "desc": "暖橙舒缓灯 + 敲木鱼积功德解压 + 轻快喊词陪聊",
        "wake_mode": "wake_word",
        "wake_threshold": 0.28,
        "patrol_enabled": False,
        "patrol_interval_sec": 2.0,
        "light_mode": LightMode.BREATHE.value,
        "light_color": "#FF8C32",
        "light_brightness": 68,
        "enter_moku": True,
        "volume_pct": 75,
        "speech": "已切换堵车解压模式，暖橙氛围灯已点亮，拍拍我或敲台面一起敲木鱼消消气。",
    },
    "demo_booth": {
        "id": "demo_booth",
        "name": "展厅演示",
        "desc": "高抗噪喊词唤醒 (0.38) + 90% 清晰音量 + 随时一键演练",
        "wake_mode": "wake_word",
        "wake_threshold": 0.38,
        "patrol_enabled": False,
        "patrol_interval_sec": 2.0,
        "light_mode": LightMode.BREATHE.value,
        "light_color": "#00D4FF",
        "light_brightness": 75,
        "enter_moku": False,
        "volume_pct": 90,
        "speech": "已进入展厅演示模式，防旁人误触灵敏度已拉高，喊团子随时互动。",
    },
    "night_care": {
        "id": "night_care",
        "name": "夜间护眼",
        "desc": "点按对讲免打扰 + 低亮薄荷护眼灯 + 55% 柔和音量 + 柔和巡检",
        "wake_mode": "tap_talk",
        "wake_threshold": 0.35,
        "patrol_enabled": True,
        "patrol_interval_sec": 3.0,
        "light_mode": LightMode.BREATHE.value,
        "light_color": "#2EE89E",
        "light_brightness": 28,
        "enter_moku": False,
        "volume_pct": 55,
        "speech": "已切换夜间护眼模式，灯光与音量已调柔，待机免打扰，需要时点我即可说话。",
    },
}


class InteractionOrchestrator:
    """AI 副驾编排中枢（既可单机运行在松果 CAM 车端主机，也可部署在华硕 GX10 私有大脑节点）."""

    def __init__(
        self,
        cfg: Dict[str, Any],
        esp32_transport: Optional[Any] = None,
        camera_capture_fn: Optional[Callable[[], Optional[bytes]]] = None,
        camera_stream_fn: Optional[Callable[[float], Any]] = None,
        enable_watchdog: bool = True,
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
        self.llm_engine = MultiProviderAIEngine(cfg)
        self.compiler = ActionCompiler(cfg.get("hardware", {}))
        self.speech_engine = SpeechEngine(cfg)
        self.esp32_transport = esp32_transport
        self.camera_capture_fn = camera_capture_fn
        self.camera_stream_fn = camera_stream_fn

        base_root = Path(__file__).resolve().parent.parent.parent
        snap_dir_cfg = cfg.get("camera", {}).get("save_dir", "./cache/snapshots")
        snap_dir = Path(snap_dir_cfg) if Path(snap_dir_cfg).is_absolute() else (base_root / snap_dir_cfg)
        self.journal = TripJournal(snapshot_dir=snap_dir)
        self.dashcam = DashcamRecorder(
            save_dir=snap_dir.parent / "dashcam",
            camera_stream_fn=camera_stream_fn,
        )

        rem_path_cfg = cfg.get("reminders", {}).get("store_path", "./config/reminders.json")
        rem_path = Path(rem_path_cfg) if Path(rem_path_cfg).is_absolute() else (base_root / rem_path_cfg)
        self.reminders = ParkingReminderManager(store_path=rem_path)
        wake_path = rem_path.parent / "wake_words.json"
        self.wake_words = WakeWordManager(store_path=wake_path)
        self.mcp_hub = CloudMCPAndRobotHub(store_path=rem_path.parent / "mcp_channels.json")
        self.nav = NavigationCollaborator(cfg)
        self.weather = LiveWeatherService(default_city=self.nav.origin_city)
        self.muse = MusePersonalAgent(
            cfg, nav=self.nav, mcp_hub=self.mcp_hub, llm_engine=self.llm_engine
        )
        self.active_timers: List[Dict[str, Any]] = []
        self.last_weather: Optional[Dict[str, Any]] = None
        hazard_mode = str(cfg.get("hazard_vision", {}).get("engine_mode", "local_first"))
        self.hazard_detector = DistantHazardDetector(self.llm_engine, engine_mode=hazard_mode)

        ve_cfg = cfg.get("voice_emotion", {})
        self.voice_emotion_enabled: bool = bool(ve_cfg.get("enabled", True))
        ve_engine = str(ve_cfg.get("engine", "edge")).strip().lower()
        if ve_engine not in ("edge", "gx10", "auto"):
            ve_engine = "edge"
        self.voice_emotion_engine: str = ve_engine
        self.voice_emotion_gx10_url: str = (
            str(ve_cfg.get("gx10_url", "http://172.20.10.5:8088/v1/voice/emotion")).strip()
            or "http://172.20.10.5:8088/v1/voice/emotion"
        )
        self.voice_emotion_speak_reply: bool = bool(ve_cfg.get("speak_reply", True))
        self.voice_emotion_auto_react: bool = bool(ve_cfg.get("auto_react", True))
        self.voice_emotion = VoiceEmotionDetector(
            gx10_url=self.voice_emotion_gx10_url,
            default_engine=self.voice_emotion_engine,
        )
        self._voice_emotion_busy: bool = False
        self._voice_emotion_lock = threading.Lock()
        self.voice_emotion_last_result: Optional[Dict[str, Any]] = None
        self.voice_emotion_history: List[Dict[str, Any]] = []
        self._tuanzi_reply_dir = base_root / "assets" / "edge_models" / "tuanzi_reply_audio"
        self._voice_demo_dir = base_root / "assets" / "edge_models" / "voice_demo_samples"
        self._tuanzi_reply_manifest: Dict[str, List[Dict[str, Any]]] = self._load_tuanzi_reply_manifest()
        self._tuanzi_reply_counters: Dict[str, int] = {}

        self._lock = threading.RLock()
        self.state: RobotState = RobotState.IDLE
        self.sensor = SensorSnapshot()
        self.account: Dict[str, Any] = copy.deepcopy(
            cfg.get(
                "account",
                {
                    "logged_in": True,
                    "username": "燃油车车主",
                    "car_model": "经典燃油车 (无智驾)",
                    "active_provider": self.llm_engine.active_provider,
                },
            )
        )

        self.current_brightness: int = int(
            cfg.get("hardware", {}).get("light_limits", {}).get("default_brightness", 70)
        )
        self.current_light_hex: str = "#00B4FF"
        self.current_light_mode: str = LightMode.BREATHE.value
        self.current_face_motion: Dict[str, Any] = FaceMotion().to_dict()
        self.imu_eye_x: float = 0.0
        self.imu_eye_y: float = 0.0
        self.imu_tilt_deg: float = 0.0
        self.last_snapshot_url: str = ""
        self.muted: bool = False
        self.active_hazard: Optional[Dict[str, Any]] = None
        self._hazard_clear_at: float = 0.0
        self._muse_off_car_notes: List[str] = []
        self.active_skin: str = str(cfg.get("system", {}).get("default_skin", "tuanzi"))
        if self.active_skin not in VALID_SKINS:
            self.active_skin = "tuanzi"
        self.moku_count: int = 0
        self.moku_mode_active: bool = False
        self._moku_expire_at: float = 0.0

        # 实机后置镜头自动巡检 & 一键场景模式
        hw_cfg = cfg.get("hazard_watch", {})
        self.active_mode: str = "demo_booth"
        self.patrol_enabled: bool = bool(hw_cfg.get("enabled", False))
        self.patrol_interval_sec: float = round(
            max(0.8, min(60.0, float(hw_cfg.get("interval_sec", 2.0)))), 2
        )
        self._next_patrol_mono: float = (time.monotonic() + 0.5) if self.patrol_enabled else 0.0
        self.last_patrol_at: float = 0.0
        self.last_patrol_summary: str = ""
        self.last_patrol_engine: str = ""
        self.patrol_scan_count: int = 0
        self._patrol_clear_streak: int = 0
        self._last_hazard_alert_key: str = ""
        self._last_hazard_alert_mono: float = 0.0
        self._same_hazard_alert_cooldown_sec: float = 6.0
        self.snapshot_seq: int = 0
        self.last_capture_bytes: int = 0
        self.last_capture_at: float = 0.0
        self.recent_snapshots: List[Dict[str, Any]] = []
        self.remote_camera_url: str = ""
        self._patrol_busy: bool = False
        self._alert_audio_lock = threading.Lock()
        self._voice_alerts_dir = Path(__file__).resolve().parent.parent.parent / "assets" / "voice_alerts"
        self._volume_cb: Optional[Callable[[int], int]] = None

        self.history: List[Dict[str, str]] = []
        self.last_interaction_ts: float = time.monotonic()
        self.last_esp32_frame: Optional[Esp32CommandFrame] = None

        self._speaking_until: float = 0.0
        self._expect_followup_after_speech: bool = False
        self._listening_until: float = 0.0

        self._audio_event_id: int = 0
        self._latest_audio_payload: Dict[str, Any] = {}

        self.ui_frame = UIStateFrame(
            state=RobotState.IDLE.value,
            emotion=Emotion.NEUTRAL.value,
            subtitle_ai=f"你好，我是燃油车 AI 行动副驾{self.robot_name}，替你盯前路、办杂事、记下车物品！",
            active_provider=self.llm_engine.active_provider,
            active_provider_label=self.llm_engine.get_active_label(),
        )

        s_cfg = cfg.get("hardware", {}).get("sensor_thresholds", {})
        self.proximity_greet_mm: int = int(s_cfg.get("proximity_greet_mm", 380))
        self.wave_gesture_mm: int = int(s_cfg.get("wave_gesture_mm", 150))
        self.imu_brake_g: float = float(s_cfg.get("imu_brake_g", 0.65))
        self.imu_bump_g: float = float(s_cfg.get("imu_bump_g", 0.85))
        self.imu_tilt_alert_deg: float = float(s_cfg.get("imu_tilt_alert_deg", 35.0))
        self.cooldowns: Dict[str, float] = {
            "touch": float(s_cfg.get("touch_cooldown_sec", 2.0)),
            "proximity": float(s_cfg.get("proximity_cooldown_sec", 25.0)),
            "wave": float(s_cfg.get("wave_cooldown_sec", 1.8)),
            "hard_brake": float(s_cfg.get("imu_cooldown_sec", 4.5)),
            "rapid_accel": float(s_cfg.get("imu_cooldown_sec", 4.5)),
            "rough_bump": float(s_cfg.get("imu_cooldown_sec", 4.5)),
            "imu_alert": float(s_cfg.get("imu_cooldown_sec", 4.5)),
            "sound_impact": 4.0,
            "knock_clap": 0.45,
            "engine_off": 5.0,
        }
        self._last_reflex_ts: Dict[str, float] = {}
        self._ui_listeners: List[Callable[[UIStateFrame], None]] = []

        self._stop_event = threading.Event()
        self._watchdog_thread: Optional[threading.Thread] = None
        if enable_watchdog:
            self._watchdog_thread = threading.Thread(
                target=self._watchdog_loop, name="FSMWatchdog", daemon=True
            )
            self._watchdog_thread.start()

    def close(self) -> None:
        self._stop_event.set()
        try:
            self.dashcam.close()
        except Exception:
            pass

    def _watchdog_loop(self) -> None:
        """后台守护：状态自动回落 + 清除过期路障横幅 + 驾驶负荷恢复平稳后自动播报暂缓的 Muse 事务."""
        while not self._stop_event.wait(0.2):
            now = time.monotonic()
            prompt_deferred_task = None
            with self._lock:
                if self.active_hazard and self._hazard_clear_at > 0 and now >= self._hazard_clear_at:
                    self.active_hazard = None
                    self._hazard_clear_at = 0.0
                    self._patrol_clear_streak = 0
                    self._last_hazard_alert_key = ""
                    self._last_hazard_alert_mono = 0.0

                if self.moku_mode_active and self._moku_expire_at > 0 and now >= self._moku_expire_at:
                    self.moku_mode_active = False
                    self._moku_expire_at = 0.0
                    if self.state == RobotState.IDLE and self.ui_frame.emotion == Emotion.MOKU.value:
                        self._emit_ui(
                            state=RobotState.IDLE,
                            emotion=Emotion.NEUTRAL.value,
                            source_engine="fsm:moku_timeout",
                        )

                load_info = self.muse.update_driving_load(
                    roll_deg=self.sensor.roll_deg,
                    accel_x_g=self.sensor.accel_x_g,
                    accel_y_g=self.sensor.accel_y_g,
                    shake=False,
                    hazard_active=self.active_hazard is not None,
                )
                if load_info.get("became_safe_for_prompt"):
                    prompt_deferred_task = load_info.get("pending_task")

                if self.state in (RobotState.SPEAKING, RobotState.ALERT) and self._speaking_until > 0 and now >= self._speaking_until:
                    self._speaking_until = 0.0
                    if self._expect_followup_after_speech:
                        self._listening_until = now + self.followup_window_sec
                        self._emit_ui(
                            state=RobotState.LISTENING,
                            emotion=Emotion.CURIOUS.value,
                            source_engine="fsm:followup",
                        )
                    elif self.moku_mode_active and self.active_hazard is None:
                        self.current_face_motion = FaceMotion().to_dict()
                        self._emit_ui(
                            state=RobotState.IDLE,
                            emotion=Emotion.MOKU.value,
                            source_engine="fsm:moku_hold",
                        )
                    else:
                        self.current_face_motion = FaceMotion().to_dict()
                        self._emit_ui(
                            state=RobotState.IDLE,
                            emotion=Emotion.NEUTRAL.value,
                            source_engine="fsm:idle",
                        )
                elif self.state == RobotState.LISTENING and self._listening_until > 0 and now >= self._listening_until:
                    self._listening_until = 0.0
                    self.current_face_motion = FaceMotion().to_dict()
                    self._emit_ui(
                        state=RobotState.IDLE,
                        emotion=Emotion.MOKU.value if self.moku_mode_active else Emotion.NEUTRAL.value,
                        source_engine="fsm:idle",
                    )
                elif (
                    self.state == RobotState.IDLE
                    and not self.moku_mode_active
                    and self.sleep_timeout_sec > 0
                    and (now - self.last_interaction_ts) >= self.sleep_timeout_sec
                ):
                    self._emit_ui(
                        state=RobotState.SLEEP,
                        emotion=Emotion.SLEEPY.value,
                        subtitle_ai="长时间静置，已进入省电休眠模式，叫我或摸摸头即可唤醒。",
                        source_engine="fsm:auto_sleep",
                    )

            if prompt_deferred_task:
                intent = LLMIntentOutput(
                    reply=f"车辆已恢复平稳。{prompt_deferred_task['confirm_speech']}",
                    emotion=Emotion.CURIOUS.value,
                    actions=["look_left", "nod"],
                    light={"mode": LightMode.BREATHE.value, "color": "#00E5FF", "brightness": 78},
                    expect_followup=True,
                    source="muse:safe_resume",
                )
                self._dispatch_intent(
                    intent,
                    user_text="[驾驶恢复平稳 · 发起授权确认]",
                    synthesize_audio=True,
                    journal_category="muse",
                )

            run_patrol = False
            with self._lock:
                if (
                    self.patrol_enabled
                    and not self._patrol_busy
                    and (self.camera_capture_fn is not None or bool(self.remote_camera_url))
                    and now >= self._next_patrol_mono
                ):
                    self._patrol_busy = True
                    self._next_patrol_mono = now + max(0.8, float(self.patrol_interval_sec))
                    run_patrol = True
            if run_patrol:
                threading.Thread(
                    target=self._run_patrol_tick,
                    name="HazardPatrolTick",
                    daemon=True,
                ).start()
            else:
                try:
                    self.hazard_detector.maybe_unload_idle(patrol_enabled=bool(self.patrol_enabled))
                except Exception:
                    pass

            due_timers: List[Dict[str, Any]] = []
            with self._lock:
                remaining: List[Dict[str, Any]] = []
                for tm in self.active_timers:
                    if now >= float(tm.get("fire_mono", 0.0)):
                        due_timers.append(tm)
                    else:
                        remaining.append(tm)
                if due_timers:
                    self.active_timers = remaining
            for tm in due_timers:
                msg = str(tm.get("message") or "定时提醒时间到啦！")
                intent = LLMIntentOutput(
                    reply=f"叮咚！定时提醒时间到啦：{msg}",
                    emotion=Emotion.HAPPY.value,
                    actions=["nod", "happy_dance"],
                    light={"mode": LightMode.BLINK.value, "color": "#FFD000", "brightness": 80, "period_ms": 400},
                    expect_followup=False,
                    source="timer:fired",
                )
                self._dispatch_intent(
                    intent,
                    user_text=f"[到点定时提醒: {msg}]",
                    synthesize_audio=False,
                    journal_category="reminder",
                )
                try:
                    self.mcp_hub.broadcast_to_matching_channels(
                        title="定时提醒时间到",
                        content=msg,
                        tag_hint="self",
                        event="timer_fired",
                    )
                except Exception:
                    pass

    def notify_playback_done(self) -> Dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            self._speaking_until = 0.0
            if self.state in (RobotState.SPEAKING, RobotState.ALERT):
                if self._expect_followup_after_speech:
                    self._listening_until = now + self.followup_window_sec
                    self._emit_ui(
                        state=RobotState.LISTENING,
                        emotion=Emotion.CURIOUS.value,
                        source_engine="fsm:playback_done_followup",
                    )
                else:
                    self.current_face_motion = FaceMotion().to_dict()
                    self._emit_ui(
                        state=RobotState.IDLE,
                        emotion=Emotion.MOKU.value if self.moku_mode_active else Emotion.NEUTRAL.value,
                        source_engine="fsm:playback_done_idle",
                    )
            return {"ok": True, "ui_state": self.ui_frame.to_dict()}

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
            muse_st = self.muse.get_state()
            tuanzi_state, esp_face_cmd = resolve_tuanzi_and_esp_face(state.value, emotion)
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
                face_motion=dict(self.current_face_motion),
                imu_eye_x=self.imu_eye_x,
                imu_eye_y=self.imu_eye_y,
                imu_tilt_deg=self.imu_tilt_deg,
                active_provider=self.llm_engine.active_provider,
                active_provider_label=self.llm_engine.get_active_label(),
                source_engine=source_engine,
                audio_event_id=self._audio_event_id,
                last_snapshot_url=self.last_snapshot_url,
                muted=self.muted,
                driving_load=muse_st["driving_load"],
                driving_load_reason=muse_st["driving_load_reason"],
                pending_muse=muse_st["pending_task"],
                active_hazard=self.active_hazard,
                active_nav=self.nav.active_trip,
                active_skin=self.active_skin,
                tuanzi_state=tuanzi_state,
                esp_face_cmd=esp_face_cmd,
                moku_count=self.moku_count,
                timestamp=time.time(),
            )
            self.ui_frame = frame

        for cb in list(self._ui_listeners):
            try:
                cb(frame)
            except Exception as exc:
                logger.debug("UI listener 回调忽略异常: %s", exc)
        return frame

    def _capture_camera_if_available(self, provided_jpeg: Optional[bytes] = None) -> Optional[bytes]:
        if provided_jpeg:
            return provided_jpeg
        # 若配置了远程松果相机源（如 Mac 通过 USB 10.33.59.1 或 Wi-Fi 拉取松果实时画面）
        remote_url = self.remote_camera_url.strip()
        if remote_url:
            try:
                from robot_ai.net_utils import urlopen_smart

                target = remote_url.rstrip("/")
                if not target.endswith("/api/v1/camera/preview"):
                    target = f"{target}/api/v1/camera/preview"
                with urlopen_smart(target, timeout=6.0) as resp:
                    data = resp.read()
                    if data and data[:2] == b"\xff\xd8":
                        return data
            except Exception as exc:
                logger.warning("远程松果相机源抓拍失败 (%s): %s", remote_url, exc)
        if self.camera_capture_fn is not None:
            try:
                return self.camera_capture_fn()
            except Exception as exc:
                logger.warning("后置摄像头抓拍失败: %s", exc)
        return None

    def _dispatch_intent(
        self,
        intent: LLMIntentOutput,
        user_text: str = "",
        synthesize_audio: bool = True,
        snapshot_jpeg: Optional[bytes] = None,
        journal_category: str = "chat",
    ) -> Dict[str, Any]:
        target_state = RobotState.SPEAKING
        if intent.source == "fast_rule:sleep":
            target_state = RobotState.SLEEP
        elif (
            intent.source in ("reflex:hard_brake", "reflex:sound_impact", "demo:brake_alert")
            or (intent.source.startswith("hazard:") and intent.source != "hazard:clear")
        ):
            target_state = RobotState.ALERT

        snapshot_fname = ""
        if intent.save_snapshot:
            jpeg = self._capture_camera_if_available(snapshot_jpeg)
            if jpeg:
                tag = "hazard" if intent.source.startswith("hazard:") else (
                    "brake" if "brake" in intent.source else "road"
                )
                snapshot_fname = self.journal.save_snapshot_bytes(jpeg, tag=tag)

        audio_bytes = b""
        audio_b64 = ""
        audio_format = "wav"
        if synthesize_audio and intent.reply and not self.muted:
            audio_bytes, audio_format = self.speech_engine.synthesize_speech(intent.reply)
            audio_b64 = base64.b64encode(audio_bytes).decode("ascii")

        speech_dur = (
            estimate_speech_duration_sec(intent.reply, audio_bytes, audio_format)
            if intent.reply
            else 0.8
        )

        with self._lock:
            face_motion, esp_frame = self.compiler.compile(
                intent, target_state=target_state.value, active_skin=self.active_skin
            )
            self.current_face_motion = face_motion.to_dict()
            if esp_frame.light:
                self.current_light_hex = esp_frame.light.hex_color
                self.current_light_mode = esp_frame.light.mode
                self.current_brightness = esp_frame.light.brightness

            if snapshot_fname:
                self.last_snapshot_url = f"/api/v1/snapshots/{snapshot_fname}"

            self.last_esp32_frame = esp_frame
            now_mono = time.monotonic()
            self.last_interaction_ts = now_mono

            if target_state in (RobotState.SPEAKING, RobotState.ALERT):
                self._speaking_until = now_mono + speech_dur
                self._expect_followup_after_speech = bool(intent.expect_followup)
                self._listening_until = 0.0
            else:
                self._speaking_until = 0.0
                self._listening_until = 0.0

            if audio_b64:
                self._audio_event_id += 1
                self._latest_audio_payload = {
                    "audio_event_id": self._audio_event_id,
                    "audio_base64": audio_b64,
                    "audio_format": audio_format,
                    "reply": intent.reply,
                    "duration_sec": round(speech_dur, 2),
                    "timestamp": time.time(),
                }

        hw_ack = None
        if self.esp32_transport is not None:
            hw_ack = self.esp32_transport.send_frame(esp_frame)

        if user_text or snapshot_fname:
            self.journal.record_event(
                category=journal_category,
                title=user_text[:28] if user_text else intent.source,
                detail=intent.reply,
                emotion=intent.emotion,
                engine=intent.source,
                snapshot_filename=snapshot_fname,
            )

        ui_snapshot = self._emit_ui(
            state=target_state,
            emotion=intent.emotion,
            subtitle_user=user_text,
            subtitle_ai=intent.reply,
            source_engine=intent.source,
        )

        return {
            "ok": True,
            "user_text": user_text,
            "intent": intent.to_dict(),
            "face_motion": face_motion.to_dict(),
            "esp32_frame": esp_frame.to_dict(),
            "esp32_json_line": esp_frame.to_json_line().strip(),
            "hardware_ack": hw_ack,
            "ui_state": ui_snapshot.to_dict(),
            "audio_event_id": self._audio_event_id,
            "audio_base64": audio_b64,
            "audio_format": audio_format,
            "speech_duration_sec": round(speech_dur, 2),
            "snapshot_url": f"/api/v1/snapshots/{snapshot_fname}" if snapshot_fname else "",
            "followup_window_sec": self.followup_window_sec if intent.expect_followup else 0.0,
        }

    def get_latest_audio(self, since_id: int = 0) -> Dict[str, Any]:
        with self._lock:
            if self._audio_event_id > since_id and self._latest_audio_payload:
                return {"ok": True, "has_new": True, **self._latest_audio_payload}
            return {"ok": True, "has_new": False, "audio_event_id": self._audio_event_id}

    # ===== 1. 远距离突发非标路障低延迟扫描与预警 =====

    def set_volume_callback(self, cb: Callable[[int], int]) -> None:
        self._volume_cb = cb

    def set_remote_camera_source(self, base_url: str) -> Dict[str, Any]:
        """设置或清空远程松果相机源 URL（支持 USB 10.33.59.1 或 Wi-Fi IP，留空则使用本机后置摄像头）."""
        val = str(base_url or "").strip()
        if val and not val.startswith("http://") and not val.startswith("https://"):
            val = f"http://{val}"
        with self._lock:
            self.remote_camera_url = val
        return self.get_hazard_patrol_state()

    def _record_snapshot_meta(self, url: str, byte_len: int, label: str, is_danger: bool = False) -> int:
        with self._lock:
            self.snapshot_seq += 1
            seq = self.snapshot_seq
            self.last_snapshot_url = url
            self.ui_frame.last_snapshot_url = url
            self.last_capture_bytes = int(byte_len)
            self.last_capture_at = time.time()
            entry = {
                "seq": seq,
                "url": url,
                "bytes": int(byte_len),
                "label": label,
                "is_danger": bool(is_danger),
                "time_str": time.strftime("%H:%M:%S", time.localtime()),
            }
            self.recent_snapshots.insert(0, entry)
            self.recent_snapshots = self.recent_snapshots[:8]
            return seq

    def capture_live_preview_jpeg(self) -> Optional[bytes]:
        """抓取一帧后置实景并覆写 latest_road.jpg，供手机伴侣页与调试台实时预览."""
        jpeg = self._capture_camera_if_available(None)
        if jpeg:
            fname = self.journal.save_latest_preview(jpeg)
            self._record_snapshot_meta(
                url=f"/api/v1/snapshots/{fname}",
                byte_len=len(jpeg),
                label="实时画面回传",
                is_danger=False,
            )
            return jpeg
        existing = self.journal.get_snapshot_path("latest_road.jpg")
        return existing.read_bytes() if existing is not None else None

    def capture_travel_photo(self, caption: str = "", source: str = "web") -> Dict[str, Any]:
        """调用后置摄像头真实抓拍一张旅拍照片并落盘至旅拍相册."""
        jpeg = self._capture_camera_if_available(None)
        if not jpeg:
            return {
                "ok": False,
                "error": "camera_unavailable",
                "ui_state": self.ui_frame.to_dict(),
            }
        self.journal.snapshot_dir.mkdir(parents=True, exist_ok=True)
        now_ts = time.time()
        fname = f"travel_{time.strftime('%Y%m%d_%H%M%S', time.localtime(now_ts))}_{uuid.uuid4().hex[:4]}.jpg"
        target = self.journal.snapshot_dir / fname
        target.write_bytes(jpeg)

        cap = str(caption or "").strip() or "旅拍实拍留影"
        src = str(source or "web").strip() or "web"
        photo_url = f"/api/v1/snapshots/{fname}"
        download_url = f"/api/v1/media/download/photo/{fname}"

        self.journal.record_event(
            category="travel_photo",
            title=cap[:28],
            detail=cap,
            emotion=Emotion.HAPPY.value,
            engine=f"travel_photo:{src}",
            snapshot_filename=fname,
        )
        self._record_snapshot_meta(
            url=photo_url,
            byte_len=len(jpeg),
            label=f"旅拍: {cap[:16]}",
            is_danger=False,
        )

        with self._lock:
            hazard_active = self.active_hazard is not None
        if hazard_active:
            ui_frame = self.ui_frame
        else:
            ui_frame = self._emit_ui(
                state=RobotState.IDLE,
                emotion=Emotion.HAPPY.value,
                subtitle_user=f"[{src}: {cap}]",
                subtitle_ai="旅拍照片已保存，可在手机/电脑旅拍相册查看和导出！",
                source_engine=f"travel_photo:{src}",
            )

        return {
            "ok": True,
            "photo": {
                "filename": fname,
                "url": photo_url,
                "download_url": download_url,
                "bytes": len(jpeg),
                "size_kb": round(len(jpeg) / 1024, 1),
                "mtime": now_ts,
                "time_str": time.strftime("%m-%d %H:%M:%S", time.localtime(now_ts)),
                "caption": cap,
                "category": "travel",
                "label": "旅拍留影",
                "source": src,
            },
            "ui_state": ui_frame.to_dict(),
        }

    def list_saved_photos(self, limit: int = 60) -> List[Dict[str, Any]]:
        """扫描旅拍与路障抓拍目录，返回除 latest_road.jpg 外的全部图片（按修改时间倒序）."""
        snap_dir = self.journal.snapshot_dir
        if not snap_dir.exists() or not snap_dir.is_dir():
            return []
        entries: List[tuple[float, Path, int]] = []
        for p in snap_dir.iterdir():
            if not p.is_file():
                continue
            name = p.name
            if name == "latest_road.jpg":
                continue
            if p.suffix.lower() not in (".jpg", ".jpeg"):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            entries.append((st.st_mtime, p, st.st_size))
        entries.sort(key=lambda item: item[0], reverse=True)
        lim = max(1, min(500, int(limit)))
        photos: List[Dict[str, Any]] = []
        for mtime, p, sz in entries[:lim]:
            name = p.name
            is_travel = name.startswith("travel_")
            photos.append(
                {
                    "filename": name,
                    "url": f"/api/v1/snapshots/{name}",
                    "download_url": f"/api/v1/media/download/photo/{name}",
                    "bytes": sz,
                    "size_kb": round(sz / 1024, 1),
                    "mtime": mtime,
                    "time_str": time.strftime("%m-%d %H:%M:%S", time.localtime(mtime)),
                    "category": "travel" if is_travel else "hazard",
                    "label": "旅拍留影" if is_travel else "路障/巡检抓拍",
                }
            )
        return photos

    def build_media_export_zip(self) -> bytes:
        """零压缩瞬时打包最多 40 张最新旅拍/路障照片与 6 段最新/锁定行车录像."""
        buf = io.BytesIO()
        photos = self.list_saved_photos(limit=40)
        clips_raw = self.dashcam.get_state().get("clips", [])
        clips_sorted = sorted(
            clips_raw,
            key=lambda c: (0 if c.get("locked") else 1, -float(c.get("started_at", 0.0))),
        )[:6]

        exported_photos = 0
        exported_clips = 0
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_STORED) as zf:
            for item in photos:
                fname = item["filename"]
                p = self.journal.snapshot_dir / fname
                try:
                    if p.exists() and p.is_file():
                        zf.writestr(f"photos/{fname}", p.read_bytes())
                        exported_photos += 1
                except Exception as exc:
                    logger.debug("ZIP 跳过照片 %s: %s", fname, exc)

            for clip in clips_sorted:
                cid = str(clip.get("id", "")).strip()
                if not cid:
                    continue
                try:
                    fp = self.dashcam.get_download_file(cid)
                    if fp is not None and fp.exists() and fp.is_file():
                        zf.writestr(f"dashcam/{fp.name}", fp.read_bytes())
                        exported_clips += 1
                except Exception as exc:
                    logger.debug("ZIP 跳过行车录像 %s: %s", cid, exc)

            readme_lines = [
                "StarCone 星果车端媒体一键导出包",
                f"导出时间: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())}",
                f"包含照片: {exported_photos} 张 (photos/)",
                f"包含行车录像: {exported_clips} 段 (dashcam/)",
                "",
                "PineCam 车端真实存储路径:",
                f"  旅拍/抓拍相册: {self.journal.snapshot_dir}",
                f"  行车记录仪录像: {self.dashcam.save_dir}",
                "",
            ]
            zf.writestr("README.txt", "\n".join(readme_lines).encode("utf-8"))

        return buf.getvalue()

    def get_hazard_patrol_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "enabled": self.patrol_enabled,
                "interval_sec": round(float(self.patrol_interval_sec), 2),
                "camera_available": (self.camera_capture_fn is not None) or bool(self.remote_camera_url),
                "remote_camera_url": self.remote_camera_url,
                "busy": self._patrol_busy,
                "scan_count": self.patrol_scan_count,
                "snapshot_seq": self.snapshot_seq,
                "last_capture_bytes": self.last_capture_bytes,
                "last_capture_at": self.last_capture_at,
                "last_patrol_at": self.last_patrol_at,
                "last_summary": self.last_patrol_summary,
                "last_engine": self.last_patrol_engine,
                "last_snapshot_url": self.last_snapshot_url,
                "recent_snapshots": list(self.recent_snapshots),
            }

    def set_hazard_patrol(
        self, enabled: bool, interval_sec: Optional[float] = None
    ) -> Dict[str, Any]:
        with self._lock:
            self.patrol_enabled = bool(enabled)
            if interval_sec is not None:
                try:
                    self.patrol_interval_sec = round(max(0.8, min(60.0, float(interval_sec))), 2)
                except (TypeError, ValueError):
                    pass
            self._next_patrol_mono = time.monotonic() + 0.2 if self.patrol_enabled else 0.0
        logger.info(
            "后置镜头远距路障自动巡检已%s (间隔 %.2fs)",
            "开启" if self.patrol_enabled else "关闭",
            self.patrol_interval_sec,
        )
        return self.get_hazard_patrol_state()

    def _run_patrol_tick(self) -> None:
        try:
            self.scan_distant_hazard(synthesize_audio=False, from_patrol=True)
        except Exception as exc:
            logger.warning("后置镜头自动巡检单次异常: %s", exc)
        finally:
            with self._lock:
                self._patrol_busy = False
                if self.patrol_enabled:
                    # 防止单帧推理超长时无间隔死循环占满 CPU，留出极短喘息窗口
                    self._next_patrol_mono = max(self._next_patrol_mono, time.monotonic() + 0.15)

    def get_scenario_modes_payload(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "active_mode": self.active_mode,
                "modes": [
                    {
                        "id": m["id"],
                        "name": m["name"],
                        "desc": m["desc"],
                        "patrol_enabled": m["patrol_enabled"],
                        "wake_mode": m["wake_mode"],
                        "volume_pct": m["volume_pct"],
                    }
                    for m in SCENARIO_MODES.values()
                ],
            }

    def apply_scenario_mode(
        self, mode_id: str, synthesize_audio: bool = False
    ) -> Dict[str, Any]:
        preset = SCENARIO_MODES.get(str(mode_id).strip().lower())
        if not preset:
            return {"ok": False, "error": f"unknown_mode:{mode_id}"}

        with self._lock:
            self.active_mode = preset["id"]
            self.active_hazard = None
            self._hazard_clear_at = 0.0
            self._patrol_clear_streak = 0
            self._last_hazard_alert_key = ""
            self._last_hazard_alert_mono = 0.0

        self.wake_words.update(
            {
                "mode": preset["wake_mode"],
                "threshold": preset["wake_threshold"],
            }
        )
        self.set_hazard_patrol(
            enabled=bool(preset["patrol_enabled"]),
            interval_sec=float(preset["patrol_interval_sec"]),
        )
        vol_applied = int(preset["volume_pct"])
        if self._volume_cb is not None:
            try:
                vol_applied = self._volume_cb(vol_applied)
            except Exception as exc:
                logger.debug("场景模式调整音量跳过: %s", exc)

        if preset["enter_moku"]:
            with self._lock:
                self.moku_mode_active = True
                self._moku_expire_at = time.monotonic() + 300.0
            target_emotion = Emotion.MOKU.value
            target_actions = ["happy_dance"]
        else:
            with self._lock:
                self.moku_mode_active = False
                self._moku_expire_at = 0.0
            target_emotion = Emotion.HAPPY.value
            target_actions = ["nod"]

        intent = LLMIntentOutput(
            reply=preset["speech"],
            emotion=target_emotion,
            actions=target_actions,
            light={
                "mode": preset["light_mode"],
                "color": preset["light_color"],
                "brightness": int(preset["light_brightness"]),
            },
            expect_followup=False,
            source=f"mode:{preset['id']}",
        )
        res = self._dispatch_intent(
            intent,
            user_text=f"[一键场景模式: {preset['name']}]",
            synthesize_audio=synthesize_audio,
            journal_category="chat",
        )
        res["active_mode"] = preset["id"]
        res["mode_name"] = preset["name"]
        res["volume"] = vol_applied
        res["patrol"] = self.get_hazard_patrol_state()
        return res

    def _play_board_hazard_voice_alert(self, hazard_key: str) -> None:
        """在松果板端通过本地离线 WAV 立即播报中文路障语音警告（零联网依赖、不阻塞巡检线程）."""
        if not hazard_key or hazard_key == "clear":
            return
        aplay = shutil.which("aplay")
        if not aplay:
            return
        wav_path = self._voice_alerts_dir / f"{hazard_key}.wav"
        if not wav_path.exists():
            return
        # 若 O5 实时语音对话正占用扬声器，避免音频句柄冲突
        try:
            wk_rt = (self.wake_words.get_state().get("runtime") or {})
            if wk_rt.get("wake_status") in ("listening", "connecting"):
                return
        except Exception:
            pass

        def _worker() -> None:
            if not self._alert_audio_lock.acquire(blocking=False):
                return
            try:
                res = subprocess.run(
                    [aplay, "-q", "-D", "plughw:0,1", str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8.0,
                    check=False,
                )
                if res.returncode != 0:
                    subprocess.run(
                        [aplay, "-q", str(wav_path)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=8.0,
                        check=False,
                    )
            except Exception as exc:
                logger.warning("板端路障离线语音播报异常 (%s): %s", hazard_key, exc)
            finally:
                self._alert_audio_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def scan_distant_hazard(
        self,
        image_bytes: Optional[bytes] = None,
        simulated_hazard: Optional[str] = None,
        synthesize_audio: bool = True,
        from_patrol: bool = False,
    ) -> Dict[str, Any]:
        """远距离非标突发路障专项扫描（山体滑坡 / 路面横倒树木 / 落石塌方 / 深积水）."""
        jpeg = self._capture_camera_if_available(image_bytes)
        result = self.hazard_detector.scan_frame(jpeg, simulated_hazard=simulated_hazard)
        intent = self.hazard_detector.build_alert_intent(result)

        is_danger = result.hazard != "clear" and result.severity != "none"
        now_mono = time.monotonic()
        suppress_repeat_alert = False
        patrol_auto_cleared = False
        with self._lock:
            self.last_patrol_at = time.time()
            self.patrol_scan_count += 1
            self.last_patrol_summary = f"{result.label_zh} ({result.latency_ms}ms)"
            self.last_patrol_engine = result.engine
            prev_hazard_key = str((self.active_hazard or {}).get("hazard", ""))
            if is_danger:
                self._patrol_clear_streak = 0
                same_class = bool(
                    from_patrol
                    and prev_hazard_key == result.hazard
                    and self._last_hazard_alert_key == result.hazard
                    and (now_mono - self._last_hazard_alert_mono) < self._same_hazard_alert_cooldown_sec
                )
                self.moku_mode_active = False
                self._moku_expire_at = 0.0
                self.active_hazard = result.to_dict()
                self._hazard_clear_at = now_mono + 14.0
                self.muse.update_driving_load(hazard_active=True)
                if same_class:
                    suppress_repeat_alert = True
                else:
                    self._last_hazard_alert_key = result.hazard
                    self._last_hazard_alert_mono = now_mono
                    self.dashcam.lock_current(reason=f"路障预警:{result.label_zh}")
            elif from_patrol:
                self._patrol_clear_streak += 1
                if (
                    self.active_hazard is not None
                    and prev_hazard_key != "sound_impact"
                    and self._patrol_clear_streak >= 2
                ):
                    self.active_hazard = None
                    self._hazard_clear_at = 0.0
                    self._last_hazard_alert_key = ""
                    self._last_hazard_alert_mono = 0.0
                    self._speaking_until = 0.0
                    self.muse.update_driving_load(hazard_active=False)
                    patrol_auto_cleared = True
            else:
                self._patrol_clear_streak = 0
                self.active_hazard = None
                self._hazard_clear_at = 0.0
                self._last_hazard_alert_key = ""
                self._last_hazard_alert_mono = 0.0

        # 后台巡检连续 2 帧确认道路畅通 -> 自动解除视觉路障锁定，便于连续测试与顺畅驾驶
        if patrol_auto_cleared:
            self.current_face_motion = FaceMotion().to_dict()
            self._emit_ui(
                state=RobotState.IDLE,
                emotion=Emotion.MOKU.value if self.moku_mode_active else Emotion.NEUTRAL.value,
                subtitle_ai="前方路障已消除，道路恢复畅通，继续安全巡检。",
                source_engine="hazard:patrol_auto_clear",
            )

        # 后台自动巡检且前方道路畅通（或同类别路障短时内重复命中）：静默刷新 latest_road.jpg，避免日志与快照刷屏
        if from_patrol and (not is_danger or suppress_repeat_alert):
            snap_url = self.last_snapshot_url
            if jpeg:
                fname = self.journal.save_latest_preview(jpeg)
                snap_url = f"/api/v1/snapshots/{fname}"
                self._record_snapshot_meta(
                    url=snap_url,
                    byte_len=len(jpeg),
                    label=f"巡检 · {result.label_zh}",
                    is_danger=is_danger,
                )
            if suppress_repeat_alert:
                self.ui_frame.active_hazard = self.active_hazard
            return {
                "ok": True,
                "from_patrol": True,
                "suppressed_repeat": suppress_repeat_alert,
                "auto_cleared": patrol_auto_cleared,
                "hazard_result": result.to_dict(),
                "snapshot_url": snap_url,
                "snapshot_seq": self.snapshot_seq,
                "ui_state": self.ui_frame.to_dict(),
            }

        # 手动扫描即便道路畅通也保存一帧实拍，便于用户在网页立即看到实拍画面
        if jpeg:
            intent.save_snapshot = True

        if is_danger:
            self._play_board_hazard_voice_alert(result.hazard)

        res = self._dispatch_intent(
            intent,
            user_text=f"[{'自动巡检预警' if from_patrol else '远距路障扫描'}: {result.label_zh}]",
            synthesize_audio=synthesize_audio,
            snapshot_jpeg=jpeg,
            journal_category="hard_brake" if is_danger else "vision",
        )
        if jpeg and res.get("snapshot_url"):
            self._record_snapshot_meta(
                url=str(res["snapshot_url"]),
                byte_len=len(jpeg),
                label=result.label_zh,
                is_danger=is_danger,
            )
        res["hazard_result"] = result.to_dict()
        res["snapshot_seq"] = self.snapshot_seq
        res["from_patrol"] = from_patrol
        return res

    # ===== 1.5 7类声音情绪与声学感知引擎（松果本机 ONNX 离线 + GX10 GPU 协同） =====

    def _load_tuanzi_reply_manifest(self) -> Dict[str, List[Dict[str, Any]]]:
        manifest_path = self._tuanzi_reply_dir / "manifest.json"
        if not manifest_path.exists():
            return {}
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except Exception as exc:
            logger.warning("读取团子声音情绪回应音频清单失败: %s", exc)
        return {}

    def _list_voice_demo_samples(self) -> List[Dict[str, Any]]:
        manifest_path = self._voice_demo_dir / "manifest.json"
        items: List[Dict[str, Any]] = []
        if manifest_path.exists():
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for it in raw:
                        if not isinstance(it, dict):
                            continue
                        emo = str(it.get("emotion", "")).strip()
                        if not emo:
                            continue
                        info = EMOTION_REACTIONS.get(emo, {})
                        items.append(
                            {
                                "emotion": emo,
                                "zh_label": str(it.get("zh_label") or info.get("zh_label", emo)),
                                "file": str(it.get("file") or f"{emo}.wav"),
                                "tuanzi_state": str(info.get("tuanzi_state", "idle")),
                            }
                        )
            except Exception as exc:
                logger.warning("读取声音情绪演示样本清单失败: %s", exc)
        if not items:
            for emo in VOICE_EMOTION_CLASSES:
                info = EMOTION_REACTIONS.get(emo, {})
                items.append(
                    {
                        "emotion": emo,
                        "zh_label": str(info.get("zh_label", emo)),
                        "file": f"{emo}.wav",
                        "tuanzi_state": str(info.get("tuanzi_state", "idle")),
                    }
                )
        return items

    def _build_voice_emotion_cfg_dict(self) -> Dict[str, Any]:
        return {
            "enabled": self.voice_emotion_enabled,
            "engine": self.voice_emotion_engine,
            "gx10_url": self.voice_emotion_gx10_url,
            "speak_reply": self.voice_emotion_speak_reply,
            "auto_react": self.voice_emotion_auto_react,
        }

    def _persist_runtime_profile(self) -> None:
        providers_cfg = self.cfg.setdefault("ai_backends", {}).setdefault("providers", {})
        save_runtime_profile(
            self.cfg,
            {
                "account": self.account,
                "ai_backends": {
                    "active_provider": self.cfg["ai_backends"]["active_provider"],
                    "providers": providers_cfg,
                },
                "navigation": self.cfg.get("navigation", {}),
                "muse_agent": self.cfg.get("muse_agent", {}),
                "hazard_vision": self.cfg.get(
                    "hazard_vision", {"engine_mode": self.hazard_detector.engine_mode}
                ),
                "voice_emotion": self._build_voice_emotion_cfg_dict(),
            },
        )

    def _trigger_wake_manual_action(self, action: str) -> None:
        act = action.strip().lower()
        if hasattr(self.wake_words, "trigger_manual_action"):
            self.wake_words.trigger_manual_action(act)
            return
        with self.wake_words._lock:
            self.wake_words.runtime["manual_action"] = act
            self.wake_words.runtime["manual_action_seq"] = (
                int(self.wake_words.runtime.get("manual_action_seq", 0)) + 1
            )

    def get_voice_emotion_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "enabled": self.voice_emotion_enabled,
                "engine": self.voice_emotion_engine,
                "gx10_url": self.voice_emotion_gx10_url,
                "speak_reply": self.voice_emotion_speak_reply,
                "auto_react": self.voice_emotion_auto_react,
                "edge_ready": self.voice_emotion.edge_ready,
                "busy": self._voice_emotion_busy,
                "model_meta": self.voice_emotion.get_model_meta(),
                "last_result": copy.deepcopy(self.voice_emotion_last_result),
                "history": copy.deepcopy(self.voice_emotion_history[:8]),
                "demo_samples": self._list_voice_demo_samples(),
            }

    def _apply_voice_emotion_patch_locked(self, patch: Dict[str, Any]) -> None:
        if "enabled" in patch and patch["enabled"] is not None:
            self.voice_emotion_enabled = bool(patch["enabled"])
        if "engine" in patch and patch["engine"] is not None:
            eng = str(patch["engine"]).strip().lower()
            if eng in ("edge", "gx10", "auto"):
                self.voice_emotion_engine = eng
                self.voice_emotion.default_engine = eng
        if "gx10_url" in patch and patch["gx10_url"] is not None:
            url = str(patch["gx10_url"]).strip().rstrip("/")
            if url:
                self.voice_emotion_gx10_url = url
                self.voice_emotion.gx10_url = url
        if "speak_reply" in patch and patch["speak_reply"] is not None:
            self.voice_emotion_speak_reply = bool(patch["speak_reply"])
        if "auto_react" in patch and patch["auto_react"] is not None:
            self.voice_emotion_auto_react = bool(patch["auto_react"])
        self.cfg["voice_emotion"] = self._build_voice_emotion_cfg_dict()

    def update_voice_emotion_config(
        self, patch: Dict[str, Any], persist: bool = True
    ) -> Dict[str, Any]:
        with self._lock:
            if isinstance(patch, dict):
                self._apply_voice_emotion_patch_locked(patch)
            if persist:
                self._persist_runtime_profile()
        return self.get_voice_emotion_status()

    def _pick_tuanzi_reply_entry(self, emotion: str) -> Optional[Dict[str, Any]]:
        items = self._tuanzi_reply_manifest.get(emotion) or []
        if not items:
            return None
        with self._lock:
            idx = self._tuanzi_reply_counters.get(emotion, 0)
            entry = items[idx % len(items)]
            self._tuanzi_reply_counters[emotion] = idx + 1
        return dict(entry)

    def _play_tuanzi_reply_wav(self, wav_path: Path, emotion: str) -> None:
        """在松果板端通过 aplay 异步播报团子回应 WAV（使用 _alert_audio_lock，O5 实时语音活跃时跳过）."""
        aplay = shutil.which("aplay")
        if not aplay or not wav_path.exists():
            return
        try:
            wk_rt = self.wake_words.get_state().get("runtime") or {}
            if wk_rt.get("wake_status") in ("listening", "connecting"):
                return
        except Exception:
            pass

        def _worker() -> None:
            if not self._alert_audio_lock.acquire(blocking=False):
                return
            try:
                res = subprocess.run(
                    [aplay, "-q", "-D", "plughw:0,1", str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10.0,
                    check=False,
                )
                if res.returncode != 0:
                    subprocess.run(
                        [aplay, "-q", str(wav_path)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10.0,
                        check=False,
                    )
            except Exception as exc:
                logger.warning("声音情绪团子语音回应播报异常 (%s): %s", emotion, exc)
            finally:
                self._alert_audio_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_voice_emotion_result(
        self,
        result: Dict[str, Any],
        speak: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """应用 7 类声音情绪识别结果：严守路障 OBSTACLE 最高优先级 + 驱动表情/灯光/木鱼 + 播放团子语音回应."""
        res = dict(result)
        now_wall = time.time()
        res.setdefault("timestamp", now_wall)
        res.setdefault("time_str", time.strftime("%H:%M:%S", time.localtime(now_wall)))

        emotion = str(res.get("emotion", "neutral_ambient")).strip().lower()
        triggered = bool(res.get("triggered", False))
        should_speak = self.voice_emotion_speak_reply if speak is None else bool(speak)

        reply_entry = self._pick_tuanzi_reply_entry(emotion) if triggered else None
        if reply_entry and reply_entry.get("text"):
            res["reply_text"] = str(reply_entry["text"])
            res["reply_audio_file"] = str(reply_entry.get("file", ""))

        reply_text = str(res.get("reply_text") or "").strip()
        zh_label = str(res.get("zh_label") or EMOTION_REACTIONS.get(emotion, {}).get("zh_label", emotion))
        conf_pct = int(round(float(res.get("confidence", 0.0)) * 100.0))

        with self._lock:
            hazard_locked = self.active_hazard is not None
            auto_react = self.voice_emotion_auto_react
            if hazard_locked:
                res["reaction_suppressed_by_hazard"] = True
            self.voice_emotion_last_result = copy.deepcopy(res)
            self.voice_emotion_history.insert(0, copy.deepcopy(res))
            self.voice_emotion_history = self.voice_emotion_history[:8]

        # 严守路障 OBSTACLE 最高优先级：路障警报激活期间绝不覆盖表情、灯光或状态！
        if hazard_locked:
            return res

        if triggered and auto_react:
            reaction_map: Dict[str, Dict[str, Any]] = {
                "angry_stress": {
                    "emotion": Emotion.MOKU.value,
                    "actions": ["nod"],
                    "light": {"mode": LightMode.BLINK.value, "color": [255, 160, 40], "brightness": 80, "period_ms": 420},
                },
                "tired_yawn": {
                    "emotion": Emotion.DROWSY.value,
                    "actions": ["shake_head"],
                    "light": {"mode": LightMode.BLINK.value, "color": "#00E5FF", "brightness": 85, "period_ms": 300},
                },
                "happy": {
                    "emotion": Emotion.HAPPY.value,
                    "actions": ["happy_dance"],
                    "light": {"mode": LightMode.SOLID.value, "color": [0, 200, 60], "brightness": 76},
                },
                "sad": {
                    "emotion": Emotion.SAD.value,
                    "actions": ["nod"],
                    "light": {"mode": LightMode.BREATHE.value, "color": [0, 80, 220], "brightness": 66},
                },
                "surprised_alert": {
                    "emotion": Emotion.SURPRISED.value,
                    "actions": ["shake_head"],
                    "light": {"mode": LightMode.BLINK.value, "color": [255, 40, 40], "brightness": 85, "period_ms": 280},
                },
                "confused_question": {
                    "emotion": Emotion.CONFUSED.value,
                    "actions": ["look_left"],
                    "light": {"mode": LightMode.SOLID.value, "color": [255, 180, 0], "brightness": 74},
                },
            }
            spec = reaction_map.get(emotion)
            if spec is not None:
                with self._lock:
                    if emotion == "angry_stress":
                        self.moku_mode_active = True
                        self.moku_count += 1
                        self._moku_expire_at = time.monotonic() + 180.0
                    elif emotion in ("tired_yawn", "surprised_alert"):
                        self.moku_mode_active = False
                        self._moku_expire_at = 0.0

                intent = LLMIntentOutput(
                    reply=reply_text or f"检测到你的声音情绪：{zh_label}",
                    emotion=spec["emotion"],
                    actions=list(spec["actions"]),
                    light=dict(spec["light"]),
                    expect_followup=False,
                    source=f"voice_emotion:{emotion}",
                )
                self._dispatch_intent(
                    intent,
                    user_text=f"[声音情绪感知: {zh_label} {conf_pct}%]",
                    synthesize_audio=False,
                    journal_category="voice_emotion",
                )

        if triggered and should_speak and reply_entry and reply_entry.get("file"):
            self._play_tuanzi_reply_wav(self._tuanzi_reply_dir / str(reply_entry["file"]), emotion)

        return res

    def _format_voice_emotion_error(self, exc: Exception, engine: Optional[str]) -> Dict[str, Any]:
        msg = str(exc)
        eff_eng = (engine or self.voice_emotion_engine or "edge").strip().lower()
        if (not self.voice_emotion.edge_ready) and (
            "edge_onnx_unavailable_on_host" in msg or eff_eng in ("edge", "auto")
        ):
            err_code = "edge_onnx_unavailable_on_host"
        else:
            err_code = msg or "voice_emotion_inference_failed"
        return {
            "ok": False,
            "error": err_code,
            "detail": msg,
            "voice_emotion": self.get_voice_emotion_status(),
            "ui_state": self.ui_frame.to_dict(),
        }

    def run_voice_emotion_demo(
        self,
        sample: str = "angry_stress",
        engine: Optional[str] = None,
        speak: Optional[bool] = None,
    ) -> Dict[str, Any]:
        clean = Path(str(sample or "angry_stress").strip()).name
        if clean.endswith(".wav"):
            clean = clean[:-4]
        wav_path = self._voice_demo_dir / f"{clean}.wav"
        if not wav_path.exists():
            return {
                "ok": False,
                "error": f"demo_sample_not_found:{clean}",
                "voice_emotion": self.get_voice_emotion_status(),
                "ui_state": self.ui_frame.to_dict(),
            }
        if not self._voice_emotion_lock.acquire(blocking=False):
            return {
                "ok": False,
                "error": "voice_emotion_busy",
                "voice_emotion": self.get_voice_emotion_status(),
                "ui_state": self.ui_frame.to_dict(),
            }
        with self._lock:
            self._voice_emotion_busy = True
        try:
            raw_res = self.voice_emotion.predict_file(
                wav_path, engine=engine or self.voice_emotion_engine
            )
            raw_res["source"] = f"demo:{clean}"
            applied = self._apply_voice_emotion_result(raw_res, speak=speak)
            return {
                "ok": True,
                "result": applied,
                "voice_emotion": self.get_voice_emotion_status(),
                "ui_state": self.ui_frame.to_dict(),
            }
        except Exception as exc:
            logger.warning("声音情绪演示样本推理失败 (%s): %s", clean, exc)
            return self._format_voice_emotion_error(exc, engine)
        finally:
            with self._lock:
                self._voice_emotion_busy = False
            self._voice_emotion_lock.release()

    def run_voice_emotion_board_mic(
        self,
        duration_sec: float = 3.0,
        engine: Optional[str] = None,
        speak: Optional[bool] = None,
    ) -> Dict[str, Any]:
        dur = max(1.0, min(8.0, float(duration_sec)))
        if not self._voice_emotion_lock.acquire(blocking=False):
            return {
                "ok": False,
                "error": "voice_emotion_busy",
                "voice_emotion": self.get_voice_emotion_status(),
                "ui_state": self.ui_frame.to_dict(),
            }
        with self._lock:
            self._voice_emotion_busy = True
        self._trigger_wake_manual_action("pause_kws")
        try:
            # 等待 starcone_voice_manager 彻底停止 KWS 并释放 ALSA 录音句柄（最多 2.6 秒）
            deadline = time.monotonic() + 2.6
            while time.monotonic() < deadline:
                rt = (self.wake_words.get_state().get("runtime") or {})
                if rt.get("wake_status") == "mic_busy":
                    time.sleep(0.25)
                    break
                time.sleep(0.1)
            else:
                time.sleep(0.2)

            try:
                raw_res = self.voice_emotion.record_mic_and_predict(
                    duration_sec=dur,
                    engine=engine or self.voice_emotion_engine,
                )
            except Exception as first_exc:
                if "busy" in str(first_exc).lower():
                    time.sleep(0.6)
                    raw_res = self.voice_emotion.record_mic_and_predict(
                        duration_sec=dur,
                        engine=engine or self.voice_emotion_engine,
                    )
                else:
                    raise
            raw_res["source"] = "board_mic"
            applied = self._apply_voice_emotion_result(raw_res, speak=speak)
            return {
                "ok": True,
                "result": applied,
                "voice_emotion": self.get_voice_emotion_status(),
                "ui_state": self.ui_frame.to_dict(),
            }
        except Exception as exc:
            logger.warning("板端麦克风声音情绪检测失败: %s", exc)
            return self._format_voice_emotion_error(exc, engine)
        finally:
            self._trigger_wake_manual_action("resume_kws")
            with self._lock:
                self._voice_emotion_busy = False
            self._voice_emotion_lock.release()

    def analyze_voice_emotion_wav(
        self,
        wav_bytes: bytes,
        engine: Optional[str] = None,
        speak: Optional[bool] = None,
    ) -> Dict[str, Any]:
        if not wav_bytes:
            return {
                "ok": False,
                "error": "empty_wav_bytes",
                "voice_emotion": self.get_voice_emotion_status(),
                "ui_state": self.ui_frame.to_dict(),
            }
        if not self._voice_emotion_lock.acquire(blocking=False):
            return {
                "ok": False,
                "error": "voice_emotion_busy",
                "voice_emotion": self.get_voice_emotion_status(),
                "ui_state": self.ui_frame.to_dict(),
            }
        with self._lock:
            self._voice_emotion_busy = True
        try:
            raw_res = self.voice_emotion.predict_wav_bytes(
                wav_bytes, engine=engine or self.voice_emotion_engine
            )
            raw_res["source"] = "upload"
            applied = self._apply_voice_emotion_result(raw_res, speak=speak)
            return {
                "ok": True,
                "result": applied,
                "voice_emotion": self.get_voice_emotion_status(),
                "ui_state": self.ui_frame.to_dict(),
            }
        except Exception as exc:
            logger.warning("上传 WAV 声音情绪分析失败: %s", exc)
            return self._format_voice_emotion_error(exc, engine)
        finally:
            with self._lock:
                self._voice_emotion_busy = False
            self._voice_emotion_lock.release()

    # ===== 2. 燃油车熄火下车防遗忘自动播报 =====

    def handle_engine_off(
        self,
        trigger: str = "acc_power_drop",
        synthesize_audio: bool = True,
    ) -> Dict[str, Any]:
        """燃油车熄火/驻车触发：播报固定常带清单 + 对话临时物品 + 驻车待办 + Muse 订餐/外卖取餐码."""
        with self._lock:
            extra = list(self._muse_off_car_notes)
            self._muse_off_car_notes.clear()
        announcement = self.reminders.build_engine_off_announcement(
            extra_notes=extra, clear_temp_after=True
        )
        intent = LLMIntentOutput(
            reply=announcement["speech"],
            emotion=Emotion.HAPPY.value,
            actions=["nod", "look_left"],
            light={"mode": LightMode.BREATHE.value, "color": "#FFD000", "brightness": 82},
            expect_followup=False,
            source=f"parking:engine_off:{trigger}",
        )
        res = self._dispatch_intent(
            intent,
            user_text="[熄火停稳 · 下车防遗忘提醒]",
            synthesize_audio=synthesize_audio,
            journal_category="parking",
        )
        res["parking_reminder"] = announcement
        return res

    # ===== 3. 类 Muse 事务审批与取消 =====

    def approve_muse_task(
        self, method: str = "wave_gesture", synthesize_audio: bool = True
    ) -> Dict[str, Any]:
        exec_res = self.muse.approve_pending(method=method)
        if exec_res is None:
            return {"ok": False, "error": "no_pending_muse_task"}

        off_note = exec_res.get("off_car_note", "")
        if off_note:
            with self._lock:
                self._muse_off_car_notes.append(off_note)

        intent = LLMIntentOutput(
            reply=exec_res["speech"],
            emotion=Emotion.PROUD.value,
            actions=["nod", "happy_dance"],
            light={"mode": LightMode.SOLID.value, "color": "#00E676", "brightness": 80},
            expect_followup=False,
            source=f"muse:executed:{exec_res['task']['tool']}",
        )
        res = self._dispatch_intent(
            intent,
            user_text=f"[Muse 授权执行: {exec_res['task']['title']}]",
            synthesize_audio=synthesize_audio,
            journal_category="muse",
        )
        res["muse_task"] = exec_res["task"]
        return res

    def cancel_muse_task(self, synthesize_audio: bool = True) -> Dict[str, Any]:
        cancelled = self.muse.cancel_pending()
        if cancelled is None:
            return {"ok": False, "error": "no_pending_muse_task"}
        intent = LLMIntentOutput(
            reply=f"好嘞，已经取消“{cancelled['title']}”，专心看路哦！",
            emotion=Emotion.NEUTRAL.value,
            actions=["shake_head"],
            light={"mode": LightMode.BREATHE.value, "color": "#00B4FF", "brightness": 65},
            expect_followup=False,
            source="muse:cancelled",
        )
        return self._dispatch_intent(
            intent,
            user_text=f"[Muse 已取消: {cancelled['title']}]",
            synthesize_audio=synthesize_audio,
            journal_category="muse",
        )

    # ===== 3.5 四皮肤切换 / 电子木鱼解压 / 长途防困醒醒（对齐成员5 团子表情交付包） =====

    def set_skin(self, skin_id: str, synthesize_audio: bool = True, keep_moku: bool = False) -> Dict[str, Any]:
        skin = skin_id.strip().lower()
        if skin not in VALID_SKINS:
            return {"ok": False, "error": f"invalid_skin:{skin}", "valid_skins": list(VALID_SKINS)}
        with self._lock:
            self.active_skin = skin
            if not keep_moku:
                self.moku_mode_active = False
                self._moku_expire_at = 0.0
        skin_lines = {
            "tuanzi": ("已切换回原版团子皮肤，简简单单陪你安全驾驶！", "#00C8FF"),
            "thanos": ("紫金灭霸已降临中控台，六颗无限宝石就绪，前方堵车让我打个响指！", "#9B30FF"),
            "naiwa": ("哈哈哈哈抽象奶蛙已上线，堵车无聊可以让我拍肚皮解闷！", "#FFD400"),
            "taffy": ("永雏塔菲动态皮肤已上线喵，系好安全带一起出发吧喵！", "#FF77BB"),
        }
        reply, color = skin_lines[skin]
        intent = LLMIntentOutput(
            reply=reply,
            emotion=Emotion.MOKU.value if (keep_moku and self.moku_mode_active) else Emotion.HAPPY.value,
            actions=["happy_dance"],
            light={"mode": LightMode.BREATHE.value, "color": color, "brightness": 78},
            expect_followup=False,
            source=f"skin:{skin}",
        )
        return self._dispatch_intent(
            intent, user_text=f"[切换皮肤: {skin}]", synthesize_audio=synthesize_audio, journal_category="skin"
        )

    def trigger_moku(self, synthesize_audio: bool = True) -> Dict[str, Any]:
        with self._lock:
            self.moku_count += 1
            self.moku_mode_active = True
            self._moku_expire_at = time.monotonic() + 180.0
            cnt = self.moku_count
            skin = self.active_skin
        if skin == "thanos":
            reply = f"咚——消灭一半烦躁，功德加一！累计第 {cnt} 次。"
        elif skin == "naiwa":
            reply = f"啪啪拍肚皮，哈哈哈哈功德加一！累计第 {cnt} 次。"
        elif skin == "taffy":
            reply = f"咚——敲敲木鱼关注塔菲喵，功德加一！累计第 {cnt} 次。"
        else:
            reply = f"咚——功德加一，堵车不堵心！累计第 {cnt} 次。"
        intent = LLMIntentOutput(
            reply=reply,
            emotion=Emotion.MOKU.value,
            actions=["nod"],
            light={"mode": LightMode.BREATHE.value, "color": "#FFD166", "brightness": 72},
            expect_followup=False,
            source="fun:moku",
        )
        return self._dispatch_intent(
            intent, user_text=f"[敲木鱼 · 功德+{cnt}]", synthesize_audio=synthesize_audio, journal_category="fun"
        )

    def exit_moku(self, synthesize_audio: bool = True) -> Dict[str, Any]:
        with self._lock:
            self.moku_mode_active = False
            self._moku_expire_at = 0.0
            cnt = self.moku_count
        intent = LLMIntentOutput(
            reply=f"好嘞，已退出木鱼模式，今天已攒下 {cnt} 点功德，继续专心看路哦！",
            emotion=Emotion.HAPPY.value,
            actions=["nod"],
            light={"mode": LightMode.BREATHE.value, "color": "#00C8FF", "brightness": 70},
            expect_followup=False,
            source="fun:moku_exit",
        )
        return self._dispatch_intent(
            intent, user_text="[退出木鱼模式]", synthesize_audio=synthesize_audio, journal_category="fun"
        )

    def trigger_drowsy(self, synthesize_audio: bool = True) -> Dict[str, Any]:
        with self._lock:
            self.moku_mode_active = False
            self._moku_expire_at = 0.0
        intent = LLMIntentOutput(
            reply="别打瞌睡啦，醒醒！我已点亮冰蓝提神灯，前方服务区可以停下来洗把脸哦！",
            emotion=Emotion.DROWSY.value,
            actions=["shake_head"],
            light={"mode": LightMode.BLINK.value, "color": "#00E5FF", "brightness": 85, "period_ms": 300},
            expect_followup=True,
            source="safety:drowsy",
        )
        return self._dispatch_intent(
            intent, user_text="[长途防困醒醒提醒]", synthesize_audio=synthesize_audio, journal_category="safety"
        )

    def clear_hazard(self) -> Dict[str, Any]:
        with self._lock:
            self.active_hazard = None
            self._hazard_clear_at = 0.0
            self._patrol_clear_streak = 0
            self._last_hazard_alert_key = ""
            self._last_hazard_alert_mono = 0.0
            self._speaking_until = 0.0
        ui = self._emit_ui(
            state=RobotState.IDLE,
            emotion=Emotion.MOKU.value if self.moku_mode_active else Emotion.NEUTRAL.value,
            subtitle_ai="前方路障预警已解除，继续安全驾驶！",
            source_engine="hazard:manual_clear",
        )
        return {"ok": True, "ui_state": ui.to_dict()}

    # ===== 4. 唤醒、对话与多模态视觉主入口 =====

    def handle_wake(self, trigger: str = "voice", synthesize_audio: bool = True) -> Dict[str, Any]:
        with self._lock:
            self.muted = False
        intent = build_wake_greeting(self.robot_name)
        intent.source = f"wake:{trigger}"
        result = self._dispatch_intent(
            intent,
            user_text="[唤醒]",
            synthesize_audio=synthesize_audio,
            journal_category="wake",
        )
        with self._lock:
            self._listening_until = time.monotonic() + self.followup_window_sec + 2.0
        self._emit_ui(
            state=RobotState.LISTENING,
            emotion=Emotion.CURIOUS.value,
            subtitle_user="[正在倾听...]",
            subtitle_ai=intent.reply,
            source_engine=intent.source,
        )
        result["ui_state"] = self.ui_frame.to_dict()
        return result

    def handle_vision_query(
        self,
        prompt: str = "请帮我看看车头前方道路和画面里有什么，简短告诉我。",
        image_bytes: Optional[bytes] = None,
        save_snapshot: bool = True,
        synthesize_audio: bool = True,
    ) -> Dict[str, Any]:
        cleaned = prompt.strip() or "帮我看看车头前方是什么情况？"
        self._emit_ui(
            state=RobotState.THINKING,
            emotion=Emotion.CURIOUS.value,
            subtitle_user=cleaned,
            subtitle_ai="后置前视眼正在观察前方画面...",
            source_engine="vision:capturing",
        )
        jpeg = self._capture_camera_if_available(image_bytes)
        with self._lock:
            hist_copy = list(self.history)
            sensor_copy = SensorSnapshot(**self.sensor.__dict__)

        intent = self.llm_engine.generate(
            cleaned, history=hist_copy, sensor=sensor_copy, image_bytes=jpeg
        )
        intent.needs_vision = True
        if save_snapshot:
            intent.save_snapshot = True
        if "snap_focus" not in intent.actions:
            intent.actions = ["snap_focus", *intent.actions]

        with self._lock:
            self.history.append({"role": "user", "content": f"[前视画面]{cleaned}"})
            self.history.append({"role": "assistant", "content": intent.reply})
            if len(self.history) > 16:
                self.history = self.history[-16:]

        return self._dispatch_intent(
            intent,
            user_text=cleaned,
            synthesize_audio=synthesize_audio,
            snapshot_jpeg=jpeg,
            journal_category="vision",
        )

    def handle_user_text(
        self,
        text: str,
        synthesize_audio: bool = True,
        image_bytes: Optional[bytes] = None,
    ) -> Dict[str, Any]:
        cleaned = text.strip()
        if not cleaned:
            self._emit_ui(RobotState.IDLE, Emotion.NEUTRAL.value)
            return {"ok": False, "error": "empty_input", "ui_state": self.ui_frame.to_dict()}

        # 0. 若存在待确认的 Muse 事务，优先处理语音确认/取消（允许 18 字内自然口语，防中途被打断后漏识别）
        if self.muse.has_pending_approval() and len(cleaned) <= 18:
            if any(w in cleaned for w in _MUSE_APPROVE_WORDS):
                return self.approve_muse_task(method="voice", synthesize_audio=synthesize_audio)
            if any(w in cleaned for w in _MUSE_CANCEL_WORDS):
                return self.cancel_muse_task(synthesize_audio=synthesize_audio)

        # 0.5 语音快捷换皮肤（团子/灭霸/奶蛙/塔菲）与敲木鱼解压
        if any(w in cleaned for w in ("换灭霸", "灭霸皮肤", "切换灭霸", "变灭霸")):
            return self.set_skin("thanos", synthesize_audio=synthesize_audio)
        if any(w in cleaned for w in ("换奶蛙", "奶蛙皮肤", "切换奶蛙", "变奶蛙")):
            return self.set_skin("naiwa", synthesize_audio=synthesize_audio)
        if any(w in cleaned for w in ("换塔菲", "塔菲皮肤", "切换塔菲", "永雏塔菲")):
            return self.set_skin("taffy", synthesize_audio=synthesize_audio)
        if any(w in cleaned for w in ("换团子", "团子皮肤", "换回团子", "原版皮肤")):
            return self.set_skin("tuanzi", synthesize_audio=synthesize_audio)
        if any(w in cleaned for w in ("退出木鱼", "别敲了", "不敲了", "关闭木鱼", "恢复正常")) and len(cleaned) <= 14:
            return self.exit_moku(synthesize_audio=synthesize_audio)
        if any(w in cleaned for w in ("敲木鱼", "敲个木鱼", "功德加一", "拍肚皮", "打响指")) and len(cleaned) <= 14:
            return self.trigger_moku(synthesize_audio=synthesize_audio)

        # 1. 远距离突发路障专项扫描语音指令
        if any(k in cleaned for k in _HAZARD_VOICE_KEYWORDS):
            return self.scan_distant_hazard(image_bytes=image_bytes, synthesize_audio=synthesize_audio)

        # 1.5 后台到点定时提醒（如“20分钟后提醒我进服务区休息” / “10秒后提醒我测试”）
        tm_m = re.search(r"(\d+)\s*(秒|秒钟|分钟|分|小时)后(?:提醒我|叫我|通知我)?(.+)", cleaned)
        if tm_m:
            qty = int(tm_m.group(1))
            unit = tm_m.group(2)
            note = tm_m.group(3).strip("。！! ，,") or "该休息一下了"
            sec = qty * (3600 if unit == "小时" else (60 if unit in ("分钟", "分") else 1))
            t_obj = self.schedule_timer(delay_sec=sec, message=note)
            reply = f"好嘞！已设好 {qty}{unit}后的定时提醒：“{note}”，到点我会响铃播报并推到你手机！"
            intent = LLMIntentOutput(
                reply=reply,
                emotion=Emotion.HAPPY.value,
                actions=["nod"],
                light={"mode": LightMode.BREATHE.value, "color": "#FFD000", "brightness": 74},
                expect_followup=False,
                source="timer:scheduled",
            )
            res = self._dispatch_intent(
                intent, user_text=cleaned, synthesize_audio=synthesize_audio, journal_category="reminder"
            )
            res["timer"] = t_obj
            return res

        # 2. 语音模拟熄火/下车触发遗忘物品播报
        if any(k in cleaned for k in _ENGINE_OFF_VOICE_KEYWORDS) and len(cleaned) <= 12:
            return self.handle_engine_off(trigger="voice", synthesize_audio=synthesize_audio)

        # 3. 对话隐式/显式抽取下车防遗忘物品或待办事项
        extracted = self.reminders.extract_from_utterance(cleaned)
        if extracted is not None:
            if extracted["kind"] == "temp_item":
                name = extracted["entry"]["name"]
                reply = f"记牢啦！已把“{name}”加入本次下车防遗忘清单，待会儿熄火停稳我准时提醒你拿！"
            else:
                todo_txt = extracted["entry"]["text"]
                reply = f"好的，待办“{todo_txt}”已记进驻车提醒清单里啦！"
            intent = LLMIntentOutput(
                reply=reply,
                emotion=Emotion.HAPPY.value,
                actions=["nod"],
                light={"mode": LightMode.BREATHE.value, "color": "#FFD000", "brightness": 72},
                expect_followup=True,
                source=f"reminder:{extracted['kind']}",
            )
            res = self._dispatch_intent(
                intent, user_text=cleaned, synthesize_audio=synthesize_audio, journal_category="reminder"
            )
            res["extracted_reminder"] = extracted
            return res

        # 4. 类 Muse 个人事务代办（发消息 / 订餐厅 / 点外卖，受驾驶负荷门控保护！）
        muse_draft = self.muse.match_and_draft_task(cleaned)
        if muse_draft is not None:
            if muse_draft["status"] == "deferred_high_load":
                reply = (
                    f"收到“{muse_draft['title']}”，检测到当前{self.muse.driving_load_reason}，"
                    "为保安全暂缓打扰，等车平稳后我再请你挥手确认！"
                )
                emo = Emotion.ALERT.value
                light = {"mode": LightMode.SOLID.value, "color": "#FFA500", "brightness": 70}
            else:
                reply = muse_draft["confirm_speech"]
                emo = Emotion.CURIOUS.value
                light = {"mode": LightMode.BREATHE.value, "color": "#00E5FF", "brightness": 78}
            intent = LLMIntentOutput(
                reply=reply,
                emotion=emo,
                actions=["look_left", "nod"],
                light=light,
                expect_followup=True,
                source=f"muse:draft:{muse_draft['tool']}",
            )
            res = self._dispatch_intent(
                intent, user_text=cleaned, synthesize_audio=synthesize_audio, journal_category="muse"
            )
            res["muse_task"] = muse_draft
            return res

        # 5. 联网导航协作（路线规划 ETA / 沿途加油站与服务区）
        nav_hit = self.nav.match_nav_intent(cleaned)
        if nav_hit is not None:
            intent = LLMIntentOutput(
                reply=nav_hit["reply"],
                emotion=Emotion.HAPPY.value,
                actions=["look_left", "nod"],
                light={"mode": LightMode.SOLID.value, "color": "#00FFB2", "brightness": 75},
                expect_followup=True,
                source=f"nav:{nav_hit['kind']}",
            )
            res = self._dispatch_intent(
                intent, user_text=cleaned, synthesize_audio=synthesize_audio, journal_category="nav"
            )
            res["navigation"] = nav_hit
            return res

        # 5.5 实时联网天气与恶劣行车气象提醒（免 Key 直连实时气象）
        if any(w in cleaned for w in ("天气", "气温", "下不下雨", "下雨吗", "下雪吗", "多少度", "冷不冷")):
            fallback_city = (self.nav.active_trip or {}).get("destination") or self.nav.origin_city
            city = self.weather.extract_city_from_text(cleaned, fallback_city=fallback_city)
            return self.query_live_weather(city=city, synthesize_audio=synthesize_audio, user_text=cleaned)

        # 6. 后置固定摄像头看前路多模态问答
        if image_bytes is not None or is_vision_query(cleaned):
            return self.handle_vision_query(
                prompt=cleaned,
                image_bytes=image_bytes,
                save_snapshot=True,
                synthesize_audio=synthesize_audio,
            )

        self._emit_ui(
            state=RobotState.THINKING,
            emotion=Emotion.THINKING.value,
            subtitle_user=cleaned,
            subtitle_ai="思考中...",
            source_engine="thinking",
        )

        # 7. L0 极速本地规则 -> 8. 多模型商（松果内置优先）
        intent = self.fast_matcher.match(cleaned, current_brightness=self.current_brightness)
        if intent is None:
            with self._lock:
                hist_copy = list(self.history)
                sensor_copy = SensorSnapshot(**self.sensor.__dict__)
            intent = self.llm_engine.generate(cleaned, history=hist_copy, sensor=sensor_copy)

        with self._lock:
            self.history.append({"role": "user", "content": cleaned})
            self.history.append({"role": "assistant", "content": intent.reply})
            if len(self.history) > 16:
                self.history = self.history[-16:]

        return self._dispatch_intent(
            intent, user_text=cleaned, synthesize_audio=synthesize_audio, journal_category="chat"
        )

    def handle_voice_wav(
        self,
        wav_bytes: bytes,
        fallback_text: str = "",
        synthesize_audio: bool = True,
        image_bytes: Optional[bytes] = None,
    ) -> Dict[str, Any]:
        recognized = self.speech_engine.transcribe_wav(wav_bytes, fallback_text=fallback_text)
        if not recognized:
            self._emit_ui(
                state=RobotState.IDLE,
                emotion=Emotion.CURIOUS.value,
                subtitle_user="(车内噪音较大未听清)",
                subtitle_ai="咦，刚刚路噪有点大没听清，老司机可以再说一遍吗？",
                source_engine="asr_empty",
            )
            return {"ok": False, "error": "asr_empty", "ui_state": self.ui_frame.to_dict()}
        return self.handle_user_text(
            recognized, synthesize_audio=synthesize_audio, image_bytes=image_bytes
        )

    # ===== 5. ESP32-S3 车载传感器处理与物理重力眼睛 =====

    def _update_imu_eye_physics(self, roll_deg: float, accel_x_g: float, accel_y_g: float) -> None:
        self.imu_eye_x = max(-1.0, min(1.0, (roll_deg / 30.0) + accel_y_g * 0.9))
        self.imu_eye_y = max(-1.0, min(1.0, -accel_x_g * 0.85))
        self.imu_tilt_deg = max(-16.0, min(16.0, roll_deg * 0.45 + accel_y_g * 10.0))

    def handle_sensor_message(
        self,
        msg: Dict[str, Any],
        synthesize_audio: bool = True,
    ) -> Optional[Dict[str, Any]]:
        msg_type = msg.get("type")
        data = msg.get("data") or {}
        now = time.time()

        if msg_type == "telemetry":
            with self._lock:
                self.sensor.distance_mm = int(data.get("distance_mm", self.sensor.distance_mm))
                self.sensor.roll_deg = float(data.get("roll", self.sensor.roll_deg))
                self.sensor.pitch_deg = float(data.get("pitch", self.sensor.pitch_deg))
                self.sensor.accel_x_g = float(data.get("accel_x", self.sensor.accel_x_g))
                self.sensor.accel_y_g = float(data.get("accel_y", self.sensor.accel_y_g))
                self.sensor.accel_z_g = float(data.get("accel_z", self.sensor.accel_z_g))
                self.sensor.vbat = float(data.get("vbat", self.sensor.vbat))
                self.sensor.updated_at = now
                self._update_imu_eye_physics(
                    self.sensor.roll_deg, self.sensor.accel_x_g, self.sensor.accel_y_g
                )
                load_info = self.muse.update_driving_load(
                    roll_deg=self.sensor.roll_deg,
                    accel_x_g=self.sensor.accel_x_g,
                    accel_y_g=self.sensor.accel_y_g,
                    shake=False,
                    hazard_active=self.active_hazard is not None,
                )
                self.ui_frame.imu_eye_x = self.imu_eye_x
                self.ui_frame.imu_eye_y = self.imu_eye_y
                self.ui_frame.imu_tilt_deg = self.imu_tilt_deg
                self.ui_frame.driving_load = load_info["driving_load"]
                self.ui_frame.driving_load_reason = load_info["reason"]
                self.ui_frame.pending_muse = load_info["pending_task"]

            # 检测到点烟器断电信号（如电压骤降触发熄火）
            if data.get("acc_power") is False:
                return self.handle_engine_off(trigger="acc_drop", synthesize_audio=synthesize_audio)

            # 驾驶从高负荷恢复平稳 -> 自动播报刚才暂缓的 Muse 授权提示
            if load_info.get("became_safe_for_prompt") and load_info.get("pending_task"):
                pt = load_info["pending_task"]
                intent = LLMIntentOutput(
                    reply=f"车辆已恢复平稳。{pt['confirm_speech']}",
                    emotion=Emotion.CURIOUS.value,
                    actions=["look_left", "nod"],
                    light={"mode": LightMode.BREATHE.value, "color": "#00E5FF", "brightness": 78},
                    expect_followup=True,
                    source="muse:safe_resume",
                )
                return self._dispatch_intent(
                    intent,
                    user_text="[驾驶平稳 · 恢复 Muse 确认]",
                    synthesize_audio=synthesize_audio,
                    journal_category="muse",
                )

            if self.sensor.accel_x_g <= -self.imu_brake_g:
                return self._trigger_reflex("hard_brake", data, synthesize_audio=synthesize_audio)
            if self.sensor.accel_x_g >= self.imu_brake_g:
                return self._trigger_reflex("rapid_accel", data, synthesize_audio=synthesize_audio)
            if (
                abs(self.sensor.roll_deg) > self.imu_tilt_alert_deg
                or abs(self.sensor.pitch_deg) > self.imu_tilt_alert_deg
                or abs(self.sensor.accel_z_g - 1.0) >= self.imu_bump_g
            ):
                return self._trigger_reflex("rough_bump", data, synthesize_audio=synthesize_audio)
            return None

        if msg_type == "event":
            ev = str(msg.get("event", "")).strip().lower()
            if ev == "engine_off":
                reason = str(data.get("reason", "esp32_sensor"))
                return self.handle_engine_off(trigger=reason, synthesize_audio=synthesize_audio)
            if ev == "knock_clap":
                # KY-037 敲台面/拍手触发敲木鱼，但严守 OBSTACLE 最高优先级不得被覆盖
                if self.active_hazard is not None:
                    return None
                now_m = time.monotonic()
                if now_m - self._last_reflex_ts.get("knock_clap", 0.0) < self.cooldowns.get("knock_clap", 0.45):
                    return None
                self._last_reflex_ts["knock_clap"] = now_m
                return self.trigger_moku(synthesize_audio=synthesize_audio)
            if ev == "sound_impact":
                with self._lock:
                    self.moku_mode_active = False
                    self._moku_expire_at = 0.0
                    self.active_hazard = {
                        "hazard": "sound_impact",
                        "label_zh": "声振异常冲击",
                        "severity": "critical",
                    }
                    self._hazard_clear_at = time.monotonic() + 12.0
                    self.muse.update_driving_load(hazard_active=True, shake=True)
                self.dashcam.lock_current(reason="声振异常冲击")
                return self._trigger_reflex("sound_impact", data, synthesize_audio=synthesize_audio)
            with self._lock:
                if ev in ("proximity", "wave") and "distance_mm" in data:
                    self.sensor.distance_mm = int(data["distance_mm"])
                elif ev in ("hard_brake", "rapid_accel", "rough_bump", "imu_alert"):
                    self.sensor.shake = bool(data.get("shake", True))
                    self.sensor.roll_deg = float(data.get("roll", self.sensor.roll_deg))
                    self.sensor.accel_x_g = float(data.get("accel_x", self.sensor.accel_x_g))
                    self._update_imu_eye_physics(
                        self.sensor.roll_deg, self.sensor.accel_x_g, float(data.get("accel_y", 0.0))
                    )
                    self.muse.update_driving_load(
                        roll_deg=self.sensor.roll_deg,
                        accel_x_g=self.sensor.accel_x_g,
                        shake=True,
                    )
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
        now = time.monotonic()
        cd = self.cooldowns.get(event_name, 3.5)
        last_ts = self._last_reflex_ts.get(event_name, 0.0)
        if now - last_ts < cd:
            return None

        # 【核心专利 1】：存在待授权 Muse 事务时，VL53L0X 挥手或顶部轻拍直接免视物理授权执行！
        if event_name in ("wave", "touch") and self.muse.has_pending_approval():
            self._last_reflex_ts[event_name] = now
            method = "挥手盲操" if event_name == "wave" else "顶部轻拍"
            return self.approve_muse_task(method=method, synthesize_audio=synthesize_audio)

        # 成员5 状态表最高优先级守卫：障碍警告(OBSTACLE)期间，低优先级 touch/proximity 不得覆盖警报！
        if self.active_hazard is not None and event_name in ("touch", "proximity"):
            return None

        if event_name == "hard_brake":
            self.dashcam.lock_current(reason="急刹车G值触发")

        if event_name == "proximity":
            dist = int(data.get("distance_mm", 300))
            if dist > self.proximity_greet_mm or self.state not in (
                RobotState.IDLE,
                RobotState.SLEEP,
            ):
                return None

        if event_name == "wave" and self.state == RobotState.SPEAKING:
            self._last_reflex_ts[event_name] = now
            with self._lock:
                self.muted = True
                self._speaking_until = 0.0
            self._emit_ui(
                state=RobotState.IDLE,
                emotion=Emotion.SHY.value,
                subtitle_user="[挥手盲操: 一键静音]",
                subtitle_ai="嘘，已为你立刻静音，专心开车哦！",
                source_engine="reflex:wave_mute",
            )
            return {"ok": True, "muted": True, "ui_state": self.ui_frame.to_dict()}

        reflex_intent = build_sensor_reflex(event_name, data)
        if reflex_intent is None:
            return None

        self._last_reflex_ts[event_name] = now
        label_map = {
            "touch": "[摸头解压]",
            "proximity": f"[上车迎宾 {data.get('distance_mm', 280)}mm]",
            "wave": "[挥手盲操 · 前视旅拍]",
            "hard_brake": "[MPU6050 急刹感知]",
            "rapid_accel": "[MPU6050 急加速推背]",
            "rough_bump": "[MPU6050 路面颠簸]",
            "imu_alert": "[MPU6050 剧烈摇晃]",
            "sound_impact": "[MPU6500+KY037 声振双模冲击]",
        }
        return self._dispatch_intent(
            reflex_intent,
            user_text=label_map.get(event_name, f"[传感器: {event_name}]"),
            synthesize_audio=synthesize_audio,
            journal_category=event_name,
        )

    def trigger_demo_scene(self, scene_id: str, synthesize_audio: bool = True) -> Dict[str, Any]:
        if scene_id == "hazard_tree":
            return self.scan_distant_hazard(simulated_hazard="fallen_tree", synthesize_audio=synthesize_audio)
        if scene_id == "hazard_landslide":
            return self.scan_distant_hazard(simulated_hazard="landslide", synthesize_audio=synthesize_audio)
        if scene_id == "engine_off":
            return self.handle_engine_off(trigger="demo", synthesize_audio=synthesize_audio)
        if scene_id == "road_vision":
            return self.handle_vision_query(
                prompt="帮我看看车头前方道路和周围环境，并拍张照存入行车手账！",
                save_snapshot=True,
                synthesize_audio=synthesize_audio,
            )

        intent = DEMO_SCENES.get(scene_id)
        if intent is None:
            return {"ok": False, "error": f"unknown_scene:{scene_id}"}
        return self._dispatch_intent(
            intent,
            user_text=f"[演示剧本: {scene_id}]",
            synthesize_audio=synthesize_audio,
            journal_category="hard_brake" if scene_id == "brake_alert" else "demo",
        )

    # ===== 6. 账号、模型商、导航 Key 与 Muse Webhook 配置热切换 =====

    def get_settings_payload(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "account": dict(self.account),
                "active_provider": self.llm_engine.active_provider,
                "active_provider_label": self.llm_engine.get_active_label(),
                "providers": self.llm_engine.list_provider_summaries(),
                "navigation": {
                    "amap_key_configured": bool(self.nav.amap_key),
                    "origin_city": self.nav.origin_city,
                    "origin_coord": self.nav.origin_coord,
                    "active_trip": self.nav.active_trip,
                },
                "muse_agent": {
                    "webhook_url": self.muse.webhook_url,
                    "webhook_type": self.muse.webhook_type,
                    "webhook_configured": bool(self.muse.webhook_url),
                },
                "reminders": self.reminders.get_state(),
                "wake_words": self.wake_words.get_state(),
                "hazard_vision": self.hazard_detector.get_status(),
                "voice_emotion": self.get_voice_emotion_status(),
            }

    def update_settings(self, patch: Dict[str, Any], persist: bool = True) -> Dict[str, Any]:
        with self._lock:
            acc_patch = patch.get("account")
            if isinstance(acc_patch, dict):
                for k in ("logged_in", "username", "car_model"):
                    if k in acc_patch:
                        self.account[k] = acc_patch[k]

            new_active = patch.get("active_provider")
            providers_cfg = self.cfg.setdefault("ai_backends", {}).setdefault("providers", {})
            if isinstance(new_active, str) and (new_active in providers_cfg or new_active == "offline"):
                self.cfg["ai_backends"]["active_provider"] = new_active
                self.account["active_provider"] = new_active

            p_updates = patch.get("providers")
            if isinstance(p_updates, dict):
                for pid, pdata in p_updates.items():
                    if pid in providers_cfg and isinstance(pdata, dict):
                        for field_name in ("base_url", "model", "vision_model", "enabled", "supports_vision"):
                            if field_name in pdata and pdata[field_name] is not None:
                                providers_cfg[pid][field_name] = pdata[field_name]
                        if "api_key" in pdata and str(pdata["api_key"]).strip():
                            providers_cfg[pid]["api_key"] = str(pdata["api_key"]).strip()

            nav_patch = patch.get("navigation")
            if isinstance(nav_patch, dict):
                nav_cfg = self.cfg.setdefault("navigation", {})
                for k in ("origin_city", "origin_coord"):
                    if k in nav_patch and nav_patch[k] is not None:
                        nav_cfg[k] = str(nav_patch[k]).strip()
                if "amap_key" in nav_patch and str(nav_patch["amap_key"]).strip():
                    nav_cfg["amap_key"] = str(nav_patch["amap_key"]).strip()
                self.nav.reload(self.cfg)

            muse_patch = patch.get("muse_agent")
            if isinstance(muse_patch, dict):
                m_cfg = self.cfg.setdefault("muse_agent", {})
                if "webhook_url" in muse_patch:
                    m_cfg["webhook_url"] = str(muse_patch["webhook_url"]).strip()
                if "webhook_type" in muse_patch:
                    m_cfg["webhook_type"] = str(muse_patch["webhook_type"]).strip()
                self.muse.reload(self.cfg)

            hz_patch = patch.get("hazard_vision")
            if isinstance(hz_patch, dict):
                hz_cfg = self.cfg.setdefault("hazard_vision", {})
                if "engine_mode" in hz_patch and hz_patch["engine_mode"]:
                    mode = self.hazard_detector.set_engine_mode(str(hz_patch["engine_mode"]))
                    hz_cfg["engine_mode"] = mode

            ve_patch = patch.get("voice_emotion")
            if isinstance(ve_patch, dict):
                self._apply_voice_emotion_patch_locked(ve_patch)

            self.llm_engine.reload(self.cfg)
            self.ui_frame.active_provider = self.llm_engine.active_provider
            self.ui_frame.active_provider_label = self.llm_engine.get_active_label()

            if persist:
                self._persist_runtime_profile()

            return self.get_settings_payload()

    def test_provider(self, provider_id: str) -> Dict[str, Any]:
        return self.llm_engine.test_provider(provider_id)

    def summarize_journal(self) -> Dict[str, Any]:
        prompt_text = self.journal.build_summary_prompt_text()
        summary_res = self.llm_engine.summarize_trip_journal(prompt_text)
        with self._lock:
            self.journal.last_summary = summary_res
        return {"ok": True, **summary_res, "journal": self.journal.get_payload()}

    def query_live_weather(
        self,
        city: str = "",
        synthesize_audio: bool = False,
        user_text: str = "",
    ) -> Dict[str, Any]:
        """查询真实联网天气并给出驾驶安全建议与氛围灯联动."""
        fallback_city = (self.nav.active_trip or {}).get("destination") or self.nav.origin_city
        w = self.weather.query_weather(city or fallback_city)
        with self._lock:
            self.last_weather = w
        risk = str(w.get("driving_risk", "low"))
        light_color = "#FF9800" if risk == "high" else ("#38B6FF" if risk == "medium" else "#00FFB2")
        emo = Emotion.ALERT.value if risk == "high" else Emotion.HAPPY.value
        intent = LLMIntentOutput(
            reply=str(w.get("speech", "天气查询完成")),
            emotion=emo,
            actions=["nod"],
            light={"mode": LightMode.BREATHE.value, "color": light_color, "brightness": 74},
            expect_followup=False,
            source=str(w.get("source", "weather:live")),
        )
        res = self._dispatch_intent(
            intent,
            user_text=user_text or f"[实时天气: {w.get('city', city)}]",
            synthesize_audio=synthesize_audio,
            journal_category="chat",
        )
        res["weather"] = w
        return res

    def schedule_timer(self, delay_sec: float, message: str) -> Dict[str, Any]:
        sec = max(1.0, min(86400.0, float(delay_sec)))
        now_m = time.monotonic()
        now_t = time.time()
        entry = {
            "id": f"tm_{uuid.uuid4().hex[:6]}",
            "message": str(message or "定时提醒").strip(),
            "delay_sec": round(sec, 1),
            "fire_mono": now_m + sec,
            "fire_at": now_t + sec,
            "fire_time_str": time.strftime("%H:%M:%S", time.localtime(now_t + sec)),
        }
        with self._lock:
            self.active_timers.append(entry)
            self.active_timers = self.active_timers[-20:]
        return {k: v for k, v in entry.items() if k != "fire_mono"}

    def get_timers_state(self) -> Dict[str, Any]:
        now_m = time.monotonic()
        with self._lock:
            items = [
                {
                    "id": t["id"],
                    "message": t["message"],
                    "remaining_sec": max(0, int(round(t["fire_mono"] - now_m))),
                    "fire_time_str": t["fire_time_str"],
                }
                for t in self.active_timers
            ]
        return {"ok": True, "timers": items}

    def get_status_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "robot_name": self.robot_name,
                "product_mode": "gasoline_car_copilot",
                "has_gimbal": False,
                "account": dict(self.account),
                "ui_state": self.ui_frame.to_dict(),
                "sensor": self.sensor.__dict__,
                "muse": self.muse.get_state(),
                "mcp_hub": self.mcp_hub.get_state(),
                "reminders": self.reminders.get_state(),
                "wake_words": self.wake_words.get_state(),
                "navigation": self.nav.active_trip,
                "weather": self.last_weather,
                "timers": self.get_timers_state()["timers"],
                "active_hazard": self.active_hazard,
                "active_mode": self.active_mode,
                "patrol": self.get_hazard_patrol_state(),
                "dashcam": self.dashcam.get_state(),
                "voice_emotion": self.get_voice_emotion_status(),
                "camera_available": self.camera_capture_fn is not None,
                "last_esp32_frame": (
                    self.last_esp32_frame.to_dict() if self.last_esp32_frame else None
                ),
                "history_turns": len(self.history) // 2,
                "journal_stats": dict(self.journal.stats),
                "smoothness_score": self.journal.compute_smoothness_score(),
                "esp32_simulator": (
                    self.esp32_transport.get_simulator_state()
                    if hasattr(self.esp32_transport, "get_simulator_state")
                    else None
                ),
            }
