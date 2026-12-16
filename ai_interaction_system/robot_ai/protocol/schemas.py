"""标准协议定义：涵盖 LLM 结构化输出、ESP32-S3 控制/遥测帧以及屏幕表情 UI 状态帧."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class RobotState(str, Enum):
    """机器人全局交互状态机枚举（与成员5屏幕 UI 严格对齐）."""

    BOOTING = "BOOTING"
    IDLE = "IDLE"
    WAKE = "WAKE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    SLEEP = "SLEEP"
    ERROR = "ERROR"


class Emotion(str, Enum):
    """屏幕表情枚举（对接成员5：济宁下小雨）."""

    NEUTRAL = "neutral"
    HAPPY = "happy"
    CURIOUS = "curious"
    THINKING = "thinking"
    SHY = "shy"
    PROUD = "proud"
    DIZZY = "dizzy"
    SLEEPY = "sleepy"
    SURPRISED = "surprised"


class LightMode(str, Enum):
    """WS2812 灯光模式枚举（对接成员3：北辰浅港）."""

    OFF = "off"
    SOLID = "solid"
    BREATHE = "breathe"
    BLINK = "blink"
    RAINBOW = "rainbow"
    SPEAKING = "speaking"


@dataclass
class GimbalKeyframe:
    """单个云台动作关键帧."""

    yaw: int = 90
    pitch: int = 90
    speed: int = 100
    hold_ms: int = 0

    def to_dict(self) -> Dict[str, int]:
        return {
            "yaw": int(self.yaw),
            "pitch": int(self.pitch),
            "speed": int(self.speed),
            "hold_ms": int(self.hold_ms),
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
    """下发给 ESP32-S3 的标准 JSON Lines 控制帧."""

    seq: int
    type: str = "cmd"
    keyframes: Optional[List[GimbalKeyframe]] = None
    light: Optional[LightCommand] = None
    reset_gimbal: bool = False
    v: int = 1

    def to_dict(self) -> Dict[str, Any]:
        if self.type == "stop":
            return {
                "v": self.v,
                "seq": self.seq,
                "type": "stop",
                "reset_gimbal": self.reset_gimbal,
            }
        payload: Dict[str, Any] = {
            "v": self.v,
            "seq": self.seq,
            "type": self.type,
            "gimbal": (
                {"keyframes": [kf.to_dict() for kf in self.keyframes]}
                if self.keyframes
                else None
            ),
            "light": self.light.to_dict() if self.light else None,
        }
        return payload

    def to_json_line(self) -> str:
        """序列化为单行紧凑 JSON + 换行符，方便 ESP32 ArduinoJson 直接按行解析."""
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n"


@dataclass
class LLMIntentOutput:
    """大模型或 L0 快反规则引擎输出的高层语义意图结构."""

    reply: str
    emotion: str = Emotion.NEUTRAL.value
    actions: List[str] = field(default_factory=list)
    gimbal: Optional[Dict[str, Any]] = None
    light: Optional[Dict[str, Any]] = None
    expect_followup: bool = True
    source: str = "llm"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SensorSnapshot:
    """来自 ESP32-S3 的传感器实时状态快照（VL53L0X + MPU6050 + 触摸 + 电池）."""

    distance_mm: int = 800
    roll_deg: float = 0.0
    pitch_deg: float = 0.0
    shake: bool = False
    touch_pressed: bool = False
    yaw_servo: int = 90
    pitch_servo: int = 90
    vbat: float = 4.10
    updated_at: float = field(default_factory=time.time)

    def to_prompt_context(self) -> str:
        """转换为注入大模型的简短具身环境描述."""
        prox_desc = (
            f"有人距离很近({self.distance_mm}mm)"
            if self.distance_mm < 400
            else f"前方距离{self.distance_mm}mm"
        )
        posture_desc = (
            "机身正在被倾斜或摇晃"
            if (self.shake or abs(self.roll_deg) > 30 or abs(self.pitch_deg) > 30)
            else "机身平稳放置于桌面"
        )
        return (
            f"[当前传感器感知] {prox_desc}；{posture_desc}；"
            f"当前云台角度(Yaw={self.yaw_servo}°, Pitch={self.pitch_servo}°)；"
            f"电池电压={self.vbat:.2f}V。"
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
    gimbal_yaw: int = 90
    gimbal_pitch: int = 90
    source_engine: str = "init"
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
            "gimbal": {"yaw": self.gimbal_yaw, "pitch": self.gimbal_pitch},
            "source_engine": self.source_engine,
            "timestamp": self.timestamp,
        }
