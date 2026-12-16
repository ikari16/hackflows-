"""AI 指令 -> 标准 ESP32-S3 硬件动作编译器（含语义动作宏展开与 MG90S 舵机防堵转安全限幅）."""

from __future__ import annotations

import itertools
import re
from typing import Any, Dict, List, Optional, Tuple

from robot_ai.protocol.schemas import (
    Esp32CommandFrame,
    GimbalKeyframe,
    LLMIntentOutput,
    LightCommand,
    LightMode,
)

# 常用中英文颜色名 -> RGB 映射词典
COLOR_MAP: Dict[str, Tuple[int, int, int]] = {
    "红": (255, 40, 40),
    "红色": (255, 40, 40),
    "red": (255, 40, 40),
    "绿": (30, 230, 90),
    "绿色": (30, 230, 90),
    "薄荷绿": (60, 255, 170),
    "green": (30, 230, 90),
    "蓝": (0, 140, 255),
    "蓝色": (0, 140, 255),
    "天蓝": (0, 200, 255),
    "冰蓝": (80, 220, 255),
    "blue": (0, 140, 255),
    "青": (0, 235, 220),
    "青色": (0, 235, 220),
    "cyan": (0, 235, 220),
    "黄": (255, 210, 0),
    "黄色": (255, 210, 0),
    "yellow": (255, 210, 0),
    "橙": (255, 130, 0),
    "橙色": (255, 130, 0),
    "暖橙": (255, 120, 20),
    "落日橙": (255, 105, 25),
    "暖色": (255, 145, 45),
    "暖黄": (255, 175, 65),
    "orange": (255, 130, 0),
    "紫": (175, 50, 255),
    "紫色": (175, 50, 255),
    "赛博紫": (190, 0, 255),
    "purple": (175, 50, 255),
    "粉": (255, 95, 175),
    "粉色": (255, 95, 175),
    "粉红": (255, 95, 175),
    "pink": (255, 95, 175),
    "白": (255, 250, 240),
    "白色": (255, 250, 240),
    "暖白": (255, 225, 180),
    "冷白": (230, 245, 255),
    "white": (255, 250, 240),
    "金": (255, 195, 20),
    "金色": (255, 195, 20),
}

# 标准语义动作宏定义表: (yaw, pitch, speed_deg_s, hold_ms)
ACTION_MACROS: Dict[str, List[Tuple[int, int, int, int]]] = {
    "reset": [(90, 90, 95, 0)],
    "nod": [
        (90, 108, 140, 170),
        (90, 74, 150, 190),
        (90, 104, 140, 150),
        (90, 92, 120, 0),
    ],
    "shake_head": [
        (114, 90, 150, 170),
        (66, 90, 150, 170),
        (108, 90, 140, 150),
        (90, 90, 120, 0),
    ],
    "look_left": [(135, 95, 100, 0)],
    "look_right": [(45, 95, 100, 0)],
    "look_up": [(90, 120, 95, 0)],
    "look_down": [(90, 62, 85, 0)],
    "curious_tilt": [
        (106, 110, 105, 320),
        (96, 104, 85, 0),
    ],
    "happy_dance": [
        (120, 110, 155, 210),
        (60, 110, 155, 210),
        (115, 96, 145, 190),
        (65, 96, 145, 190),
        (90, 96, 120, 0),
    ],
    "affection_rub": [
        (105, 106, 95, 240),
        (75, 106, 95, 240),
        (90, 100, 85, 0),
    ],
    "scan_around": [
        (140, 98, 90, 450),
        (40, 98, 90, 450),
        (90, 112, 95, 300),
        (90, 92, 90, 0),
    ],
    "sleep_bow": [(90, 55, 55, 0)],
}

VALID_LIGHT_MODES = {m.value for m in LightMode}


def parse_color_to_rgb(color_val: Any) -> Tuple[int, int, int]:
    """将 '#RRGGBB'、RGB 列表或中英文颜色名称归一化为 (R, G, B) 整型元组."""
    if isinstance(color_val, (list, tuple)) and len(color_val) >= 3:
        return (
            max(0, min(255, int(color_val[0]))),
            max(0, min(255, int(color_val[1]))),
            max(0, min(255, int(color_val[2]))),
        )

    if isinstance(color_val, str):
        text = color_val.strip().lower()
        hex_match = re.match(r"^#?([0-9a-f]{6})$", text)
        if hex_match:
            h = hex_match.group(1)
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

        if text in COLOR_MAP:
            return COLOR_MAP[text]
        for key, rgb in COLOR_MAP.items():
            if key in text:
                return rgb

    return (0, 180, 255)


class ActionCompiler:
    """将大模型或快反规则的高层意图安全编译为 ESP32-S3 标准 JSON Lines 控制帧."""

    def __init__(self, hardware_cfg: Dict[str, Any]) -> None:
        self._seq_counter = itertools.count(1)
        g = hardware_cfg.get("gimbal_limits", {})
        self.yaw_min: int = int(g.get("yaw_min", 20))
        self.yaw_max: int = int(g.get("yaw_max", 160))
        self.yaw_center: int = int(g.get("yaw_center", 90))
        self.pitch_min: int = int(g.get("pitch_min", 50))
        self.pitch_max: int = int(g.get("pitch_max", 130))
        self.pitch_center: int = int(g.get("pitch_center", 90))
        self.speed_min: int = int(g.get("speed_min", 30))
        self.speed_max: int = int(g.get("speed_max", 180))
        self.speed_default: int = int(g.get("speed_default", 100))
        self.invert_yaw: bool = bool(g.get("invert_yaw", False))
        self.invert_pitch: bool = bool(g.get("invert_pitch", False))

        l = hardware_cfg.get("light_limits", {})
        self.max_brightness: int = int(l.get("max_brightness", 85))
        self.default_brightness: int = int(l.get("default_brightness", 70))

    def clamp_yaw(self, yaw: float | int) -> int:
        val = int(round(float(yaw)))
        if self.invert_yaw:
            val = 2 * self.yaw_center - val
        return max(self.yaw_min, min(self.yaw_max, val))

    def clamp_pitch(self, pitch: float | int) -> int:
        val = int(round(float(pitch)))
        if self.invert_pitch:
            val = 2 * self.pitch_center - val
        return max(self.pitch_min, min(self.pitch_max, val))

    def clamp_speed(self, speed: float | int) -> int:
        val = int(round(float(speed)))
        return max(self.speed_min, min(self.speed_max, val))

    def clamp_brightness(self, brightness: float | int) -> int:
        val = int(round(float(brightness)))
        return max(0, min(self.max_brightness, val))

    def compile(
        self,
        intent: LLMIntentOutput,
        current_yaw: int = 90,
        current_pitch: int = 90,
    ) -> Esp32CommandFrame:
        """将高层语义意图编译为经过限幅校验的 ESP32CommandFrame."""
        seq = next(self._seq_counter)
        keyframes: List[GimbalKeyframe] = []

        # 1. 优先处理显式角度或相对偏移指令
        if isinstance(intent.gimbal, dict) and intent.gimbal:
            g = intent.gimbal
            if "delta_yaw" in g or "delta_pitch" in g:
                raw_yaw = current_yaw + int(g.get("delta_yaw", 0))
                raw_pitch = current_pitch + int(g.get("delta_pitch", 0))
            else:
                raw_yaw = g.get("yaw", current_yaw)
                raw_pitch = g.get("pitch", current_pitch)
            raw_speed = g.get("speed", self.speed_default)
            hold_ms = max(0, min(5000, int(g.get("hold_ms", 0))))
            keyframes.append(
                GimbalKeyframe(
                    yaw=self.clamp_yaw(raw_yaw),
                    pitch=self.clamp_pitch(raw_pitch),
                    speed=self.clamp_speed(raw_speed),
                    hold_ms=hold_ms,
                )
            )

        # 2. 展开语义动作宏序列（最多允许单次串联 3 个宏防止动作过长）
        for action_name in (intent.actions or [])[:3]:
            macro = ACTION_MACROS.get(str(action_name).strip().lower())
            if not macro:
                continue
            for yaw, pitch, speed, hold_ms in macro:
                keyframes.append(
                    GimbalKeyframe(
                        yaw=self.clamp_yaw(yaw),
                        pitch=self.clamp_pitch(pitch),
                        speed=self.clamp_speed(speed),
                        hold_ms=max(0, int(hold_ms)),
                    )
                )

        # 3. 编译并归一化 WS2812 灯光指令
        light_cmd: Optional[LightCommand] = None
        if isinstance(intent.light, dict) and intent.light:
            raw_mode = str(intent.light.get("mode", LightMode.SOLID.value)).strip().lower()
            if raw_mode not in VALID_LIGHT_MODES:
                raw_mode = LightMode.SOLID.value

            if raw_mode == LightMode.OFF.value:
                light_cmd = LightCommand(
                    mode=LightMode.OFF.value,
                    rgb=[0, 0, 0],
                    brightness=0,
                    period_ms=1000,
                )
            else:
                color_input = intent.light.get("rgb") or intent.light.get("color", "#00B4FF")
                r, g, b = parse_color_to_rgb(color_input)
                raw_brightness = intent.light.get("brightness", self.default_brightness)
                period_ms = max(200, min(6000, int(intent.light.get("period_ms", 1800))))
                light_cmd = LightCommand(
                    mode=raw_mode,
                    rgb=[r, g, b],
                    brightness=self.clamp_brightness(raw_brightness),
                    period_ms=period_ms,
                )

        return Esp32CommandFrame(
            seq=seq,
            type="cmd",
            keyframes=keyframes if keyframes else None,
            light=light_cmd,
        )

    def build_emergency_stop(self, reset_gimbal: bool = True) -> Esp32CommandFrame:
        """构建急停与安全归中帧."""
        return Esp32CommandFrame(
            seq=next(self._seq_counter),
            type="stop",
            reset_gimbal=reset_gimbal,
        )
