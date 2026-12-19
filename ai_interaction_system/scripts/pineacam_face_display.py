"""【松果 CAM 2.4 寸屏 (640x480) 原生 MaixPy 团子四皮肤实时渲染器】
配合 `./o5-harness-rs --headless --mode video` 与 `start_car_node.py --harness-companion` 运行：
  - 仅打开 display.Display(640, 480) + touchscreen.TouchScreen()，绝不碰 camera/audio，与无头 O5 Harness 零硬件冲突！
  - 将成员5（济宁下小雨）的四套 240x320 安全圆 PNG（团子/紫金灭霸/抽象奶蛙/永雏塔菲）裁取核心圆脸并等比放大至 440x440
    居中渲染在 640x480 纯黑画布上，叠加 MPU6050 重力惯性微偏移、Muse 挥手确认框与远距路障红黄爆闪框！
  - 支持触摸屏点按交互：待确认 Muse 时点屏授权；木鱼态点屏敲木鱼功德+1；常态点右侧快速轮换四套皮肤！
"""

from __future__ import annotations

import json
import signal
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
SKIN_ORDER = ("tuanzi", "thanos", "naiwa", "taffy")

_running = True


def _handle_stop(*_: object) -> None:
    global _running
    _running = False


def resolve_sprite_path(skin: str, tuanzi_state: str) -> Optional[Path]:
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


def _post_json(api_base: str, path: str, payload: dict) -> None:
    try:
        req = urllib.request.Request(
            f"{api_base}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urlopen_smart(req, timeout=1.0).read()
    except Exception:
        pass


def run_native_display(api_base: str = "http://127.0.0.1:8080") -> None:
    try:
        from maix import app, display, image, touchscreen  # type: ignore
    except ImportError:
        print("[ERROR] 当前非松果 CAM (MaixPy) 环境。电脑端请访问 http://192.168.43.23:8090/tuanzi")
        sys.exit(1)

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    W, H = 640, 480
    disp = display.Display(width=W, height=H)
    ts = touchscreen.TouchScreen()
    print(f"[OK] 松果 CAM 2.4寸原生四皮肤屏已点亮 ({W}x{H})，实时同步 {api_base}", flush=True)

    sprite_cache: Dict[str, object] = {}

    def get_cached_sprite(skin: str, state: str):
        p = resolve_sprite_path(skin, state)
        if p is None:
            return None
        key = str(p)
        if key not in sprite_cache:
            try:
                loaded = image.load(key)
                # 240x320 安全圆位于 (0,40)-(240,280)，裁成 240x240 后放大到 436x436 铺满 640x480 高度
                if loaded.width() == 240 and loaded.height() == 320:
                    loaded = loaded.crop(0, 40, 240, 240)
                target_size = min(W - 32, H - 36)  # 444px
                loaded = loaded.resize(target_size, target_size)
                sprite_cache[key] = loaded
            except Exception as exc:
                print(f"[WARN] 加载素材失败 {key}: {exc}", flush=True)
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

    try:
        while _running and not app.need_exit():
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

            tx, ty, pressed = ts.read()
            if pressed and (now - last_tap > 0.65):
                last_tap = now
                if ui_state.get("pending_muse"):
                    _post_json(api_base, "/api/v1/muse/approve", {"method": "screen_tap", "synthesize_audio": False})
                elif ui_state.get("tuanzi_state") == "moku":
                    _post_json(api_base, "/api/v1/moku", {"synthesize_audio": False})
                elif tx > int(W * 0.75):
                    # 轻点屏幕最右侧：快速轮换四套皮肤（团子 -> 灭霸 -> 奶蛙 -> 塔菲）
                    cur_s = str(ui_state.get("active_skin", "tuanzi"))
                    nxt_s = SKIN_ORDER[(SKIN_ORDER.index(cur_s) + 1) % len(SKIN_ORDER)] if cur_s in SKIN_ORDER else "tuanzi"
                    _post_json(api_base, "/api/v1/skin", {"skin": nxt_s, "synthesize_audio": False})
                else:
                    _post_json(api_base, "/api/v1/moku", {"synthesize_audio": False})

            canvas = image.Image(W, H, image.Format.FMT_RGB888)
            canvas.draw_rect(0, 0, W, H, color=image.Color.from_rgb(0, 0, 0), thickness=-1)

            skin = str(ui_state.get("active_skin", "tuanzi"))
            t_state = str(ui_state.get("tuanzi_state", "idle"))
            hazard = ui_state.get("active_hazard")
            pending = ui_state.get("pending_muse")
            imu = ui_state.get("imu_physics") or {}

            dx = int(max(-1.0, min(1.0, float(imu.get("eye_x", 0.0)))) * 22)
            dy = int(max(-1.0, min(1.0, float(imu.get("eye_y", 0.0)))) * 14)

            sprite = get_cached_sprite(skin, t_state)
            if sprite is not None:
                sx = (W - sprite.width()) // 2 + dx
                sy = (H - sprite.height()) // 2 + dy
                canvas.draw_image(sx, sy, sprite)

            if hazard:
                bcol = (
                    image.Color.from_rgb(255, 195, 0)
                    if int(now * 6) % 2 == 0
                    else image.Color.from_rgb(255, 28, 12)
                )
                canvas.draw_rect(6, 6, W - 12, H - 12, color=bcol, thickness=8)
                canvas.draw_string(20, 14, f"! HAZARD: {str(hazard.get('hazard', 'ALERT')).upper()} !", color=bcol, scale=2.0)
            elif pending:
                bcol = image.Color.from_rgb(0, 220, 255)
                canvas.draw_rect(6, 6, W - 12, H - 12, color=bcol, thickness=5)
                msg = "WAVE/TAP TO APPROVE" if pending.get("status") == "awaiting_approval" else "HIGH LOAD DEFERRED"
                canvas.draw_string(20, 14, msg, color=bcol, scale=1.6)
            else:
                canvas.draw_string(
                    16, 12, f"{skin.upper()} | {t_state.upper()}", color=image.Color.from_rgb(130, 190, 235), scale=1.4
                )
                canvas.draw_string(
                    W - 132, H - 28, "TAP R: SKIN", color=image.Color.from_rgb(95, 125, 155), scale=1.1
                )

            disp.show(canvas)
            time.sleep(0.06)
    finally:
        try:
            disp.close()
        except Exception:
            pass


if __name__ == "__main__":
    api = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
    run_native_display(api)
