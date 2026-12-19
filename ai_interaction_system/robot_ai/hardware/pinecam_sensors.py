"""松果 CAM 原生板载传感器与灯光驱动（彻底免 ESP32 外挂 · 单机一体方案）.

直接调用松果 CAM (MaixCAM2 / AX630C) 内置硬件：
  1. 板载 ST LSM6DSOW 六轴 IMU (maix.ext_dev.imu.IMU("default"))：
     - 20Hz 实时采样三轴加速度 + 陀螺仪，10Hz 上报标准 V2 telemetry 驱动重力眼神、驾驶负荷门控、急刹/颠簸检测与行车记录仪自动锁存；
     - 内置「发动机怠速微震动归零」算法 + 板载 cw2015 电源拔断检测，双重零破线识别燃油车熄火并触发下车清单播报。
  2. 板载 cw2015 电池计 (/sys/class/power_supply/cw2015-battery)：
     - 上报真实电池电压 vbat 与电量百分比。
  3. 板载补光/警示灯 (maix.light.Light)：
     - 收到 alert_hazard / alert_brake 高危指令时自动频闪警示，恢复常态自动熄灭。
"""

from __future__ import annotations

import logging
import math
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from robot_ai.protocol.schemas import Esp32CommandFrame

logger = logging.getLogger(__name__)

_G_MS2 = 9.80665
_BAT_DIR = Path("/sys/class/power_supply/cw2015-battery")


def _read_battery_info() -> Dict[str, Any]:
    """读取松果板载 cw2015 电池电压、电量与充放电状态."""
    vbat = 4.10
    cap = 100
    status = "Unknown"
    try:
        v_raw = (_BAT_DIR / "voltage_now").read_text(encoding="utf-8").strip()
        vbat = round(int(v_raw) / 1_000_000.0, 2)
    except Exception:
        pass
    try:
        cap = int((_BAT_DIR / "capacity").read_text(encoding="utf-8").strip())
    except Exception:
        pass
    try:
        status = (_BAT_DIR / "status").read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return {"vbat": vbat, "capacity": cap, "status": status}


class NativePinecamSensorDriver:
    """松果 CAM 板载 LSM6DSOW IMU + cw2015 电源 + Light 警示灯原生驱动."""

    def __init__(
        self,
        on_sensor_msg: Optional[Callable[[Dict[str, Any]], None]] = None,
        sample_hz: float = 20.0,
    ) -> None:
        from maix.ext_dev import imu as maix_imu  # type: ignore

        self._on_sensor_msg = on_sensor_msg
        self._interval = 1.0 / max(5.0, float(sample_hz))
        self._running = True
        self._lock = threading.Lock()

        # 初始化板载 ST LSM6DSOW 六轴 IMU
        self._imu = maix_imu.IMU("default")
        time.sleep(0.15)  # 等待 LSM6DSOW 首个有效采样就绪

        # 可选板载警示灯（静默降级，不阻塞启动）
        self._light: Any = None
        self._light_mode = "off"
        try:
            import maix.light as maix_light  # type: ignore

            self._light = maix_light.Light()
            self._light.off()
        except Exception as exc:
            logger.debug("板载 Light 不可用，忽略灯光输出: %s", exc)

        # 静止重力平滑基准（用于剥离缓慢倾斜与瞬态急刹/震动）
        self._ema_x = 0.0
        self._ema_y = 0.0
        self._ema_z = 1.0
        self._engine_running_seen = False
        self._engine_active_since = 0.0
        self._engine_quiet_since = 0.0
        self._last_bat_status = _read_battery_info().get("status", "Unknown")
        self._last_bat_read = 0.0
        self._bat_cache = _read_battery_info()

        # 启动前采集 5 帧基准，防止冷启动第一帧误报
        for _ in range(5):
            raw = self._read_mapped_g()
            if raw is not None:
                self._ema_x, self._ema_y, self._ema_z = raw[0], raw[1], raw[2]
            time.sleep(0.03)

        self._sensor_thread = threading.Thread(
            target=self._sensor_loop, name="PinecamNativeIMU", daemon=True
        )
        self._sensor_thread.start()

        self._light_thread = threading.Thread(
            target=self._light_loop, name="PinecamNativeLight", daemon=True
        )
        self._light_thread.start()
        logger.info(
            "已启用松果 CAM 原生板载传感器驱动 (LSM6DSOW 6轴 IMU + cw2015 电池 %.2fV/%d%%)",
            self._bat_cache["vbat"],
            self._bat_cache["capacity"],
        )

    def _read_mapped_g(self) -> Optional[tuple[float, float, float, float, float, float]]:
        """读取 LSM6DSOW 并映射到星果车载坐标系:
        松果竖立放置时: raw_y ≈ +9.8 m/s² (竖直重力), raw_x = 左右横向, raw_z = 前后纵向.
        映射后: car_x_g = 前后加减速, car_y_g = 左右侧倾, car_z_g = 竖直(静止≈1.0g).
        """
        try:
            d = self._imu.read()
            if not d or len(d) < 6:
                return None
            raw_x, raw_y, raw_z = float(d[0]), float(d[1]), float(d[2])
            if raw_x == 0.0 and raw_y == 0.0 and raw_z == 0.0:
                return None
            gx, gy, gz = float(d[3]), float(d[4]), float(d[5])
            car_x_g = raw_z / _G_MS2
            car_y_g = raw_x / _G_MS2
            car_z_g = raw_y / _G_MS2
            return (car_x_g, car_y_g, car_z_g, gx, gy, gz)
        except Exception:
            return None

    def _emit(self, msg: Dict[str, Any]) -> None:
        if self._on_sensor_msg is not None:
            try:
                self._on_sensor_msg(msg)
            except Exception as exc:
                logger.debug("原生传感器回调处理异常: %s", exc)

    def _sensor_loop(self) -> None:
        tick = 0
        while self._running:
            t0 = time.monotonic()
            sample = self._read_mapped_g()
            if sample is not None:
                cx, cy, cz, gx, gy, gz = sample

                # 计算车辆横滚/俯仰倾角（竖直静止约 0°）
                roll_deg = math.degrees(math.atan2(cy, cz))
                pitch_deg = math.degrees(math.atan2(cx, math.sqrt(cy * cy + cz * cz)))

                # 震动抖动量（高频微振 -> 发动机怠速熄火检测 & 冲击检测）
                jitter = abs(cx - self._ema_x) + abs(cy - self._ema_y) + abs(cz - self._ema_z)
                self._ema_x = self._ema_x * 0.85 + cx * 0.15
                self._ema_y = self._ema_y * 0.85 + cy * 0.15
                self._ema_z = self._ema_z * 0.85 + cz * 0.15

                # 1. 发动机怠速微震动归零识别熄火（持续震动 >3s 后完全静止 >5s）
                if jitter > 0.045:
                    self._engine_quiet_since = 0.0
                    if self._engine_active_since == 0.0:
                        self._engine_active_since = t0
                    elif t0 - self._engine_active_since > 3.0:
                        self._engine_running_seen = True
                elif self._engine_running_seen and jitter < 0.015:
                    if self._engine_quiet_since == 0.0:
                        self._engine_quiet_since = t0
                    elif t0 - self._engine_quiet_since > 5.0:
                        self._engine_running_seen = False
                        self._engine_active_since = 0.0
                        self._engine_quiet_since = 0.0
                        self._emit(
                            {
                                "v": 2,
                                "type": "event",
                                "event": "engine_off",
                                "data": {"reason": "pinecam_imu_vibration_stop"},
                            }
                        )

                # 2. 每 2 秒检查一次车载供电状态（Charging/Full -> Discharging 视为拔电/熄火）
                if t0 - self._last_bat_read >= 2.0:
                    self._last_bat_read = t0
                    self._bat_cache = _read_battery_info()
                    new_status = self._bat_cache.get("status", "Unknown")
                    if self._last_bat_status in ("Charging", "Full") and new_status == "Discharging":
                        self._emit(
                            {
                                "v": 2,
                                "type": "event",
                                "event": "engine_off",
                                "data": {"reason": "pinecam_power_unplugged"},
                            }
                        )
                    self._last_bat_status = new_status

                # 3. 10Hz 上报标准 telemetry 帧（每 2 帧上报一次）
                tick += 1
                if tick % 2 == 0:
                    self._emit(
                        {
                            "v": 2,
                            "type": "telemetry",
                            "data": {
                                "distance_mm": 800,
                                "roll": round(roll_deg, 1),
                                "pitch": round(pitch_deg, 1),
                                "accel_x": round(cx, 2),
                                "accel_y": round(cy, 2),
                                "accel_z": round(cz, 2),
                                "gyro_x": round(gx, 1),
                                "gyro_y": round(gy, 1),
                                "gyro_z": round(gz, 1),
                                "vbat": self._bat_cache["vbat"],
                                "battery_pct": self._bat_cache["capacity"],
                                "sensor_source": "pinecam_lsm6dsow",
                            },
                        }
                    )

            elapsed = time.monotonic() - t0
            if elapsed < self._interval:
                time.sleep(self._interval - elapsed)

    def _light_loop(self) -> None:
        phase = False
        while self._running:
            with self._lock:
                mode = self._light_mode
            if self._light is not None:
                try:
                    if mode in ("alert_hazard", "alert_brake"):
                        phase = not phase
                        if phase:
                            self._light.set_duty(60)
                        else:
                            self._light.off()
                        time.sleep(0.16)
                        continue
                    elif mode == "blink":
                        phase = not phase
                        if phase:
                            self._light.set_duty(35)
                        else:
                            self._light.off()
                        time.sleep(0.28)
                        continue
                    else:
                        if self._light.is_on():
                            self._light.off()
                except Exception:
                    pass
            time.sleep(0.25)

    def send_frame(self, frame: Esp32CommandFrame) -> Dict[str, Any]:
        with self._lock:
            if frame.type == "stop":
                self._light_mode = "off"
            elif frame.light is not None:
                self._light_mode = str(frame.light.mode or "off")
        return {"ok": True, "transport": "pinecam_native", "seq": frame.seq}

    def close(self) -> None:
        self._running = False
        if self._light is not None:
            try:
                self._light.off()
            except Exception:
                pass
