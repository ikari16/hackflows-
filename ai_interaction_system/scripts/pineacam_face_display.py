"""【松果 CAM 2.4 寸极简座舱主屏 + 二级哑光工业控制台 (640x480)】
设计原则（告别生硬堆叠按钮，对齐量产车载硬件审美）：
  1. 一级主界面（纯净驾驶舱）：
     - 全黑 OLED 沉浸画布（与硬件边框无痕融合），正中央纯净呈现成员5四套表情（368x368，无任何两侧拥挤按钮）；
     - 左上仅保留极简呼吸状态小圆点 + 短标签（如 `● 喊「团子」`，轻点亦可快捷唤醒）；
     - 右上仅保留 1 枚克制的哑光入口胶囊 `控制`（带极简三道杠图标），点击展开二级控制窗口；
     - 底部由 1px 精密分割线引出干净的两行实时数据 HUD：
         第 1 行：核心实时遥测（形象 · 状态 · 音量 · 驾驶负荷 / 木鱼功德）
         第 2 行：最新实时提示语 / AI 副驾回复
     - 直接轻点屏幕中央表情即可互动（摸头害羞 / 木鱼连敲 / Muse 一键授权）。
  2. 二级控制窗口（点右上 `控制` 进入）：
     - 哑光黑曜石底色 (#0C0E12) + 扁平钛灰卡片 (#15181E) + 1px 精灰描边 + 纯白选中高对比（零廉价霓虹）；
     - 顶部下划线 3 页签：`语音音量`（实时音量条/模式/唤醒词/灵敏度）、`车载功能`（路障/Muse/熄火/导航/防困/氛围灯）、`形象系统`（四皮肤/木鱼/复原/重启/退出）。
"""

from __future__ import annotations

import json
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.net_utils import urlopen_smart

SKINS_DIR = ROOT_DIR / "assets" / "skins"
SKIN_NAMES_ZH: Dict[str, str] = {
    "tuanzi": "团子",
    "thanos": "紫金灭霸",
    "naiwa": "抽象奶蛙",
    "taffy": "永雏塔菲",
}
SKIN_ACCENT_BAR: Dict[str, Tuple[int, int, int]] = {
    "tuanzi": (110, 200, 235),
    "thanos": (165, 115, 225),
    "naiwa": (235, 195, 70),
    "taffy": (235, 130, 180),
}
STATE_ZH: Dict[str, str] = {
    "idle": "待机",
    "happy": "开心",
    "shy": "害羞",
    "moku": "敲木鱼",
    "obstacle": "高危警报",
    "drowsy": "防困醒醒",
    "thinking": "思考中",
    "listening": "聆听中",
    "speaking": "播报中",
    "sleeping": "休眠",
    "confused": "疑惑",
    "love": "比心",
    "sad": "委屈",
}

FONT_CANDIDATES = (
    "/maixapp/share/font/SourceHanSansCN-Regular.otf",
    "/maixapp/apps/scan_qrcode/assets/GenShinGothic-Monospace-Medium-2.ttf",
    "/maixapp/share/font/sans.ttf",
)

TOUCH_WAKE_PRESETS = ("团子", "你好团子", "星果", "紫金灭霸", "永雏塔菲", "抽象奶蛙")

# 哑光工业级色板（Polestar / Linear / Apple Pro 风格）
C_BLACK = (0, 0, 0)
C_BG = (12, 14, 18)
C_CARD = (21, 24, 30)
C_CARD_2 = (29, 34, 42)
C_LINE = (38, 43, 52)
C_LINE_HI = (58, 66, 80)
C_TEXT = (242, 245, 248)
C_TEXT_2 = (162, 171, 186)
C_MUTED = (102, 112, 128)
C_WHITE = (244, 246, 250)
C_DARK = (11, 13, 16)
C_OK = (46, 204, 113)
C_AMBER = (232, 152, 54)
C_RED = (230, 74, 78)

_running = True
_exit_to_launcher = False


def _handle_stop(*_: object) -> None:
    global _running
    _running = False


def _get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "10.33.59.1"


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


def _post_json_async(
    api_base: str,
    path: str,
    payload: dict,
    on_done: Optional[Callable[[dict], None]] = None,
) -> None:
    def _worker() -> None:
        try:
            req = urllib.request.Request(
                f"{api_base}{path}",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen_smart(req, timeout=2.5) as resp:
                raw = resp.read().decode("utf-8", errors="ignore")
                data = json.loads(raw) if raw else {}
                if on_done is not None:
                    on_done(data)
        except Exception as exc:
            print(f"[face_display] POST {path} failed: {exc}", flush=True)

    threading.Thread(target=_worker, daemon=True).start()


class _StatePoller:
    """后台 4Hz 同步 StarCone 状态、唤醒词与硬件扬声器音量，绝不阻塞 20fps 渲染."""

    def __init__(self, api_base: str) -> None:
        self.api_base = api_base
        self._lock = threading.Lock()
        self.ui_state: dict = {
            "state": "IDLE",
            "active_skin": "tuanzi",
            "tuanzi_state": "idle",
            "subtitle_ai": "喊「团子」唤醒语音，轻点头像互动，点右上「控制」调节",
            "imu_physics": {"eye_x": 0.0, "eye_y": 0.0},
            "driving_load": "low",
            "active_hazard": None,
            "pending_muse": None,
            "moku_count": 0,
        }
        self.wake_state: dict = {
            "mode": "wake_word",
            "words": ["团子", "小团子", "你好团子"],
            "threshold": 0.30,
            "runtime": {
                "wake_status": "standby",
                "kws_ready": False,
                "remaining_sec": 0,
                "last_triggered_word": "",
            },
        }
        self.patrol_state: dict = {"enabled": False, "interval_sec": 2.0, "scan_count": 0, "last_summary": ""}
        self.mcp_state: dict = {"enabled_mcp_count": 0, "total_discovered_tools": 0, "enabled_channel_count": 0}
        self.active_mode: str = "demo_booth"
        self.volume_pct: int = 80
        self._optimistic_until: float = 0.0
        self._vol_hold_until: float = 0.0
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        tick = 0
        while _running:
            try:
                with urlopen_smart(f"{self.api_base}/api/v1/state", timeout=0.8) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    ui = data.get("ui_state")
                    wk = data.get("wake_words")
                    pt = data.get("patrol")
                    mc = data.get("mcp_hub")
                    am = data.get("active_mode")
                    now = time.monotonic()
                    with self._lock:
                        if isinstance(wk, dict):
                            self.wake_state = wk
                        if isinstance(pt, dict):
                            self.patrol_state = pt
                        if isinstance(mc, dict):
                            self.mcp_state = mc
                        if isinstance(am, str) and am:
                            self.active_mode = am
                        if isinstance(ui, dict):
                            if now >= self._optimistic_until:
                                self.ui_state = ui
                            else:
                                if ui.get("active_hazard"):
                                    self.ui_state["active_hazard"] = ui["active_hazard"]
                                    self.ui_state["tuanzi_state"] = ui.get("tuanzi_state", "obstacle")
                                if int(ui.get("moku_count", 0)) > int(self.ui_state.get("moku_count", 0)):
                                    self.ui_state["moku_count"] = int(ui["moku_count"])
            except Exception:
                pass

            # 每 1 秒同步一次网页/API 调整后的音量，保证双端一致
            tick += 1
            if tick % 4 == 0:
                try:
                    with urlopen_smart(f"{self.api_base}/api/v1/hardware/volume", timeout=0.6) as vr:
                        vd = json.loads(vr.read().decode("utf-8"))
                        if vd.get("ok") and time.monotonic() >= self._vol_hold_until:
                            with self._lock:
                                self.volume_pct = int(vd.get("volume", self.volume_pct))
                except Exception:
                    pass
            time.sleep(0.25)

    def patch_optimistic(self, hold_sec: float = 0.65, **updates: object) -> None:
        with self._lock:
            self.ui_state.update(updates)
            self._optimistic_until = time.monotonic() + hold_sec

    def patch_wake(self, data: dict) -> None:
        if isinstance(data, dict) and data.get("ok"):
            with self._lock:
                self.wake_state = data

    def set_volume_local(self, pct: int) -> int:
        val = max(0, min(100, int(pct)))
        with self._lock:
            self.volume_pct = val
            self._vol_hold_until = time.monotonic() + 1.5
        _post_json_async(self.api_base, "/api/v1/hardware/volume", {"volume": val})
        return val

    def get(self) -> Tuple[dict, dict, int, dict, str, dict]:
        with self._lock:
            return (
                dict(self.ui_state),
                dict(self.wake_state),
                int(self.volume_pct),
                dict(self.patrol_state),
                str(self.active_mode),
                dict(self.mcp_state),
            )


def _in_rect(x: int, y: int, rect: Tuple[int, int, int, int]) -> bool:
    rx, ry, rw, rh = rect
    return rx <= x <= (rx + rw) and ry <= y <= (ry + rh)


def _rgb(image_mod, c: Tuple[int, int, int]):
    return image_mod.Color.from_rgb(c[0], c[1], c[2])


def _draw_centered(
    canvas,
    image_mod,
    rect: Tuple[int, int, int, int],
    text: str,
    color: Tuple[int, int, int],
    scale: float = 0.88,
    y_offset: int = 0,
) -> None:
    rx, ry, rw, rh = rect
    sz = image_mod.string_size(text, scale=scale)
    tx = rx + max(4, (rw - sz.width()) // 2)
    ty = ry + max(2, (rh - sz.height()) // 2) + y_offset
    canvas.draw_string(tx, ty, text, color=_rgb(image_mod, color), scale=scale)


def _draw_flat_btn(
    canvas,
    image_mod,
    rect: Tuple[int, int, int, int],
    label: str,
    sub: str = "",
    active: bool = False,
    accent_bar: Optional[Tuple[int, int, int]] = None,
    fill: Optional[Tuple[int, int, int]] = None,
    border: Optional[Tuple[int, int, int]] = None,
    text_col: Optional[Tuple[int, int, int]] = None,
    scale: float = 0.86,
) -> None:
    rx, ry, rw, rh = rect
    bg = fill if fill is not None else (C_WHITE if active else C_CARD)
    bd = border if border is not None else (C_WHITE if active else C_LINE)
    tc = text_col if text_col is not None else (C_DARK if active else C_TEXT)
    sc = (62, 70, 82) if active else C_MUTED

    canvas.draw_rect(rx, ry, rw, rh, color=_rgb(image_mod, bg), thickness=-1)
    canvas.draw_rect(rx, ry, rw, rh, color=_rgb(image_mod, bd), thickness=1)
    if accent_bar is not None and not active:
        canvas.draw_rect(rx, ry + 1, 4, rh - 2, color=_rgb(image_mod, accent_bar), thickness=-1)
    if sub:
        _draw_centered(canvas, image_mod, rect, label, tc, scale=scale, y_offset=-10)
        _draw_centered(canvas, image_mod, rect, sub, sc, scale=scale * 0.78, y_offset=12)
    else:
        _draw_centered(canvas, image_mod, rect, label, tc, scale=scale)


def _trim_zh(text: str, max_chars: int = 32) -> str:
    clean = " ".join(str(text or "").strip().split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 1] + "…"


def run_native_display(api_base: str = "http://127.0.0.1:8080") -> None:
    global _running, _exit_to_launcher
    try:
        from maix import app, display, image, touchscreen  # type: ignore
    except ImportError:
        print("[ERROR] 当前非松果 CAM (MaixPy) 环境。请访问 http://192.168.43.23:8090/debug")
        sys.exit(1)

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    zh_loaded = False
    for fp in FONT_CANDIDATES:
        if Path(fp).exists():
            try:
                image.load_font("zh", fp, size=22)
                image.set_default_font("zh")
                zh_loaded = True
                print(f"[OK] 已加载中文字体: {fp}", flush=True)
                break
            except Exception as exc:
                print(f"[WARN] 加载字体失败 {fp}: {exc}", flush=True)

    W, H = 640, 480
    disp = display.Display(width=W, height=H)
    ts = touchscreen.TouchScreen()
    poller = _StatePoller(api_base)
    local_ip = _get_local_ip()
    print(f"[OK] 松果 CAM 2.4寸极简主屏与二级控制台已点亮 ({W}x{H}, zh={zh_loaded}, ip={local_ip})", flush=True)

    # ===== 一级主界面热区（极简：仅有左上快捷唤醒状态区 + 右上唯一「控制」入口 + 中央纯净表情） =====
    H_TOP_WAKE = (8, 8, 176, 56)
    H_TOP_MENU = (W - 114, 12, 98, 44)
    H_FACE_ZONE = (130, 12, 380, 372)

    # ===== 二级控制窗口顶部栏（极简下划线 3 页签） =====
    P_BACK = (12, 10, 96, 44)
    P_TAB_0 = (134, 8, 152, 48)  # 语音音量
    P_TAB_1 = (298, 8, 152, 48)  # 车载功能
    P_TAB_2 = (462, 8, 152, 48)  # 形象系统

    # 二级页签 0：语音音量
    T0_VOL_DN = (20, 104, 68, 46)
    T0_VOL_BAR = (98, 104, 444, 46)
    T0_VOL_UP = (552, 104, 68, 46)

    T0_M_WAKE = (20, 178, 146, 48)
    T0_M_TAP = (172, 178, 146, 48)
    T0_M_OPEN = (324, 178, 146, 48)
    T0_TALK_NOW = (484, 178, 136, 48)

    T0_WORDS: List[Tuple[str, Tuple[int, int, int, int]]] = [
        (TOUCH_WAKE_PRESETS[0], (20, 260, 192, 50)),
        (TOUCH_WAKE_PRESETS[1], (224, 260, 192, 50)),
        (TOUCH_WAKE_PRESETS[2], (428, 260, 192, 50)),
        (TOUCH_WAKE_PRESETS[3], (20, 320, 192, 50)),
        (TOUCH_WAKE_PRESETS[4], (224, 320, 192, 50)),
        (TOUCH_WAKE_PRESETS[5], (428, 320, 192, 50)),
    ]

    T0_THR_HI = (20, 404, 140, 48)
    T0_THR_STD = (168, 404, 140, 48)
    T0_THR_STR = (316, 404, 140, 48)
    T0_RESET = (472, 404, 148, 48)

    # 二级页签 1：车载与云端 MCP 功能（真镜头扫描 + 巡检 + 滑坡演示 + 报平安 + 写待办 + 车家互联）
    T1_REAL_SCAN = (20, 82, 192, 92)
    T1_PATROL = (224, 82, 192, 92)
    T1_LAND = (428, 82, 192, 92)
    T1_MUSE = (20, 188, 192, 92)
    T1_TODO = (224, 188, 192, 92)
    T1_HOME = (428, 188, 192, 92)

    T1_PARK = (20, 312, 112, 52)
    T1_L_ORA = (142, 312, 112, 52)
    T1_L_BLU = (264, 312, 112, 52)
    T1_L_OFF = (386, 312, 112, 52)
    T1_CLEAR = (508, 312, 112, 52)

    # 二级页签 2：形象与模式
    T2_SKINS = [
        ("tuanzi", (20, 82, 142, 74)),
        ("thanos", (173, 82, 142, 74)),
        ("naiwa", (326, 82, 142, 74)),
        ("taffy", (479, 82, 141, 74)),
    ]
    T2_MODES = [
        ("highway_guard", "长途护航", (20, 180, 142, 58)),
        ("traffic_relax", "堵车解压", (173, 180, 142, 58)),
        ("demo_booth", "展厅演示", (326, 180, 142, 58)),
        ("night_care", "夜间护眼", (479, 180, 141, 58)),
    ]
    T2_MOKU = (20, 254, 192, 62)
    T2_NORMAL = (224, 254, 192, 62)
    T2_RECONN = (428, 254, 192, 62)
    T2_EXIT = (448, 398, 172, 52)

    SPRITE_CACHE_MAX = 24
    sprite_cache: "OrderedDict[str, object]" = OrderedDict()

    def get_sprite(skin: str, state: str):
        p = resolve_sprite_path(skin, state)
        if p is None:
            return None
        key = str(p)
        if key in sprite_cache:
            sprite_cache.move_to_end(key)
        else:
            try:
                loaded = image.load(key)
                if loaded.width() == 240 and loaded.height() == 320:
                    loaded = loaded.crop(0, 40, 240, 240)
                loaded = loaded.resize(368, 368)
                sprite_cache[key] = loaded
                while len(sprite_cache) > SPRITE_CACHE_MAX:
                    sprite_cache.popitem(last=False)
            except Exception as exc:
                print(f"[WARN] load sprite failed {key}: {exc}", flush=True)
                return None
        return sprite_cache[key]

    view_mode = "home"  # "home" | "panel"
    active_tab = 0
    was_pressed = False
    last_tap_mono = 0.0
    last_seen_moku = 0
    last_wake_status = ""
    knock_anim_until = 0.0
    pat_anim_until = 0.0
    home_arm_until = 0.0
    panel_toast = ""
    panel_toast_until = 0.0
    home_toast = ""
    home_toast_until = 0.0

    def show_msg(msg: str, dur: float = 3.6) -> None:
        nonlocal panel_toast, panel_toast_until, home_toast, home_toast_until
        panel_toast = msg
        panel_toast_until = time.monotonic() + dur
        home_toast = msg
        home_toast_until = time.monotonic() + dur

    try:
        while _running and not app.need_exit():
            now = time.monotonic()
            ui, wk, vol_pct, pt_state, cur_mode, mcp_st = poller.get()
            patrol_on = bool(pt_state.get("enabled", False))
            patrol_cnt = int(pt_state.get("scan_count", 0))
            try:
                patrol_iv = float(pt_state.get("interval_sec", 2.0))
            except (TypeError, ValueError):
                patrol_iv = 2.0
            mcp_cnt = int(mcp_st.get("enabled_mcp_count", 0))
            mcp_tools = int(mcp_st.get("total_discovered_tools", 0))
            bot_cnt = int(mcp_st.get("enabled_channel_count", 0))
            skin = str(ui.get("active_skin", "tuanzi"))
            t_state = str(ui.get("tuanzi_state", "idle"))
            hazard = ui.get("active_hazard")
            pending = ui.get("pending_muse")
            imu = ui.get("imu_physics") or {}
            moku_count = int(ui.get("moku_count", 0))
            driving_load = str(ui.get("driving_load", "low"))
            subtitle_ai = str(ui.get("subtitle_ai", "")).strip()

            wk_mode = str(wk.get("mode", "wake_word"))
            wk_words: List[str] = list(wk.get("words") or ["团子"])
            primary_word = wk_words[0] if wk_words else "团子"
            wk_thr = float(wk.get("threshold", 0.30))
            wk_rt = wk.get("runtime") or {}
            wk_status = str(wk_rt.get("wake_status", "standby"))
            wk_rem = int(wk_rt.get("remaining_sec", 0))
            wk_ready = bool(wk_rt.get("kws_ready", False))
            wk_last_word = str(wk_rt.get("last_triggered_word", ""))

            if wk_status != last_wake_status:
                if wk_status == "connecting":
                    show_msg(f"已听到「{wk_last_word or primary_word}」，正在接通语音...", 4.5)
                elif wk_status == "listening":
                    show_msg("语音已就绪，请直接说出指令", 4.0)
                elif wk_status == "offline":
                    show_msg("已唤醒但未联网：离线触控/路障/记录仪可用，连热点即可对话", 5.5)
                elif wk_status == "standby" and last_wake_status in ("listening", "connecting"):
                    show_msg(f"对话已结束，回到「{primary_word}」离线待机", 3.2)
                last_wake_status = wk_status

            if moku_count > last_seen_moku:
                last_seen_moku = moku_count
                knock_anim_until = now + 0.30
                show_msg(f"功德 +1（累计 {moku_count} 次 · 轻点头像继续）", 3.0)

            tx, ty, pressed = ts.read()
            is_new_tap = bool(pressed) and (not was_pressed) and ((now - last_tap_mono) >= 0.16)
            was_pressed = bool(pressed)

            if is_new_tap:
                last_tap_mono = now
                print(f"[touch] view={view_mode} tab={active_tab} ({tx},{ty})", flush=True)

                if view_mode == "home":
                    if _in_rect(tx, ty, H_TOP_MENU):
                        if hazard:
                            poller.patch_optimistic(active_hazard=None, tuanzi_state="idle")
                            _post_json_async(api_base, "/api/v1/hazard/clear", {})
                            show_msg("路障警报已解除，恢复正常巡航")
                        else:
                            view_mode = "panel"
                    elif _in_rect(tx, ty, H_TOP_WAKE):
                        if wk_status in ("listening", "connecting"):
                            _post_json_async(api_base, "/api/v1/wake_words/action", {"action": "sleep"}, on_done=poller.patch_wake)
                            show_msg("正在结束本轮语音对话...")
                        else:
                            _post_json_async(api_base, "/api/v1/wake_words/action", {"action": "wake"}, on_done=poller.patch_wake)
                            show_msg("已手动触发唤醒，正在连接语音...")
                    elif _in_rect(tx, ty, H_FACE_ZONE):
                        if pending:
                            poller.patch_optimistic(pending_muse=None, tuanzi_state="happy")
                            _post_json_async(
                                api_base,
                                "/api/v1/muse/approve",
                                {"method": "screen_tap", "synthesize_audio": False},
                                on_done=lambda d: show_msg(
                                    (d.get("muse_task") or {}).get("receipt", {}).get("delivery", {}).get("note")
                                    or d.get("ui_state", {}).get("subtitle_ai")
                                    or "云端 MCP / 机器人任务已授权执行",
                                    6.0,
                                ),
                            )
                            show_msg("已授权，正在执行云端 MCP / 机器人推送...")
                        elif hazard:
                            show_msg("高危路障锁定中，点右上角「解除」清除", 2.5)
                        elif t_state == "moku":
                            nxt_cnt = moku_count + 1
                            last_seen_moku = nxt_cnt
                            knock_anim_until = now + 0.30
                            poller.patch_optimistic(tuanzi_state="moku", moku_count=nxt_cnt)
                            _post_json_async(api_base, "/api/v1/moku", {"synthesize_audio": False})
                            show_msg(f"功德 +1（累计 {nxt_cnt} 次）", 2.5)
                        else:
                            pat_anim_until = now + 0.38
                            poller.patch_optimistic(tuanzi_state="shy", hold_sec=0.8)
                            _post_json_async(
                                api_base,
                                "/api/v1/sensor/event",
                                {"type": "event", "event": "touch", "data": {"pressed": True}, "synthesize_audio": False},
                            )
                            show_msg("摸头互动已触发", 2.4)

                else:
                    # ===== 二级控制窗口交互 =====
                    if _in_rect(tx, ty, P_BACK):
                        view_mode = "home"
                    elif _in_rect(tx, ty, P_TAB_0):
                        active_tab = 0
                    elif _in_rect(tx, ty, P_TAB_1):
                        active_tab = 1
                    elif _in_rect(tx, ty, P_TAB_2):
                        active_tab = 2

                    elif active_tab == 0:
                        if _in_rect(tx, ty, T0_VOL_DN):
                            v = poller.set_volume_local(vol_pct - 10)
                            show_msg(f"扬声器音量已调至 {v}%")
                        elif _in_rect(tx, ty, T0_VOL_UP):
                            v = poller.set_volume_local(vol_pct + 10)
                            show_msg(f"扬声器音量已调至 {v}%")
                        elif _in_rect(tx, ty, T0_VOL_BAR):
                            bx, _, bw, _ = T0_VOL_BAR
                            ratio = max(0.0, min(1.0, (tx - bx) / float(bw)))
                            v = poller.set_volume_local(int(round(ratio * 10)) * 10)
                            show_msg(f"扬声器音量已调至 {v}%")
                        elif _in_rect(tx, ty, T0_M_WAKE):
                            _post_json_async(api_base, "/api/v1/wake_words", {"mode": "wake_word"}, on_done=poller.patch_wake)
                            show_msg(f"已切换：喊词唤醒（默认「{primary_word}」）")
                        elif _in_rect(tx, ty, T0_M_TAP):
                            _post_json_async(api_base, "/api/v1/wake_words", {"mode": "tap_talk"}, on_done=poller.patch_wake)
                            show_msg("已切换：点按对讲（待机静音）")
                        elif _in_rect(tx, ty, T0_M_OPEN):
                            _post_json_async(api_base, "/api/v1/wake_words", {"mode": "always_on"}, on_done=poller.patch_wake)
                            show_msg("已切换：常开对话（安静车内）")
                        elif _in_rect(tx, ty, T0_TALK_NOW):
                            act = "sleep" if wk_status in ("listening", "connecting") else "wake"
                            _post_json_async(api_base, "/api/v1/wake_words/action", {"action": act}, on_done=poller.patch_wake)
                            show_msg("已结束对话" if act == "sleep" else "已触发手动唤醒，返回主屏说话")
                            if act == "wake":
                                view_mode = "home"
                        elif _in_rect(tx, ty, T0_THR_HI):
                            _post_json_async(api_base, "/api/v1/wake_words", {"threshold": 0.08}, on_done=poller.patch_wake)
                            show_msg("唤醒灵敏度：极敏 (0.08)")
                        elif _in_rect(tx, ty, T0_THR_STD):
                            _post_json_async(api_base, "/api/v1/wake_words", {"threshold": 0.14}, on_done=poller.patch_wake)
                            show_msg("唤醒灵敏度：灵敏 (0.14)")
                        elif _in_rect(tx, ty, T0_THR_STR):
                            _post_json_async(api_base, "/api/v1/wake_words", {"threshold": 0.25}, on_done=poller.patch_wake)
                            show_msg("唤醒灵敏度：标准 (0.25)")
                        elif _in_rect(tx, ty, T0_RESET):
                            _post_json_async(api_base, "/api/v1/wake_words", {"action": "reset_default"}, on_done=poller.patch_wake)
                            show_msg("已恢复默认唤醒词「团子」")
                        else:
                            for w_txt, rect in T0_WORDS:
                                if _in_rect(tx, ty, rect):
                                    _post_json_async(api_base, "/api/v1/wake_words", {"action": "toggle", "word": w_txt}, on_done=poller.patch_wake)
                                    show_msg(f"已更新唤醒词「{w_txt}」")
                                    break

                    elif active_tab == 1:
                        if _in_rect(tx, ty, T1_REAL_SCAN):
                            _post_json_async(
                                api_base,
                                "/api/v1/hazard/scan",
                                {"synthesize_audio": False},
                                on_done=lambda d: show_msg(
                                    f"前路实拍：{d.get('hazard_result', {}).get('label_zh', '扫描完成')}",
                                    5.0,
                                ),
                            )
                            show_msg("正在调用后置镜头实拍分析前路...")
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_PATROL):
                            nxt_pt = not patrol_on
                            _post_json_async(
                                api_base,
                                "/api/v1/hazard/patrol",
                                {"enabled": nxt_pt, "interval_sec": 2.0},
                            )
                            show_msg("后置镜头自动巡检已开启 (每2s)" if nxt_pt else "后置镜头自动巡检已关闭")
                        elif _in_rect(tx, ty, T1_LAND):
                            poller.patch_optimistic(active_hazard={"hazard": "landslide", "label_zh": "山体滑坡"}, tuanzi_state="obstacle", hold_sec=1.0)
                            _post_json_async(api_base, "/api/v1/hazard/scan", {"simulated_hazard": "landslide", "synthesize_audio": False})
                            show_msg("已触发远距山体滑坡高危预警", 5.0)
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_MUSE):
                            _post_json_async(
                                api_base,
                                "/api/v1/interact/text",
                                {"text": "帮我给家人发个消息说前方路况良好正在回家", "synthesize_audio": False},
                                on_done=lambda d: show_msg(d.get("ui_state", {}).get("subtitle_ai", "报平安已起草，点头像推云端"), 6.0),
                            )
                            show_msg("报平安已起草，返回主屏点头像授权发送")
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_TODO):
                            _post_json_async(
                                api_base,
                                "/api/v1/interact/text",
                                {"text": "帮我写个待办：到达目的地后给客户发项目报价", "synthesize_audio": False},
                                on_done=lambda d: show_msg(d.get("ui_state", {}).get("subtitle_ai", "云端待办已起草，点头像授权"), 6.0),
                            )
                            show_msg("云端待办已起草，返回主屏点头像授权写入")
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_HOME):
                            _post_json_async(
                                api_base,
                                "/api/v1/interact/text",
                                {"text": "快到家了帮我提前打开家里客厅空调", "synthesize_audio": False},
                                on_done=lambda d: show_msg(d.get("ui_state", {}).get("subtitle_ai", "车家互联指令已就绪，点头像执行"), 6.0),
                            )
                            show_msg("车家互联开空调已起草，返回主屏点头像执行")
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_PARK):
                            _post_json_async(
                                api_base,
                                "/api/v1/parking/engine_off",
                                {"trigger": "touch_panel", "synthesize_audio": False},
                                on_done=lambda d: show_msg(d.get("parking_reminder", {}).get("speech", "已生成下车防遗忘清单"), 6.5),
                            )
                            show_msg("正在播报熄火下车清单...")
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_L_ORA):
                            _post_json_async(api_base, "/api/v1/harness/tool/control_cabin_light", {"mode": "breathe", "color": "落日橙", "brightness": 72})
                            show_msg("氛围灯：落日橙")
                        elif _in_rect(tx, ty, T1_L_BLU):
                            _post_json_async(api_base, "/api/v1/harness/tool/control_cabin_light", {"mode": "solid", "color": "冰蓝", "brightness": 82})
                            show_msg("氛围灯：冰蓝提神")
                        elif _in_rect(tx, ty, T1_L_OFF):
                            _post_json_async(api_base, "/api/v1/harness/tool/control_cabin_light", {"mode": "off", "brightness": 0})
                            show_msg("氛围灯已关闭")
                        elif _in_rect(tx, ty, T1_CLEAR):
                            poller.patch_optimistic(active_hazard=None, tuanzi_state="idle")
                            _post_json_async(api_base, "/api/v1/hazard/clear", {})
                            show_msg("已清除所有路障警报")

                    elif active_tab == 2:
                        hit_t2 = False
                        for sid, rect in T2_SKINS:
                            if _in_rect(tx, ty, rect):
                                hit_t2 = True
                                poller.patch_optimistic(active_skin=sid, tuanzi_state="happy")
                                _post_json_async(api_base, "/api/v1/skin", {"skin": sid, "synthesize_audio": False})
                                show_msg(f"已切换形象：{SKIN_NAMES_ZH[sid]}")
                                view_mode = "home"
                                break
                        if not hit_t2:
                            for mid, mlabel, rect in T2_MODES:
                                if _in_rect(tx, ty, rect):
                                    hit_t2 = True
                                    _post_json_async(api_base, "/api/v1/mode", {"mode": mid, "synthesize_audio": False})
                                    show_msg(f"已切换一键场景：{mlabel}")
                                    view_mode = "home"
                                    break
                        if not hit_t2:
                            if _in_rect(tx, ty, T2_MOKU):
                                nxt_cnt = moku_count + 1
                                last_seen_moku = nxt_cnt
                                knock_anim_until = now + 0.30
                                poller.patch_optimistic(tuanzi_state="moku", moku_count=nxt_cnt)
                                _post_json_async(api_base, "/api/v1/moku", {"synthesize_audio": False})
                                show_msg(f"进入敲木鱼模式 · 功德 +{nxt_cnt}")
                                view_mode = "home"
                            elif _in_rect(tx, ty, T2_NORMAL):
                                poller.patch_optimistic(tuanzi_state="idle", active_hazard=None)
                                _post_json_async(api_base, "/api/v1/moku/exit", {"synthesize_audio": False})
                                _post_json_async(api_base, "/api/v1/hazard/clear", {})
                                show_msg("已恢复正常待机状态")
                                view_mode = "home"
                            elif _in_rect(tx, ty, T2_RECONN):
                                _post_json_async(api_base, "/api/v1/wake_words/action", {"action": "reconnect"}, on_done=poller.patch_wake)
                                show_msg("已重新初始化语音唤醒服务")
                            elif _in_rect(tx, ty, T2_EXIT):
                                if now < home_arm_until:
                                    _exit_to_launcher = True
                                    _running = False
                                    break
                                else:
                                    home_arm_until = now + 2.5
                                    show_msg("再点一次确认返回松果原厂桌面", 2.5)

            # ======================== 渲染 640x480 画面 ========================
            canvas = image.Image(W, H, image.Format.FMT_RGB888)

            if view_mode == "home":
                # 1. 纯黑 OLED 画布，与边框无痕融合
                canvas.draw_rect(0, 0, W, H, color=_rgb(image, C_BLACK), thickness=-1)

                # 2. 中央纯净大表情（无两侧按钮干扰）
                dx = int(max(-1.0, min(1.0, float(imu.get("eye_x", 0.0)))) * 16)
                dy = int(max(-1.0, min(1.0, float(imu.get("eye_y", 0.0)))) * 12)
                knock_active = now < knock_anim_until
                if knock_active:
                    dy += int(14 * ((knock_anim_until - now) / 0.30))

                sprite = get_sprite(skin, t_state)
                if sprite is not None:
                    canvas.draw_image((W - sprite.width()) // 2 + dx, 14 + dy, sprite)

                if knock_active:
                    _draw_centered(canvas, image, (220, 20, 200, 30), "功德 +1", C_AMBER, scale=1.05)

                # 3. 顶部左侧：极简状态指示点（非生硬大方块）
                if wk_status == "listening":
                    dot_col = C_OK
                    top_lbl = f"聆听中 {wk_rem}s"
                elif wk_status == "connecting":
                    dot_col = C_AMBER
                    top_lbl = "接通语音..."
                elif wk_status == "mic_busy":
                    dot_col = C_AMBER
                    top_lbl = "情绪听声..."
                elif wk_status == "offline":
                    dot_col = C_AMBER
                    top_lbl = "离线待机"
                elif wk_mode == "tap_talk":
                    dot_col = C_MUTED
                    top_lbl = "静音待机"
                elif wk_mode == "always_on":
                    dot_col = C_OK
                    top_lbl = "常开对话"
                else:
                    dot_col = C_OK if wk_ready else C_AMBER
                    top_lbl = f"喊「{primary_word[:4]}」"

                canvas.draw_circle(24, 34, 5, color=_rgb(image, dot_col), thickness=-1)
                canvas.draw_string(38, 22, top_lbl, color=_rgb(image, C_TEXT_2), scale=0.84)

                # 4. 顶部右侧：唯一控制入口（高危警报时切换为简洁解除键）
                if hazard:
                    _draw_flat_btn(canvas, image, H_TOP_MENU, "解除", fill=(58, 18, 20), border=C_RED, text_col=(255, 210, 210), scale=0.84)
                    # 顶部居中极简危险警示条
                    hz_txt = str(hazard.get("label_zh") or hazard.get("hazard") or "前方路障")
                    _draw_centered(canvas, image, (170, 14, 300, 36), f"高危预警 · {hz_txt}", C_RED if int(now * 5) % 2 == 0 else C_AMBER, scale=0.92)
                else:
                    mx, my, mw, mh = H_TOP_MENU
                    canvas.draw_rect(mx, my, mw, mh, color=_rgb(image, C_CARD), thickness=-1)
                    canvas.draw_rect(mx, my, mw, mh, color=_rgb(image, C_LINE_HI), thickness=1)
                    # 极简三横线菜单符号 + "控制"
                    for i in range(3):
                        ly = my + 15 + i * 6
                        canvas.draw_rect(mx + 14, ly, 16, 2, color=_rgb(image, C_TEXT_2), thickness=-1)
                    canvas.draw_string(mx + 38, my + 11, "控制", color=_rgb(image, C_TEXT), scale=0.84)

                if pending and not hazard:
                    # 醒目胶囊提示：明确告知支持「语音说确认发送」或「轻点屏幕头像」双模授权，且不被普通提示覆盖
                    p_rect = (146, 12, 348, 42)
                    p_bg = (58, 40, 12) if pending.get("status") == "awaiting_approval" else (42, 34, 22)
                    canvas.draw_rect(p_rect[0], p_rect[1], p_rect[2], p_rect[3], color=_rgb(image, p_bg), thickness=-1)
                    canvas.draw_rect(p_rect[0], p_rect[1], p_rect[2], p_rect[3], color=_rgb(image, C_AMBER), thickness=2)
                    pmsg = (
                        "待发消息 · 说「确认发送」或点头像"
                        if pending.get("status") == "awaiting_approval"
                        else "高负荷暂缓 · 点头像或说「确认发送」"
                    )
                    _draw_centered(canvas, image, p_rect, pmsg, (255, 220, 130), scale=0.78)

                # 5. 底部两行极简实时数据 HUD（仅 1px 精密分割线，彻底告别杂乱）
                hud_line_col = C_RED if hazard else (C_OK if wk_status == "listening" else C_LINE)
                canvas.draw_rect(20, 392, W - 40, 1, color=_rgb(image, hud_line_col), thickness=-1)

                skin_zh = SKIN_NAMES_ZH.get(skin, skin)
                st_zh = STATE_ZH.get(t_state, t_state)
                load_zh = "高负荷" if driving_load == "high" else "平稳"
                pt_tag = f" · 巡检{patrol_iv:g}s" if patrol_on else ""
                cloud_tag = f" · 云端{mcp_cnt + bot_cnt}" if (mcp_cnt + bot_cnt) > 0 else ""
                if moku_count > 0:
                    line1 = f"{skin_zh} · {st_zh} · 功德 {moku_count} · 音量 {vol_pct}%{pt_tag}{cloud_tag}"
                else:
                    line1 = f"{skin_zh} · {st_zh} · 音量 {vol_pct}% · {load_zh}{pt_tag}{cloud_tag}"

                line2_raw = (
                    home_toast
                    if now < home_toast_until and home_toast
                    else (subtitle_ai or f"喊「{primary_word}」唤醒语音，点右上角「控制」进入全部设置")
                )
                line2 = _trim_zh(line2_raw, max_chars=33)

                canvas.draw_string(24, 404, _trim_zh(line1, 34), color=_rgb(image, C_TEXT), scale=0.84)
                canvas.draw_string(24, 439, line2, color=_rgb(image, C_MUTED if not hazard else C_AMBER), scale=0.78)

            else:
                # ======================== 二级哑光工业控制台 ========================
                canvas.draw_rect(0, 0, W, H, color=_rgb(image, C_BG), thickness=-1)

                # 顶部统一导航栏 + 1px 底线
                canvas.draw_rect(0, 62, W, 1, color=_rgb(image, C_LINE), thickness=-1)
                _draw_flat_btn(canvas, image, P_BACK, "‹ 返回", fill=C_CARD, border=C_LINE, text_col=C_TEXT_2, scale=0.84)

                for idx, (rect, label) in enumerate([(P_TAB_0, "语音音量"), (P_TAB_1, "车载功能"), (P_TAB_2, "形象系统")]):
                    sel = active_tab == idx
                    _draw_centered(canvas, image, rect, label, C_TEXT if sel else C_MUTED, scale=0.88)
                    if sel:
                        rx, ry, rw, rh = rect
                        canvas.draw_rect(rx + 28, 60, rw - 56, 3, color=_rgb(image, C_WHITE), thickness=-1)

                if active_tab == 0:
                    # 1. 扬声器音量条（黑白极简风）
                    canvas.draw_string(22, 74, f"扬声器音量", color=_rgb(image, C_TEXT_2), scale=0.80)
                    canvas.draw_string(W - 76, 74, f"{vol_pct}%", color=_rgb(image, C_TEXT), scale=0.84)
                    _draw_flat_btn(canvas, image, T0_VOL_DN, "−", scale=1.0)
                    _draw_flat_btn(canvas, image, T0_VOL_UP, "+", scale=1.0)
                    bx, by, bw, bh = T0_VOL_BAR
                    canvas.draw_rect(bx, by, bw, bh, color=_rgb(image, C_CARD), thickness=-1)
                    canvas.draw_rect(bx, by, bw, bh, color=_rgb(image, C_LINE), thickness=1)
                    fill_w = max(0, int((bw - 8) * (vol_pct / 100.0)))
                    if fill_w > 0:
                        canvas.draw_rect(bx + 4, by + 16, fill_w, bh - 32, color=_rgb(image, C_WHITE), thickness=-1)

                    # 2. 触发模式 + 立即说话
                    canvas.draw_string(22, 156, "语音触发模式", color=_rgb(image, C_MUTED), scale=0.74)
                    _draw_flat_btn(canvas, image, T0_M_WAKE, "喊词唤醒", active=(wk_mode == "wake_word"), scale=0.80)
                    _draw_flat_btn(canvas, image, T0_M_TAP, "点按对讲", active=(wk_mode == "tap_talk"), scale=0.80)
                    _draw_flat_btn(canvas, image, T0_M_OPEN, "常开对话", active=(wk_mode == "always_on"), scale=0.80)

                    is_live = wk_status in ("listening", "connecting")
                    _draw_flat_btn(
                        canvas, image, T0_TALK_NOW,
                        "结束对话" if is_live else "立即说话",
                        fill=(20, 56, 36) if is_live else C_CARD_2,
                        border=C_OK if is_live else C_LINE_HI,
                        text_col=(185, 255, 210) if is_live else C_TEXT,
                        scale=0.80,
                    )

                    # 3. 唤醒词快捷勾选
                    active_set = set(wk_words)
                    cur_str = " / ".join(wk_words[:4])
                    canvas.draw_string(22, 236, f"唤醒词：{cur_str}（网页 :8090/debug 可输入任意词）", color=_rgb(image, C_MUTED), scale=0.72)
                    for w_txt, rect in T0_WORDS:
                        _draw_flat_btn(canvas, image, rect, w_txt, active=(w_txt in active_set), scale=0.82)

                    # 4. 唤醒灵敏度 + 恢复默认
                    canvas.draw_string(22, 380, "唤醒灵敏度", color=_rgb(image, C_MUTED), scale=0.74)
                    _draw_flat_btn(canvas, image, T0_THR_HI, "极敏 0.08", active=(abs(wk_thr - 0.08) < 0.03), scale=0.78)
                    _draw_flat_btn(canvas, image, T0_THR_STD, "灵敏 0.14", active=(abs(wk_thr - 0.14) < 0.04), scale=0.78)
                    _draw_flat_btn(canvas, image, T0_THR_STR, "标准 0.25", active=(abs(wk_thr - 0.25) < 0.05), scale=0.78)
                    _draw_flat_btn(canvas, image, T0_RESET, "恢复默认", fill=C_CARD_2, border=C_LINE_HI, text_col=C_TEXT_2, scale=0.78)

                elif active_tab == 1:
                    _draw_flat_btn(canvas, image, T1_REAL_SCAN, "实拍扫前路", "后置真镜头分析", accent_bar=C_OK, scale=0.84)
                    _draw_flat_btn(
                        canvas, image, T1_PATROL,
                        "巡检：运行中" if patrol_on else "自动巡检：关",
                        f"已扫 {patrol_cnt} 帧 · 每{patrol_iv:g}s" if patrol_on else "点此开启前路巡检",
                        active=patrol_on,
                        accent_bar=None if patrol_on else C_AMBER,
                        scale=0.82,
                    )
                    _draw_flat_btn(canvas, image, T1_LAND, "滑坡预警演示", "红黄爆闪 · 锁定", accent_bar=C_RED, scale=0.84)
                    _draw_flat_btn(canvas, image, T1_MUSE, "Muse 报平安", "推至群机器人/微信", accent_bar=C_WHITE, scale=0.84)
                    _draw_flat_btn(canvas, image, T1_TODO, "云端写待办", "MCP 日程/飞书", accent_bar=(90, 175, 240), scale=0.84)
                    _draw_flat_btn(canvas, image, T1_HOME, "车家开空调", "HA / 智能家居", accent_bar=C_OK, scale=0.84)

                    canvas.draw_string(22, 288, "下车清单 · 车内氛围灯 · 警报复位", color=_rgb(image, C_MUTED), scale=0.74)
                    _draw_flat_btn(canvas, image, T1_PARK, "下车清单", accent_bar=C_AMBER, scale=0.78)
                    _draw_flat_btn(canvas, image, T1_L_ORA, "暖橙灯", accent_bar=(232, 122, 48), scale=0.78)
                    _draw_flat_btn(canvas, image, T1_L_BLU, "冰蓝灯", accent_bar=(65, 165, 245), scale=0.78)
                    _draw_flat_btn(canvas, image, T1_L_OFF, "关灯", scale=0.78)
                    _draw_flat_btn(canvas, image, T1_CLEAR, "清警报", fill=C_CARD_2, border=C_LINE_HI, scale=0.78)

                    canvas.draw_rect(20, 386, W - 40, 1, color=_rgb(image, C_LINE), thickness=-1)
                    default_cloud_msg = f"云端通道：{mcp_cnt} MCP ({mcp_tools} 工具) · {bot_cnt} 机器人账号（:8090/debug 配置）"
                    msg_p = panel_toast if now < panel_toast_until and panel_toast else default_cloud_msg
                    canvas.draw_string(22, 404, _trim_zh(msg_p, 35), color=_rgb(image, C_TEXT_2), scale=0.78)

                elif active_tab == 2:
                    canvas.draw_string(22, 66, "副驾形象", color=_rgb(image, C_MUTED), scale=0.70)
                    for sid, rect in T2_SKINS:
                        is_cur = skin == sid
                        _draw_flat_btn(
                            canvas, image, rect,
                            SKIN_NAMES_ZH[sid],
                            "当前" if is_cur else "切换",
                            active=is_cur,
                            accent_bar=None if is_cur else SKIN_ACCENT_BAR[sid],
                            scale=0.82,
                        )

                    canvas.draw_string(22, 160, "一键驾驶场景模式", color=_rgb(image, C_MUTED), scale=0.70)
                    for mid, mlabel, rect in T2_MODES:
                        _draw_flat_btn(canvas, image, rect, mlabel, active=(cur_mode == mid), scale=0.80)

                    _draw_flat_btn(canvas, image, T2_MOKU, "敲木鱼", f"累计 {moku_count}", accent_bar=C_AMBER, scale=0.80)
                    _draw_flat_btn(canvas, image, T2_NORMAL, "恢复待机", "退出木鱼/警报", scale=0.80)
                    _draw_flat_btn(canvas, image, T2_RECONN, "重启语音", "唤醒异常点此", scale=0.80)

                    # 底部系统信息 + 安全退出桌面
                    canvas.draw_rect(20, 326, W - 40, 1, color=_rgb(image, C_LINE), thickness=-1)
                    canvas.draw_string(22, 340, f"车主手机页：http://{local_ip}:8090/app", color=_rgb(image, C_TEXT), scale=0.78)
                    canvas.draw_string(22, 370, f"专业控制台：http://{local_ip}:8090/debug", color=_rgb(image, C_MUTED), scale=0.74)
                    canvas.draw_string(22, 412, f"主唤醒词：「{primary_word}」  ·  音量 {vol_pct}%", color=_rgb(image, C_MUTED), scale=0.74)

                    if now < home_arm_until:
                        _draw_flat_btn(canvas, image, T2_EXIT, "再点确认退出", fill=(68, 20, 22), border=C_RED, text_col=(255, 215, 215), scale=0.78)
                    else:
                        _draw_flat_btn(canvas, image, T2_EXIT, "返回原厂桌面", fill=C_CARD_2, border=C_LINE_HI, text_col=C_TEXT_2, scale=0.78)

            disp.show(canvas)
            time.sleep(0.045)
    finally:
        try:
            disp.close()
        except Exception:
            pass
        if _exit_to_launcher:
            try:
                import shutil
                restore_sh = "/root/starcone/scripts/restore_launcher.sh"
                systemd_run = shutil.which("systemd-run")
                if systemd_run and Path(restore_sh).exists():
                    subprocess.run(
                        [
                            systemd_run,
                            "--no-block",
                            "--collect",
                            "-p",
                            "KillMode=none",
                            f"--unit=starcone-restore-{int(time.time())}",
                            "/bin/bash",
                            restore_sh,
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=3.0,
                        check=False,
                    )
                else:
                    subprocess.run(["pkill", "-f", "[s]tarcone_voice_manager.py"], check=False)
                    subprocess.run(["pkill", "-f", "[s]tarcone_kws_worker.py"], check=False)
                    subprocess.run(["pkill", "-x", "o5-harness-rs"], check=False)
                    subprocess.run(["pkill", "-f", "[s]tarcone_cam_streamer.py"], check=False)
                    subprocess.run(["pkill", "-f", "[f]eeder_camera.py"], check=False)
                    subprocess.run(["pkill", "-f", "[s]tart_car_node.py"], check=False)
                    subprocess.run(["systemctl", "start", "launcher.service"], check=False)
            except Exception as exc:
                print(f"[face_display] restore launcher warn: {exc}", flush=True)


if __name__ == "__main__":
    api = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
    run_native_display(api)
