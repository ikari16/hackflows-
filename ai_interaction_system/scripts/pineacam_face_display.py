"""【松果 CAM 2.4 寸触摸屏原生 MaixPy 极氪 EVA 大眼睛渲染器】
配合 `./o5-harness-rs --headless` 与 `start_car_node.py --harness-companion` 运行：
  - 本脚本仅打开 maix.display + maix.touchscreen，绝不碰 camera/audio，与无头 O5 Harness 零硬件冲突！
  - 实时轮询 http://127.0.0.1:8080/api/v1/state，以流畅帧率绘制发光拟人双眼、眨眼、MPU6050 重力甩动、
    Muse 挥手授权提示与远距山体滑坡/倒树红色高危警报框！
"""

from __future__ import annotations

import json
import math
import sys
import time
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.net_utils import urlopen_smart


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    s = (hex_str or "#00C8FF").lstrip("#")
    if len(s) != 6:
        return (0, 200, 255)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (0, 200, 255)


def run_native_display(api_base: str = "http://127.0.0.1:8080") -> None:
    try:
        from maix import app, display, image, touchscreen  # type: ignore
    except ImportError:
        print("[ERROR] 当前非松果 CAM (MaixPy) 环境，无法打开 2.4 寸原生屏。电脑端请直接访问 http://127.0.0.1:8090/face")
        sys.exit(1)

    disp = display.Display()
    ts = touchscreen.TouchScreen()
    w, h = disp.width(), disp.height()
    print(f"[OK] 松果 CAM 2.4寸原生屏已就绪: {w}x{h}，正在连接 {api_base} ...")

    ui_state: dict = {
        "state": "IDLE",
        "emotion": "neutral",
        "light_hex": "#00C8FF",
        "face_motion": {"eye_x": 0.0, "eye_y": 0.0},
        "imu_physics": {"eye_x": 0.0, "eye_y": 0.0},
        "active_hazard": None,
        "pending_muse": None,
        "driving_load": "low",
    }
    last_poll = 0.0
    last_tap = 0.0

    while not app.need_exit():
        now = time.time()
        # 每 0.25s 拉取一次最新状态（低 CPU 占用）
        if now - last_poll >= 0.25:
            last_poll = now
            try:
                with urlopen_smart(f"{api_base}/api/v1/state", timeout=0.6) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    if isinstance(data.get("ui_state"), dict):
                        ui_state = data["ui_state"]
            except Exception:
                pass

        # 触摸屏轻触：若有待授权 Muse 则直接轻触授权，否则唤醒！
        tx, ty, pressed = ts.read()
        if pressed and (now - last_tap > 1.0):
            last_tap = now
            try:
                endpoint = (
                    "/api/v1/muse/approve"
                    if ui_state.get("pending_muse")
                    else "/api/v1/interact/wake"
                )
                payload = (
                    {"method": "screen_tap", "synthesize_audio": False}
                    if ui_state.get("pending_muse")
                    else {"trigger": "screen_touch", "synthesize_audio": False}
                )
                req = urllib.request.Request(
                    f"{api_base}{endpoint}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urlopen_smart(req, timeout=1.0).read()
            except Exception:
                pass

        img = image.Image(w, h, image.Format.FMT_RGB888)
        img.draw_rect(0, 0, w, h, color=image.Color.from_rgb(6, 10, 19), thickness=-1)

        emotion = str(ui_state.get("emotion", "neutral"))
        state = str(ui_state.get("state", "IDLE"))
        hazard = ui_state.get("active_hazard")
        pending = ui_state.get("pending_muse")

        r, g, b = hex_to_rgb(str(ui_state.get("light_hex", "#00C8FF")))
        if hazard or emotion == "alert":
            r, g, b = (255, 38, 20)
        elif emotion == "shy":
            r, g, b = (255, 110, 185)
        eye_col = image.Color.from_rgb(r, g, b)

        # 外边框氛围光（高危路障时高频红黄闪烁）
        border_col = eye_col
        if hazard and int(now * 6) % 2 == 0:
            border_col = image.Color.from_rgb(255, 190, 0)
        img.draw_rect(6, 6, w - 12, h - 12, color=border_col, thickness=4)

        # 计算双眼重心（叠加语义视线 + MPU6050 物理重力甩动）
        fm = ui_state.get("face_motion") or {}
        imu = ui_state.get("imu_physics") or {}
        ex = max(-1.0, min(1.0, float(fm.get("eye_x", 0.0)) + float(imu.get("eye_x", 0.0))))
        ey = max(-1.0, min(1.0, float(fm.get("eye_y", 0.0)) + float(imu.get("eye_y", 0.0))))
        dx = int(ex * (w * 0.09))
        dy = int(ey * (h * 0.08))

        # 自然眨眼动画
        blink_phase = now % 4.6
        eye_scale_y = 0.12 if (4.42 <= blink_phase <= 4.54 and emotion != "alert") else 1.0
        if emotion == "happy" or emotion == "shy":
            eye_scale_y = min(eye_scale_y, 0.52)
        elif emotion == "sleepy":
            eye_scale_y = 0.16
        elif emotion == "thinking":
            eye_scale_y = 0.38

        eye_w = int(w * 0.17)
        eye_h = max(8, int(h * 0.34 * eye_scale_y))
        gap = int(w * 0.24)
        cx, cy = w // 2 + dx, int(h * 0.46) + dy

        for side in (-1, 1):
            x0 = cx + side * gap - eye_w // 2
            y0 = cy - eye_h // 2
            img.draw_rect(x0, y0, eye_w, eye_h, color=eye_col, thickness=-1)
            if eye_h > 24:
                # 萌系高光点
                img.draw_circle(
                    x0 + int(eye_w * 0.72),
                    y0 + int(eye_h * 0.26),
                    max(3, eye_w // 8),
                    color=image.Color.from_rgb(245, 252, 255),
                    thickness=-1,
                )

        # 嘴巴动效（SPEAKING / ALERT 时随正弦开合）
        mouth_w = int(w * 0.14)
        mouth_y = int(h * 0.74) + dy // 2
        if state in ("SPEAKING", "ALERT"):
            mh = int(10 + 12 * abs(math.sin(now * 10.0)))
            img.draw_rect(w // 2 - mouth_w // 2, mouth_y - mh // 2, mouth_w, mh, color=eye_col, thickness=3)
        else:
            img.draw_line(w // 2 - mouth_w // 2, mouth_y, w // 2 + mouth_w // 2, mouth_y, color=eye_col, thickness=3)

        # 顶部极简状态提示（ASCII 保证无中文字库时绝不乱码）
        if hazard:
            tag = f"! HAZARD: {str(hazard.get('hazard', 'ALERT')).upper()} !"
            img.draw_string(16, 14, tag, color=image.Color.from_rgb(255, 230, 80), scale=1.5)
        elif pending:
            tag = "MUSE READY: WAVE OR TAP" if pending.get("status") == "awaiting_approval" else "HIGH LOAD: DEFERRED"
            img.draw_string(16, 14, tag, color=image.Color.from_rgb(120, 240, 255), scale=1.3)
        else:
            img.draw_string(16, 14, f"STARCONE | {state}", color=image.Color.from_rgb(140, 195, 235), scale=1.2)

        disp.show(img)
        time.sleep(0.05)


if __name__ == "__main__":
    api = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
    run_native_display(api)
