"""【松果 CAM 2.4 寸屏 (640x480) 原生 MaixPy 团子四皮肤实时触摸交互渲染器】
配合 `systemctl stop launcher.service` + `./o5-harness-rs --headless --mode video` + `start_car_node.py --harness-companion` 运行：
  - 仅独占 display.Display(640, 480) + touchscreen.TouchScreen()，绝不碰 camera/audio，与无头 O5 Harness 零外设冲突！
  - 中央 440x440 渲染成员5（济宁下小雨）的四套安全圆表情（团子 / 紫金灭霸 / 抽象奶蛙 / 永雏塔菲），叠加 MPU6050 惯性微偏移与敲木鱼弹跳动效！
  - 左右两侧黑边提供 4 个不遮挡表情的清晰触控热区 + 中央摸头/敲木鱼/Muse 确认触控：
      • 点中央表情：待确认 Muse 时一键批准；木鱼态敲木鱼功德 +1（金色弹跳 +1）；常态摸头杀（害羞表情）
      • 左上 [MOKU] ：一键进入 / 退出敲木鱼解压模式
      • 左下 [ALERT]：一键演示远距路障红黄爆闪预警 / 解除警报
      • 右上 [SKIN] ：一键轮换四套皮肤（团子 -> 灭霸 -> 奶蛙 -> 塔菲）
      • 右下 [HOME] ：连点两下安全退出并恢复松果原厂桌面（防误触）
"""

from __future__ import annotations

import json
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Dict, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.net_utils import urlopen_smart

SKINS_DIR = ROOT_DIR / "assets" / "skins"
SKIN_ORDER = ("tuanzi", "thanos", "naiwa", "taffy")
SKIN_ACCENTS: Dict[str, Tuple[int, int, int]] = {
    "tuanzi": (0, 210, 255),
    "thanos": (185, 95, 255),
    "naiwa": (255, 212, 0),
    "taffy": (255, 118, 188),
}

_running = True
_exit_to_launcher = False


def _handle_stop(*_: object) -> None:
    global _running
    _running = False


def resolve_sprite_path(skin: str, tuanzi_state: str) -> Optional[Path]:
    for p in (
        SKINS_DIR / skin / f"{tuanzi_state}.png",
        SKINS_DIR / skin / "idle.png",
        SKINS_DIR / "tuanzi" / f"{tuanzi_state}.png",
        SKINS_DIR / "tuanzi" / "idle.png",
    ):
        if p.exists():
            return p
    return None


def _post_json_async(api_base: str, path: str, payload: dict) -> None:
    def _worker() -> None:
        try:
            req = urllib.request.Request(
                f"{api_base}{path}",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urlopen_smart(req, timeout=1.2).read()
        except Exception as exc:
            print(f"[face_display] POST {path} failed: {exc}", flush=True)

    threading.Thread(target=_worker, daemon=True).start()


class _StatePoller:
    """后台 5Hz 拉取 StarCone 状态，绝不阻塞 20fps 渲染与触摸循环."""

    def __init__(self, api_base: str) -> None:
        self.api_base = api_base
        self._lock = threading.Lock()
        self.ui_state: dict = {
            "state": "IDLE",
            "active_skin": "tuanzi",
            "tuanzi_state": "idle",
            "imu_physics": {"eye_x": 0.0, "eye_y": 0.0},
            "active_hazard": None,
            "pending_muse": None,
            "moku_count": 0,
        }
        self._optimistic_until: float = 0.0
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while _running:
            try:
                with urlopen_smart(f"{self.api_base}/api/v1/state", timeout=0.6) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    ui = data.get("ui_state")
                    if isinstance(ui, dict):
                        now = time.monotonic()
                        with self._lock:
                            if now >= self._optimistic_until:
                                self.ui_state = ui
                            else:
                                # 乐观更新窗口内仅保留后端递增的 moku_count 与高危路障
                                if ui.get("active_hazard"):
                                    self.ui_state["active_hazard"] = ui["active_hazard"]
                                    self.ui_state["tuanzi_state"] = ui.get("tuanzi_state", "obstacle")
                                if int(ui.get("moku_count", 0)) > int(self.ui_state.get("moku_count", 0)):
                                    self.ui_state["moku_count"] = int(ui["moku_count"])
            except Exception:
                pass
            time.sleep(0.2)

    def patch_optimistic(self, hold_sec: float = 0.55, **updates: object) -> None:
        with self._lock:
            self.ui_state.update(updates)
            self._optimistic_until = time.monotonic() + hold_sec

    def get(self) -> dict:
        with self._lock:
            return dict(self.ui_state)


def _in_rect(x: int, y: int, rect: Tuple[int, int, int, int]) -> bool:
    rx, ry, rw, rh = rect
    return rx <= x <= (rx + rw) and ry <= y <= (ry + rh)


def _draw_btn(
    canvas,
    image_mod,
    rect: Tuple[int, int, int, int],
    line1: str,
    line2: str,
    border_rgb: Tuple[int, int, int],
    fill_rgb: Tuple[int, int, int],
    text_rgb: Tuple[int, int, int] = (235, 246, 255),
) -> None:
    rx, ry, rw, rh = rect
    canvas.draw_rect(rx, ry, rw, rh, color=image_mod.Color.from_rgb(*fill_rgb), thickness=-1)
    canvas.draw_rect(rx, ry, rw, rh, color=image_mod.Color.from_rgb(*border_rgb), thickness=2)
    tc = image_mod.Color.from_rgb(*text_rgb)
    canvas.draw_string(rx + 10, ry + 16, line1, color=tc, scale=1.35)
    if line2:
        canvas.draw_string(rx + 10, ry + 46, line2, color=image_mod.Color.from_rgb(*border_rgb), scale=1.15)


def run_native_display(api_base: str = "http://127.0.0.1:8080") -> None:
    global _running, _exit_to_launcher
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
    poller = _StatePoller(api_base)
    print(f"[OK] 松果 CAM 2.4寸原生四皮肤触摸屏已点亮 ({W}x{H})，实时同步 {api_base}", flush=True)

    # 左右边距触控按钮定义 (x, y, w, h) —— 绝不遮挡中央 440x440 圆形表情
    BTN_MOKU = (6, 14, 88, 80)
    BTN_ALERT = (6, 386, 88, 80)
    BTN_SKIN = (W - 94, 14, 88, 80)
    BTN_HOME = (W - 94, 386, 88, 80)

    sprite_cache: Dict[str, object] = {}

    def get_cached_sprite(skin: str, state: str):
        p = resolve_sprite_path(skin, state)
        if p is None:
            return None
        key = str(p)
        if key not in sprite_cache:
            try:
                loaded = image.load(key)
                if loaded.width() == 240 and loaded.height() == 320:
                    loaded = loaded.crop(0, 40, 240, 240)
                target_size = min(W - 200, H - 36)  # 440x440，两侧各留 100px 触控区
                loaded = loaded.resize(target_size, target_size)
                sprite_cache[key] = loaded
            except Exception as exc:
                print(f"[WARN] 加载素材失败 {key}: {exc}", flush=True)
                return None
        return sprite_cache[key]

    was_pressed = False
    last_tap_mono = 0.0
    last_seen_moku = 0
    knock_anim_until = 0.0
    pat_anim_until = 0.0
    ripple_pos: Optional[Tuple[int, int]] = None
    ripple_until = 0.0
    home_arm_until = 0.0
    toast_text = ""
    toast_color = (120, 220, 255)
    toast_until = 0.0

    def show_toast(msg: str, rgb: Tuple[int, int, int] = (120, 220, 255), dur: float = 1.4) -> None:
        nonlocal toast_text, toast_color, toast_until
        toast_text = msg
        toast_color = rgb
        toast_until = time.monotonic() + dur

    try:
        while _running and not app.need_exit():
            now = time.monotonic()
            ui = poller.get()
            skin = str(ui.get("active_skin", "tuanzi"))
            t_state = str(ui.get("tuanzi_state", "idle"))
            hazard = ui.get("active_hazard")
            pending = ui.get("pending_muse")
            imu = ui.get("imu_physics") or {}
            moku_count = int(ui.get("moku_count", 0))

            # 语音或网页触发敲木鱼时同样自动播放弹跳 +1 动效！
            if moku_count > last_seen_moku:
                last_seen_moku = moku_count
                knock_anim_until = now + 0.34
                show_toast(f"MERIT +1 (TOTAL {moku_count})", (255, 215, 70), 1.5)

            # 读取触摸屏（上升沿触发 + 0.16s 防抖，支持连点敲木鱼！）
            tx, ty, pressed = ts.read()
            is_new_tap = bool(pressed) and (not was_pressed) and ((now - last_tap_mono) >= 0.16)
            was_pressed = bool(pressed)

            if is_new_tap:
                last_tap_mono = now
                ripple_pos = (int(tx), int(ty))
                ripple_until = now + 0.28
                print(f"[touch] tap ({tx}, {ty}) skin={skin} state={t_state}", flush=True)

                if _in_rect(tx, ty, BTN_HOME):
                    if now < home_arm_until:
                        print("[touch] HOME double-tap confirmed -> exiting to launcher", flush=True)
                        _exit_to_launcher = True
                        _running = False
                        break
                    else:
                        home_arm_until = now + 2.2
                        show_toast("TAP HOME AGAIN TO EXIT", (255, 165, 50), 2.2)

                elif _in_rect(tx, ty, BTN_SKIN):
                    nxt_s = SKIN_ORDER[(SKIN_ORDER.index(skin) + 1) % len(SKIN_ORDER)] if skin in SKIN_ORDER else "tuanzi"
                    poller.patch_optimistic(active_skin=nxt_s, tuanzi_state="happy")
                    _post_json_async(api_base, "/api/v1/skin", {"skin": nxt_s, "synthesize_audio": False})
                    show_toast(f"SKIN -> {nxt_s.upper()}", SKIN_ACCENTS.get(nxt_s, (0, 210, 255)), 1.4)

                elif _in_rect(tx, ty, BTN_MOKU):
                    if t_state == "moku":
                        poller.patch_optimistic(tuanzi_state="happy")
                        _post_json_async(api_base, "/api/v1/moku/exit", {"synthesize_audio": False})
                        show_toast("EXIT MOKU MODE", (130, 210, 255), 1.3)
                    else:
                        nxt_cnt = moku_count + 1
                        last_seen_moku = nxt_cnt
                        knock_anim_until = now + 0.34
                        poller.patch_optimistic(tuanzi_state="moku", moku_count=nxt_cnt)
                        _post_json_async(api_base, "/api/v1/moku", {"synthesize_audio": False})
                        show_toast(f"MOKU ON! MERIT +{nxt_cnt}", (255, 215, 70), 1.5)

                elif _in_rect(tx, ty, BTN_ALERT):
                    if hazard:
                        poller.patch_optimistic(active_hazard=None, tuanzi_state="idle")
                        _post_json_async(api_base, "/api/v1/hazard/clear", {})
                        show_toast("HAZARD CLEARED", (80, 240, 160), 1.4)
                    else:
                        poller.patch_optimistic(
                            active_hazard={"hazard": "landslide"},
                            tuanzi_state="obstacle",
                            hold_sec=0.8,
                        )
                        _post_json_async(
                            api_base,
                            "/api/v1/hazard/scan",
                            {"simulated_hazard": "landslide", "synthesize_audio": False},
                        )
                        show_toast("HAZARD DEMO TRIGGERED!", (255, 90, 50), 1.6)

                else:
                    # 中央表情区交互：Muse 审批 > 障碍锁定保护 > 敲木鱼连击 > 摸头杀害羞
                    if pending:
                        poller.patch_optimistic(pending_muse=None, tuanzi_state="happy")
                        _post_json_async(
                            api_base,
                            "/api/v1/muse/approve",
                            {"method": "screen_tap", "synthesize_audio": False},
                        )
                        show_toast("MUSE APPROVED!", (0, 235, 160), 1.6)
                    elif hazard:
                        show_toast("HAZARD LOCKED! TAP CLEAR", (255, 190, 40), 1.2)
                    elif t_state == "moku":
                        nxt_cnt = moku_count + 1
                        last_seen_moku = nxt_cnt
                        knock_anim_until = now + 0.34
                        poller.patch_optimistic(tuanzi_state="moku", moku_count=nxt_cnt)
                        _post_json_async(api_base, "/api/v1/moku", {"synthesize_audio": False})
                        show_toast(f"DONG! MERIT +1 ({nxt_cnt})", (255, 215, 70), 1.2)
                    else:
                        pat_anim_until = now + 0.45
                        poller.patch_optimistic(tuanzi_state="shy", hold_sec=0.7)
                        _post_json_async(
                            api_base,
                            "/api/v1/sensor/event",
                            {"type": "event", "event": "touch", "data": {"pressed": True}, "synthesize_audio": False},
                        )
                        show_toast("PAT HEAD ~ SHY!", (255, 140, 200), 1.2)

            # === 开始绘制 640x480 画布 ===
            canvas = image.Image(W, H, image.Format.FMT_RGB888)
            canvas.draw_rect(0, 0, W, H, color=image.Color.from_rgb(0, 0, 0), thickness=-1)

            dx = int(max(-1.0, min(1.0, float(imu.get("eye_x", 0.0)))) * 20)
            dy = int(max(-1.0, min(1.0, float(imu.get("eye_y", 0.0)))) * 14)

            # 敲木鱼弹跳偏移
            knock_active = now < knock_anim_until
            if knock_active:
                prog = (knock_anim_until - now) / 0.34
                dy += int(16 * prog)

            sprite = get_cached_sprite(skin, t_state)
            if sprite is not None:
                sx = (W - sprite.width()) // 2 + dx
                sy = (H - sprite.height()) // 2 + dy
                canvas.draw_image(sx, sy, sprite)

            # 敲木鱼金色光圈 + 漂浮 +1
            if knock_active:
                prog = (knock_anim_until - now) / 0.34
                ring_r = int(205 + (1.0 - prog) * 32)
                gold = image.Color.from_rgb(255, 212, 60)
                canvas.draw_circle(W // 2, H // 2, ring_r, color=gold, thickness=4)
                float_y = int(42 - (1.0 - prog) * 28)
                canvas.draw_string(W // 2 - 42, max(8, float_y), "MERIT +1", color=gold, scale=2.0)

            # 摸头杀粉色光圈
            if now < pat_anim_until:
                pink = image.Color.from_rgb(255, 130, 195)
                canvas.draw_circle(W // 2, H // 2, 218, color=pink, thickness=3)

            # 左侧 & 右侧 4 个触控按钮
            accent = SKIN_ACCENTS.get(skin, (0, 210, 255))
            if t_state == "moku":
                _draw_btn(canvas, image, BTN_MOKU, "MOKU", "EXIT", (255, 208, 60), (48, 36, 6))
            else:
                _draw_btn(canvas, image, BTN_MOKU, "MOKU", "TAP", (110, 185, 235), (14, 24, 38))

            if hazard:
                _draw_btn(canvas, image, BTN_ALERT, "CLEAR", "SAFE", (255, 95, 65), (56, 12, 10))
            else:
                _draw_btn(canvas, image, BTN_ALERT, "ALERT", "DEMO", (255, 168, 45), (36, 22, 8))

            _draw_btn(canvas, image, BTN_SKIN, "SKIN", skin[:6].upper(), accent, (18, 22, 34))

            if now < home_arm_until:
                _draw_btn(canvas, image, BTN_HOME, "EXIT?", "AGAIN", (255, 155, 40), (54, 26, 8))
            else:
                _draw_btn(canvas, image, BTN_HOME, "HOME", "2xTAP", (115, 130, 150), (14, 18, 26))

            # 左中：语音在线脉冲绿点 + 累计功德牌
            pulse_g = 235 if int(now * 2) % 2 == 0 else 150
            canvas.draw_circle(22, 185, 6, color=image.Color.from_rgb(40, pulse_g, 135), thickness=-1)
            canvas.draw_string(34, 177, "MIC", color=image.Color.from_rgb(130, 230, 175), scale=1.25)
            if moku_count > 0:
                canvas.draw_string(12, 218, "MERIT", color=image.Color.from_rgb(255, 205, 70), scale=1.2)
                canvas.draw_string(14, 246, f"+{moku_count}", color=image.Color.from_rgb(255, 230, 120), scale=1.8)
            else:
                canvas.draw_string(10, 220, "TAP", color=image.Color.from_rgb(120, 145, 175), scale=1.15)
                canvas.draw_string(10, 242, "FACE", color=image.Color.from_rgb(120, 145, 175), scale=1.15)

            # 右中：当前状态指示
            canvas.draw_string(W - 88, 198, "STATE", color=image.Color.from_rgb(115, 140, 168), scale=1.15)
            st_col = (255, 212, 70) if t_state == "moku" else (accent if not hazard else (255, 75, 50))
            canvas.draw_string(W - 88, 224, t_state[:6].upper(), color=image.Color.from_rgb(*st_col), scale=1.35)

            # 顶/底高优横幅（路障红黄爆闪 / Muse 确认 / 临时 Toast）
            if hazard:
                bcol = (
                    image.Color.from_rgb(255, 195, 0)
                    if int(now * 6) % 2 == 0
                    else image.Color.from_rgb(255, 28, 12)
                )
                canvas.draw_rect(100, 4, W - 200, H - 8, color=bcol, thickness=7)
                canvas.draw_string(118, 14, f"! HAZARD: {str(hazard.get('hazard', 'ALERT')).upper()} !", color=bcol, scale=1.7)
            elif pending:
                bcol = image.Color.from_rgb(0, 228, 255)
                canvas.draw_rect(100, 4, W - 200, H - 8, color=bcol, thickness=5)
                msg = "TAP FACE TO APPROVE" if pending.get("status") == "awaiting_approval" else "HIGH LOAD DEFERRED"
                canvas.draw_string(132, 14, msg, color=bcol, scale=1.55)
            elif now < toast_until and toast_text:
                canvas.draw_string(
                    136,
                    H - 32,
                    toast_text,
                    color=image.Color.from_rgb(*toast_color),
                    scale=1.45,
                )

            # 触摸点击反馈波纹
            if ripple_pos is not None and now < ripple_until:
                rx, ry = ripple_pos
                r_prog = 1.0 - (ripple_until - now) / 0.28
                canvas.draw_circle(
                    rx,
                    ry,
                    int(10 + 26 * r_prog),
                    color=image.Color.from_rgb(230, 245, 255),
                    thickness=2,
                )

            disp.show(canvas)
            time.sleep(0.045)
    finally:
        try:
            disp.close()
        except Exception:
            pass
        if _exit_to_launcher:
            try:
                subprocess.run(["pkill", "-x", "o5-harness-rs"], check=False)
                subprocess.run(["pkill", "-f", "feeder_camera.py"], check=False)
                subprocess.run(["systemctl", "start", "launcher.service"], check=False)
            except Exception as exc:
                print(f"[face_display] restore launcher warn: {exc}", flush=True)


if __name__ == "__main__":
    api = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
    run_native_display(api)
