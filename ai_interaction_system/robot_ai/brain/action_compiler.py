"""AI 意图 -> 屏幕拟人动效（FaceMotion）+ ESP32-S3 氛围灯光/状态标准帧编译器（无云台精简版）."""

from __future__ import annotations

import itertools
import re
from typing import Any, Dict, Optional, Tuple

from robot_ai.protocol.schemas import (
    Esp32CommandFrame,
    FaceMotion,
    LLMIntentOutput,
    LightCommand,
    LightMode,
    RobotState,
    resolve_tuanzi_and_esp_face,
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

# 无云台方案：语义动作宏 -> 屏幕大眼睛瞳孔视线与 Q 弹表情动效
FACE_MOTION_MACROS: Dict[str, FaceMotion] = {
    "idle": FaceMotion(motion="idle", eye_x=0.0, eye_y=0.0, tilt_deg=0.0, duration_ms=600),
    "reset": FaceMotion(motion="idle", eye_x=0.0, eye_y=0.0, tilt_deg=0.0, duration_ms=600),
    "nod": FaceMotion(motion="nod", eye_x=0.0, eye_y=0.25, tilt_deg=0.0, duration_ms=950),
    "shake_head": FaceMotion(motion="shake_head", eye_x=0.0, eye_y=0.0, tilt_deg=4.0, duration_ms=950),
    "look_left": FaceMotion(motion="look_left", eye_x=-0.75, eye_y=-0.05, tilt_deg=-4.0, duration_ms=1400),
    "look_right": FaceMotion(motion="look_right", eye_x=0.75, eye_y=-0.05, tilt_deg=4.0, duration_ms=1400),
    "look_up": FaceMotion(motion="look_up", eye_x=0.0, eye_y=-0.7, tilt_deg=0.0, duration_ms=1200),
    "look_down": FaceMotion(motion="look_down", eye_x=0.0, eye_y=0.7, tilt_deg=0.0, duration_ms=1200),
    "curious_tilt": FaceMotion(motion="curious_tilt", eye_x=-0.25, eye_y=-0.15, tilt_deg=-8.0, duration_ms=1300),
    "happy_dance": FaceMotion(motion="happy_dance", eye_x=0.0, eye_y=-0.1, tilt_deg=6.0, duration_ms=1800),
    "affection_rub": FaceMotion(motion="affection_rub", eye_x=-0.15, eye_y=0.1, tilt_deg=-6.0, duration_ms=1500),
    "snap_focus": FaceMotion(motion="snap_focus", eye_x=0.0, eye_y=-0.2, tilt_deg=0.0, duration_ms=900),
    "brake_brace": FaceMotion(motion="brake_brace", eye_x=0.0, eye_y=0.35, tilt_deg=0.0, duration_ms=1400),
    "dizzy_spin": FaceMotion(motion="dizzy_spin", eye_x=0.0, eye_y=0.0, tilt_deg=12.0, duration_ms=1500),
    "sleep_bow": FaceMotion(motion="sleep_bow", eye_x=0.0, eye_y=0.5, tilt_deg=0.0, duration_ms=1200),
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
    """将大模型/快反意图编译为 (FaceMotion 屏幕动效, Esp32CommandFrame 灯光与状态同步帧)."""

    def __init__(self, hardware_cfg: Dict[str, Any]) -> None:
        self._seq_counter = itertools.count(1)
        l_cfg = hardware_cfg.get("light_limits", {})
        self.max_brightness: int = int(l_cfg.get("max_brightness", 85))
        self.default_brightness: int = int(l_cfg.get("default_brightness", 70))

    def clamp_brightness(self, brightness: float | int) -> int:
        val = int(round(float(brightness)))
        return max(0, min(self.max_brightness, val))

    def compile(
        self,
        intent: LLMIntentOutput,
        target_state: str = RobotState.SPEAKING.value,
        active_skin: str = "tuanzi",
    ) -> Tuple[FaceMotion, Esp32CommandFrame]:
        """返回 (屏幕瞳孔/表情动效, ESP32-S3 标准 JSON Lines 控制帧)."""
        seq = next(self._seq_counter)

        # 1. 编译屏幕虚拟动效（取首个识别到的动作宏，否则默认为轻点头）
        face_motion = FACE_MOTION_MACROS["nod"]
        for action_name in intent.actions or []:
            key = str(action_name).strip().lower()
            if key in FACE_MOTION_MACROS:
                face_motion = FACE_MOTION_MACROS[key]
                break

        # 2. 编译 WS2812 车内氛围灯与警示灯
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

        # 3. 提示蜂鸣器类型（可选外设）
        buzzer: Optional[str] = None
        if intent.source.startswith("hazard:") and intent.source != "hazard:clear":
            buzzer = "hazard"
        elif intent.source.startswith("reflex:hard_brake") or intent.source == "demo:brake_alert":
            buzzer = "alert"
        elif intent.source.startswith("parking:"):
            buzzer = "remind"
        elif intent.emotion == "moku":
            buzzer = "moku"
        elif intent.save_snapshot:
            buzzer = "snap"
        elif intent.source.startswith("wake:"):
            buzzer = "wake"

        _, esp_face_cmd = resolve_tuanzi_and_esp_face(target_state, intent.emotion)
        esp_frame = Esp32CommandFrame(
            seq=seq,
            type="cmd",
            light=light_cmd,
            state=target_state,
            emotion=intent.emotion,
            face_cmd=esp_face_cmd,
            skin=active_skin,
            buzzer=buzzer,
        )
        return face_motion, esp_frame

    def build_emergency_stop(self) -> Esp32CommandFrame:
        return Esp32CommandFrame(seq=next(self._seq_counter), type="stop")
