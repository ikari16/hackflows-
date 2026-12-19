"""标准协议定义：面向无云台燃油车 AI 副驾（松果 CAM 正面交互 + 后置前视眼 + ESP32-S3 灯光/行车传感）."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class RobotState(str, Enum):
    """机器人全局交互状态机枚举（与成员5屏幕 UI & ESP32 严格对齐）."""

    BOOTING = "BOOTING"
    IDLE = "IDLE"
    WAKE = "WAKE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    SLEEP = "SLEEP"
    ALERT = "ALERT"
    ERROR = "ERROR"


class Emotion(str, Enum):
    """屏幕表情枚举（对接成员5：济宁下小雨，适配无智驾燃油车车载副驾场景）."""

    NEUTRAL = "neutral"
    HAPPY = "happy"
    CURIOUS = "curious"
    THINKING = "thinking"
    SHY = "shy"
    PROUD = "proud"
    DIZZY = "dizzy"
    SLEEPY = "sleepy"
    SURPRISED = "surprised"
    ALERT = "alert"
    OBSTACLE = "obstacle"
    DROWSY = "drowsy"
    MOKU = "moku"
    SAD = "sad"
    LOVE = "love"
    CONFUSED = "confused"


VALID_SKINS = ("tuanzi", "thanos", "naiwa", "taffy")


def resolve_tuanzi_and_esp_face(state: str, emotion: str) -> tuple[str, str]:
    """将后端状态与情绪精确映射为成员5的 17 态 ID (tuanzi_state) 及 7 态 ESP32 指令 (esp_face_cmd)."""
    emo = (emotion or "neutral").strip().lower()
    st = (state or "IDLE").strip().upper()

    if emo in ("obstacle", "alert") or st == "ALERT":
        return "obstacle", "OBSTACLE"
    if emo == "drowsy":
        return "drowsy", "DROWSY"
    if emo == "moku":
        return "moku", "MOKU"
    if emo == "shy":
        return "shy", "TOUCHED"
    if emo in ("happy", "proud", "love"):
        return ("love" if emo == "love" else "happy"), "HAPPY"
    if emo in ("thinking", "curious", "confused") or st == "THINKING":
        return ("confused" if emo == "confused" else "thinking"), "THINK"
    if emo == "sleepy" or st == "SLEEP":
        return "sleeping", "IDLE"
    if emo == "dizzy" or st == "ERROR":
        return "error", "OBSTACLE"
    if emo == "surprised":
        return "surprised", "HAPPY"
    if emo == "sad":
        return "sad", "IDLE"
    if st == "LISTENING":
        return "listening", "IDLE"
    if st == "SPEAKING":
        return "speaking", "HAPPY"
    if st == "BOOTING":
        return "boot", "IDLE"
    return "idle", "IDLE"


class LightMode(str, Enum):
    """WS2812 车内氛围与警示灯光模式枚举（对接成员3：北辰浅港）."""

    OFF = "off"
    SOLID = "solid"
    BREATHE = "breathe"
    BLINK = "blink"
    RAINBOW = "rainbow"
    SPEAKING = "speaking"
    ALERT_BRAKE = "alert_brake"
    ALERT_HAZARD = "alert_hazard"


@dataclass
class FaceMotion:
    """无云台方案下的屏幕拟人动效：通过瞳孔视线偏移与 Q 弹表情动画替代物理转头."""

    motion: str = "idle"
    eye_x: float = 0.0  # [-1.0 左瞟, +1.0 右瞟]
    eye_y: float = 0.0  # [-1.0 抬头看, +1.0 低头看]
    tilt_deg: float = 0.0  # 屏幕眼神随动作或 MPU6050 离心力轻微歪斜角度
    duration_ms: int = 900

    def to_dict(self) -> Dict[str, Any]:
        return {
            "motion": self.motion,
            "eye_x": round(float(self.eye_x), 3),
            "eye_y": round(float(self.eye_y), 3),
            "tilt_deg": round(float(self.tilt_deg), 2),
            "duration_ms": int(self.duration_ms),
        }


@dataclass
class LightCommand:
    """标准 WS2812 灯光控制结构."""

    mode: str = LightMode.BREATHE.value
    rgb: List[int] = field(default_factory=lambda: [0, 180, 255])
    brightness: int = 70
    period_ms: int = 1800

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "rgb": [int(c) for c in self.rgb[:3]],
            "brightness": int(self.brightness),
            "period_ms": int(self.period_ms),
        }

    @property
    def hex_color(self) -> str:
        if self.mode == LightMode.OFF.value:
            return "#18202C"
        r, g, b = (int(c) for c in self.rgb[:3])
        return f"#{r:02X}{g:02X}{b:02X}"


@dataclass
class Esp32CommandFrame:
    """下发给 ESP32-S3 的标准 JSON Lines 控制帧（无云台精简版：灯光 + 表情状态同步 + 提示音）."""

    seq: int
    type: str = "cmd"
    light: Optional[LightCommand] = None
    state: str = RobotState.IDLE.value
    emotion: str = Emotion.NEUTRAL.value
    face_cmd: str = "IDLE"  # 对齐成员5 7态表: IDLE/THINK/HAPPY/TOUCHED/MOKU/OBSTACLE/DROWSY
    skin: str = "tuanzi"
    buzzer: Optional[str] = None  # "wake" | "alert" | "hazard" | "snap" | "remind" | "moku" | None
    v: int = 2

    def to_dict(self) -> Dict[str, Any]:
        if self.type == "stop":
            return {
                "v": self.v,
                "seq": self.seq,
                "type": "stop",
                "state": RobotState.IDLE.value,
                "emotion": Emotion.NEUTRAL.value,
                "face_cmd": "IDLE",
            }
        return {
            "v": self.v,
            "seq": self.seq,
            "type": self.type,
            "state": self.state,
            "emotion": self.emotion,
            "face_cmd": self.face_cmd,
            "skin": self.skin,
            "light": self.light.to_dict() if self.light else None,
            "buzzer": self.buzzer,
        }

    def to_json_line(self) -> str:
        """序列化为单行紧凑 JSON + 换行符，方便 ESP32 ArduinoJson 直接按行解析."""
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n"


@dataclass
class LLMIntentOutput:
    """大模型或 L0 快反规则引擎输出的高层语义意图结构."""

    reply: str
    emotion: str = Emotion.NEUTRAL.value
    actions: List[str] = field(default_factory=list)
    light: Optional[Dict[str, Any]] = None
    expect_followup: bool = True
    needs_vision: bool = False
    save_snapshot: bool = False
    source: str = "llm"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SensorSnapshot:
    """来自 ESP32-S3 的车载传感器实时状态快照（VL53L0X + MPU6050 + 触摸 + 电源）."""

    distance_mm: int = 800
    roll_deg: float = 0.0
    pitch_deg: float = 0.0
    accel_x_g: float = 0.0  # 纵向加减速 G 值（负值=急刹车，正值=急加速）
    accel_y_g: float = 0.0  # 横向过弯离心 G 值
    accel_z_g: float = 1.0  # 垂向颠簸 G 值
    shake: bool = False
    touch_pressed: bool = False
    vbat: float = 5.0
    updated_at: float = field(default_factory=time.time)

    def to_prompt_context(self) -> str:
        """转换为注入大模型的简短车载具身感知描述."""
        prox_desc = (
            f"车内人员靠得很近({self.distance_mm}mm)"
            if self.distance_mm < 400
            else f"前方测距{self.distance_mm}mm"
        )
        if abs(self.accel_x_g) >= 0.55:
            drive_desc = "车辆刚刚发生明显急刹或急加速"
        elif self.shake or abs(self.roll_deg) > 28 or abs(self.pitch_deg) > 28:
            drive_desc = "路面颠簸或机身大幅倾斜"
        else:
            drive_desc = "车辆行驶/停放平稳"
        return (
            f"[车载传感器实时感知] {prox_desc}；{drive_desc}；"
            f"横向倾角={self.roll_deg:.1f}°、纵向G值={self.accel_x_g:.2f}G；供电={self.vbat:.2f}V。"
        )


@dataclass
class UIStateFrame:
    """推送给松果 CAM 屏幕表情 UI 的实时交互状态帧（对接成员5）."""

    state: str = RobotState.IDLE.value
    emotion: str = Emotion.NEUTRAL.value
    subtitle_user: str = ""
    subtitle_ai: str = ""
    light_hex: str = "#00B4FF"
    light_mode: str = LightMode.BREATHE.value
    face_motion: Dict[str, Any] = field(default_factory=lambda: FaceMotion().to_dict())
    imu_eye_x: float = 0.0  # MPU6050 实时重力/惯性驱动的眼球额外偏移
    imu_eye_y: float = 0.0
    imu_tilt_deg: float = 0.0
    active_provider: str = "pinecone_builtin"
    active_provider_label: str = "松果内置模型"
    source_engine: str = "init"
    audio_event_id: int = 0
    last_snapshot_url: str = ""
    muted: bool = False
    driving_load: str = "low"
    driving_load_reason: str = "行驶平稳/驻车安全"
    pending_muse: Optional[Dict[str, Any]] = None
    active_hazard: Optional[Dict[str, Any]] = None
    active_nav: Optional[Dict[str, Any]] = None
    active_skin: str = "tuanzi"
    tuanzi_state: str = "idle"
    esp_face_cmd: str = "IDLE"
    moku_count: int = 0
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "ui_state",
            "state": self.state,
            "emotion": self.emotion,
            "subtitle_user": self.subtitle_user,
            "subtitle_ai": self.subtitle_ai,
            "light_hex": self.light_hex,
            "light_mode": self.light_mode,
            "face_motion": self.face_motion,
            "imu_physics": {
                "eye_x": round(self.imu_eye_x, 3),
                "eye_y": round(self.imu_eye_y, 3),
                "tilt_deg": round(self.imu_tilt_deg, 2),
            },
            "active_provider": self.active_provider,
            "active_provider_label": self.active_provider_label,
            "source_engine": self.source_engine,
            "audio_event_id": self.audio_event_id,
            "last_snapshot_url": self.last_snapshot_url,
            "muted": self.muted,
            "driving_load": self.driving_load,
            "driving_load_reason": self.driving_load_reason,
            "pending_muse": self.pending_muse,
            "active_hazard": self.active_hazard,
            "active_nav": self.active_nav,
            "active_skin": self.active_skin,
            "tuanzi_state": self.tuanzi_state,
            "esp_face_cmd": self.esp_face_cmd,
            "moku_count": self.moku_count,
            "timestamp": self.timestamp,
        }
