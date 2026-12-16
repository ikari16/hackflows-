"""虚拟 ESP32-S3 硬件仿真器：用于无实物连接时精确验证 MG90S 双轴舵机关键帧、WS2812 灯光及传感器上报逻辑."""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable, Dict, List, Optional


class VirtualEsp32Device:
    """模拟成员3（北辰浅港）负责的 ESP32-S3 下位机行为."""

    def __init__(self, on_upstream_msg: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self._lock = threading.RLock()
        self.yaw_servo: int = 90
        self.pitch_servo: int = 90
        self.light_mode: str = "breathe"
        self.light_rgb: List[int] = [0, 180, 255]
        self.light_brightness: int = 70
        self.distance_mm: int = 750
        self.roll_deg: float = 0.0
        self.pitch_deg: float = 0.0
        self.vbat: float = 4.12
        self.received_lines: List[str] = []
        self.executed_keyframes: List[Dict[str, int]] = []
        self._on_upstream_msg = on_upstream_msg

    def process_json_line(self, line: str) -> Dict[str, Any]:
        """解析来自 AI 模块的一行 JSON 指令并更新虚拟舵机与灯光状态."""
        raw = line.strip()
        with self._lock:
            self.received_lines.append(raw)

        payload = json.loads(raw)
        seq = int(payload.get("seq", 0))
        msg_type = payload.get("type", "cmd")

        with self._lock:
            if msg_type == "stop":
                if payload.get("reset_gimbal", True):
                    self.yaw_servo = 90
                    self.pitch_servo = 90
            elif msg_type == "cmd":
                gimbal = payload.get("gimbal")
                if isinstance(gimbal, dict) and gimbal.get("keyframes"):
                    for kf in gimbal["keyframes"]:
                        self.yaw_servo = int(kf["yaw"])
                        self.pitch_servo = int(kf["pitch"])
                        self.executed_keyframes.append(dict(kf))
                    if len(self.executed_keyframes) > 50:
                        self.executed_keyframes = self.executed_keyframes[-50:]

                light = payload.get("light")
                if isinstance(light, dict):
                    self.light_mode = str(light.get("mode", self.light_mode))
                    self.light_rgb = list(light.get("rgb", self.light_rgb))
                    self.light_brightness = int(light.get("brightness", self.light_brightness))

        ack = {"v": 1, "ack": seq, "type": "ack", "ok": True}
        return ack

    def simulate_sensor_event(self, event: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """手动触发一次虚拟传感器上报（如 touch / proximity / imu_alert）."""
        msg = {
            "v": 1,
            "type": "event",
            "event": event,
            "data": data or {},
            "ts": time.time(),
        }
        if self._on_upstream_msg:
            self._on_upstream_msg(msg)
        return msg

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "yaw_servo": self.yaw_servo,
                "pitch_servo": self.pitch_servo,
                "light_mode": self.light_mode,
                "light_rgb": list(self.light_rgb),
                "light_brightness": self.light_brightness,
                "distance_mm": self.distance_mm,
                "roll_deg": self.roll_deg,
                "pitch_deg": self.pitch_deg,
                "vbat": self.vbat,
                "cmd_count": len(self.received_lines),
                "last_json_line": self.received_lines[-1] if self.received_lines else "",
            }
