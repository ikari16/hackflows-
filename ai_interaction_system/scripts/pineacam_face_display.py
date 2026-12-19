"""【松果 CAM 2.4 寸触摸屏原生 MaixPy 团子四皮肤实时渲染器】
配合 `./o5-harness-rs --headless` 与 `start_car_node.py --harness-companion` 运行：
  - 本脚本仅打开 maix.display + maix.touchscreen，绝不碰 camera/audio，与无头 O5 Harness 零硬件冲突！
  - 直接加载成员5（济宁下小雨）交付的四套 240×320 安全圆 PNG 素材（团子 / 紫金灭霸 / 抽象奶蛙 / 永雏塔菲），
    实时响应 O5 语音换皮肤、敲木鱼功德+1、防困醒醒、MPU6050 重力惯性位移、Muse 挥手确认与远距路障红黄爆闪框！
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path
from typing import Dict, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.net_utils import urlopen_smart

SKINS_DIR = ROOT_DIR / "assets" / "skins"


def resolve_sprite_path(skin: str, tuanzi_state: str) -> Optional[Path]:
    """按 皮肤/状态 -> 皮肤/idle -> tuanzi/状态 -> tuanzi/idle 逐级查找存在的 240x320 PNG 素材."""
    candidates = [
        SKINS_DIR / skin / f"{tuanzi_state}.png",
        SKINS_DIR / skin / "idle.png",
        SKINS_DIR / "tuanzi" / f"{tuanzi_state}.png",
        SKINS_DIR / "tuanzi" / "idle.png",
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


def run_native_display(api_base: str = "http://127.0.0.1:8080") -> None:
    try:
        from maix import app, display, image, touchscreen  # type: ignore
    except ImportError:
        print("[ERROR] 当前非松果 CAM (MaixPy) 环境。电脑端请直接访问 http://127.0.0.1:8090/tuanzi 体验四皮肤完整动态版！")
        sys.exit(1)

    disp = display.Display()
    ts = touchscreen.TouchScreen()
    w, h = disp.width(), disp.height()
    print(f"[OK] 松果 CAM 2.4寸原生团子四皮肤屏已就绪: {w}x{h}，连接 {api_base}")

    sprite_cache: Dict[str, object] = {}

    def get_cached_sprite(skin: str, state: str):
        p = resolve_sprite_path(skin, state)
        if p is None:
            return None
        key = str(p)
        if key not in sprite_cache:
            try:
                loaded = image.load(key)
                # 若松果屏为横屏（如 640x480 / 320x240），按高度等比居中贴在纯黑画布上绝不变形
                target_h = min(h - 16, int(loaded.height()))
                if target_h != loaded.height() and loaded.height() > 0:
                    target_w = max(1, int(loaded.width() * (target_h / float(loaded.height()))))
                    loaded = loaded.resize(target_w, target_h)
                sprite_cache[key] = loaded
            except Exception:
                return None
        return sprite_cache[key]

    ui_state: dict = {
        "state": "IDLE",
        "active_skin": "tuanzi",
        "tuanzi_state": "idle",
        "imu_physics": {"eye_x": 0.0, "eye_y": 0.0},
        "active_hazard": None,
        "pending_muse": None,
        "moku_count": 0,
    }
    last_poll = 0.0
    last_tap = 0.0

    while not app.need_exit():
        now = time.time()
        if now - last_poll >= 0.25:
            last_poll = now
            try:
                with urlopen_smart(f"{api_base}/api/v1/state", timeout=0.6) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    if isinstance(data.get("ui_state"), dict):
                        ui_state = data["ui_state"]
            except Exception:
                pass

        # 触摸屏交互：有待授权 Muse -> 轻触确认；木鱼态 -> 点击敲木鱼功德+1；其余 -> 物理唤醒
        tx, ty, pressed = ts.read()
        if pressed and (now - last_tap > 0.7):
            last_tap = now
            try:
                if ui_state.get("pending_muse"):
                    endpoint, payload = "/api/v1/muse/approve", {"method": "screen_tap", "synthesize_audio": False}
                elif ui_state.get("tuanzi_state") == "moku":
                    endpoint, payload = "/api/v1/moku", {"synthesize_audio": False}
                else:
                    endpoint, payload = "/api/v1/interact/wake", {"trigger": "screen_touch", "synthesize_audio": False}
                req = urllib.request.Request(
                    f"{api_base}{endpoint}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urlopen_smart(req, timeout=1.0).read()
            except Exception:
                pass

        canvas = image.Image(w, h, image.Format.FMT_RGB888)
        canvas.draw_rect(0, 0, w, h, color=image.Color.from_rgb(0, 0, 0), thickness=-1)

        skin = str(ui_state.get("active_skin", "tuanzi"))
        t_state = str(ui_state.get("tuanzi_state", "idle"))
        hazard = ui_state.get("active_hazard")
        pending = ui_state.get("pending_muse")
        imu = ui_state.get("imu_physics") or {}

        # MPU6050 重力惯性微偏移（让静态安全圆表情也能随急弯/颠簸晃动！）
        dx = int(max(-1.0, min(1.0, float(imu.get("eye_x", 0.0)))) * 14)
        dy = int(max(-1.0, min(1.0, float(imu.get("eye_y", 0.0)))) * 10)

        sprite = get_cached_sprite(skin, t_state)
        if sprite is not None:
            sx = (w - sprite.width()) // 2 + dx
            sy = (h - sprite.height()) // 2 + dy
            canvas.draw_image(sx, sy, sprite)

        # 远距路障红黄交替警示框 / Muse 挥手确认框
        if hazard:
            bcol = (
                image.Color.from_rgb(255, 190, 0)
                if int(now * 6) % 2 == 0
                else image.Color.from_rgb(255, 30, 15)
            )
            canvas.draw_rect(4, 4, w - 8, h - 8, color=bcol, thickness=5)
            canvas.draw_string(12, 10, f"! {str(hazard.get('hazard', 'HAZARD')).upper()} !", color=bcol, scale=1.4)
        elif pending:
            bcol = image.Color.from_rgb(0, 220, 255)
            canvas.draw_rect(4, 4, w - 8, h - 8, color=bcol, thickness=3)
            msg = "WAVE/TAP TO APPROVE" if pending.get("status") == "awaiting_approval" else "HIGH LOAD DEFERRED"
            canvas.draw_string(12, 10, msg, color=bcol, scale=1.2)
        else:
            canvas.draw_string(
                10, 8, f"{skin.upper()} | {t_state.upper()}", color=image.Color.from_rgb(130, 185, 225), scale=1.1
            )

        disp.show(canvas)
        time.sleep(0.05)


if __name__ == "__main__":
    api = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
    run_native_display(api)
