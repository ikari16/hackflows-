"""虚拟 ESP32-S3 车载硬件仿真器（无云台 V2 版：精确仿真 WS2812 灯光、MPU6050 驾驶 G 值、VL53L0X 与触摸）."""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable, Dict, List, Optional


class VirtualEsp32Device:
    """模拟成员3（北辰浅港）负责的 ESP32-S3 车载传感器与 WS2812 氛围灯下位机."""

    def __init__(self, on_upstream_msg: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self._lock = threading.RLock()
        self.state: str = "IDLE"
        self.emotion: str = "neutral"
        self.light_mode: str = "breathe"
        self.light_rgb: List[int] = [0, 180, 255]
        self.light_brightness: int = 70
        self.last_buzzer: Optional[str] = None
        self.distance_mm: int = 750
        self.roll_deg: float = 0.0
        self.pitch_deg: float = 0.0
        self.accel_x_g: float = 0.0
        self.vbat: float = 5.02
        self.received_lines: List[str] = []
        self._on_upstream_msg = on_upstream_msg

    def process_json_line(self, line: str) -> Dict[str, Any]:
        """解析来自 AI 模块的一行 JSON 指令并更新虚拟灯光与状态."""
        raw = line.strip()
        with self._lock:
            self.received_lines.append(raw)

        payload = json.loads(raw)
        seq = int(payload.get("seq", 0))
        msg_type = payload.get("type", "cmd")

        with self._lock:
            if msg_type == "stop":
                self.state = "IDLE"
                self.emotion = "neutral"
            elif msg_type == "cmd":
                if "state" in payload:
                    self.state = str(payload["state"])
                if "emotion" in payload:
                    self.emotion = str(payload["emotion"])
                self.last_buzzer = payload.get("buzzer")

                light = payload.get("light")
                if isinstance(light, dict):
                    self.light_mode = str(light.get("mode", self.light_mode))
                    self.light_rgb = list(light.get("rgb", self.light_rgb))
                    self.light_brightness = int(light.get("brightness", self.light_brightness))

        return {"v": 2, "ack": seq, "type": "ack", "ok": True}

    def simulate_sensor_event(self, event: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        msg = {
            "v": 2,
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
                "state": self.state,
                "emotion": self.emotion,
                "light_mode": self.light_mode,
                "light_rgb": list(self.light_rgb),
                "light_brightness": self.light_brightness,
                "last_buzzer": self.last_buzzer,
                "distance_mm": self.distance_mm,
                "roll_deg": self.roll_deg,
                "accel_x_g": self.accel_x_g,
                "vbat": self.vbat,
                "cmd_count": len(self.received_lines),
                "last_json_line": self.received_lines[-1] if self.received_lines else "",
            }
