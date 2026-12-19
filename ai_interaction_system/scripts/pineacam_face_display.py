"""【松果 CAM 2.4 寸全功能中文触屏控制台 + 团子四皮肤交互屏 (640x480)】
配合 `systemctl stop launcher.service` + `./o5-harness-rs --headless --mode video` + `start_car_node.py --harness-companion` 运行：
  1. 主界面（表情副驾屏）：
     - 中央 380x380 渲染成员5四套皮肤（团子/紫金灭霸/抽象奶蛙/永雏塔菲）+ 重力微偏移 + 敲木鱼弹跳 + 底部实时中文反馈条；
     - 左上【点此说话 / 聆听中】：直接操控板载硬件 `ADC MUTE`！默认「点按对讲」硬件静音待机，100% 彻底杜绝展厅/副驾闲聊误触发；
     - 左中【敲木鱼 / 退出木鱼】、左下【换皮肤】；
     - 右上【控制台】、右中【音量+ / 音量-（实时改硬件 DAC 增益，零重启秒生效）】、右下【路障预警 / 解除】。
  2. 全功能中文触屏控制台（3 大页签，手指直接调节全部能力）：
     - 页签 1【声音防误触】：扬声器实时音量条(0-100%)、点按对讲/常开对话切换、极近场/标准/高灵敏 3 档硬件麦克风增益；
     - 页签 2【车载功能】：山体滑坡预警、路面倒树预警、熄火下车清单、Muse 发消息、导航加油站、防困醒醒、4 色氛围灯；
     - 页签 3【皮肤系统】：四皮肤直选卡片、敲木鱼/复原/清警报、本机 IP、一键重连语音、双击退出回松果原厂桌面。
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
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.net_utils import urlopen_smart

SKINS_DIR = ROOT_DIR / "assets" / "skins"
SKIN_ORDER = ("tuanzi", "thanos", "naiwa", "taffy")
SKIN_NAMES_ZH: Dict[str, str] = {
    "tuanzi": "团子",
    "thanos": "紫金灭霸",
    "naiwa": "抽象奶蛙",
    "taffy": "永雏塔菲",
}
SKIN_SHORT_ZH: Dict[str, str] = {
    "tuanzi": "团子",
    "thanos": "灭霸",
    "naiwa": "奶蛙",
    "taffy": "塔菲",
}
SKIN_ACCENTS: Dict[str, Tuple[int, int, int]] = {
    "tuanzi": (0, 210, 255),
    "thanos": (185, 95, 255),
    "naiwa": (255, 212, 0),
    "taffy": (255, 118, 188),
}
STATE_ZH: Dict[str, str] = {
    "idle": "待机",
    "happy": "开心",
    "shy": "害羞",
    "moku": "敲木鱼",
    "obstacle": "路障警报",
    "drowsy": "防困提醒",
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
        return "192.168.43.23"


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


class _HardwareAudioController:
    """直接操控 MaixCAM2 ALSA 声卡硬件（零重启实时调音量、实时硬件麦静音防误触、3 档近场拾音灵敏度）."""

    SENS_PROFILES: Dict[str, Tuple[int, int, str]] = {
        "near": (26, 8, "极近场(展厅)"),
        "mid": (36, 14, "标准(主驾)"),
        "far": (48, 18, "高灵敏(安静)"),
    }

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.volume_pct: int = 80
        self.mic_mode: str = "tap_talk"  # "tap_talk" (防误触默认) | "always_on"
        self.mic_sens: str = "near"      # "near" | "mid" | "far"
        self.mic_muted: bool = True      # tap_talk 默认待机静音，彻底隔绝展厅旁人闲聊
        self.talk_until: float = 0.0
        self.talk_duration_sec: float = 15.0

    def _run_amixer(self, cmds: List[List[str]]) -> None:
        def _worker() -> None:
            for args in cmds:
                try:
                    subprocess.run(
                        ["amixer", "-c", "0", "sset", *args],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    def apply_all(self) -> None:
        with self._lock:
            vol = self.volume_pct
            sens = self.mic_sens
            muted = self.mic_muted
        ana_rx, dig_rx, _ = self.SENS_PROFILES.get(sens, (26, 8, "极近场"))
        tx_dig = int(round(max(0, min(100, vol)) * 0.42))
        cmds: List[List[str]] = [
            ["DAC MUTE", "on" if vol <= 0 else "off"],
            ["TX LEFT ANA GAIN", "49"],
            ["TX RIGHT ANA GAIN", "49"],
            ["TX LEFT DIG GAIN", str(tx_dig)],
            ["TX RIGHT DIG GAIN", str(tx_dig)],
            ["ADC MUTE", "on" if muted else "off"],
            ["RX LEFT ANA GAIN", "0" if muted else str(ana_rx)],
            ["RX RIGHT ANA GAIN", "0" if muted else str(ana_rx)],
            ["RX LEFT DIG GAIN", "0" if muted else str(dig_rx)],
            ["RX RIGHT DIG GAIN", "0" if muted else str(dig_rx)],
        ]
        self._run_amixer(cmds)

    def set_volume(self, pct: int) -> int:
        pct = max(0, min(100, int(pct)))
        with self._lock:
            self.volume_pct = pct
        tx_dig = int(round(pct * 0.42))
        self._run_amixer([
            ["DAC MUTE", "on" if pct <= 0 else "off"],
            ["TX LEFT ANA GAIN", "49"],
            ["TX RIGHT ANA GAIN", "49"],
            ["TX LEFT DIG GAIN", str(tx_dig)],
            ["TX RIGHT DIG GAIN", str(tx_dig)],
        ])
        return pct

    def set_mic_mode(self, mode: str) -> None:
        with self._lock:
            self.mic_mode = mode
            if mode == "always_on":
                self.mic_muted = False
                self.talk_until = 0.0
            else:
                self.mic_muted = True
                self.talk_until = 0.0
        self.apply_all()

    def set_mic_sens(self, sens: str) -> str:
        if sens not in self.SENS_PROFILES:
            return self.mic_sens
        with self._lock:
            self.mic_sens = sens
        self.apply_all()
        return self.SENS_PROFILES[sens][2]

    def toggle_talk(self) -> Tuple[bool, str]:
        """主屏左上按钮：点按对讲模式下打开 15 秒收音（再点立即静音）；常开模式下快速静音/恢复."""
        now = time.monotonic()
        with self._lock:
            if self.mic_mode == "tap_talk":
                if self.mic_muted:
                    self.mic_muted = False
                    self.talk_until = now + self.talk_duration_sec
                    msg = f"麦克风已开启 {int(self.talk_duration_sec)} 秒，请靠近说出指令！"
                else:
                    self.mic_muted = True
                    self.talk_until = 0.0
                    msg = "麦克风已静音待机（防旁边闲聊误触）"
            else:
                self.mic_muted = not self.mic_muted
                self.talk_until = 0.0
                msg = "麦克风已临时静音" if self.mic_muted else "常开对话已恢复（近场拾音）"
            muted_now = self.mic_muted
        self.apply_all()
        return muted_now, msg

    def tick(self, now: float) -> Optional[str]:
        """检查点按对讲倒计时是否结束，结束后自动恢复硬件静音."""
        expired = False
        with self._lock:
            if self.mic_mode == "tap_talk" and (not self.mic_muted) and self.talk_until > 0 and now >= self.talk_until:
                self.mic_muted = True
                self.talk_until = 0.0
                expired = True
        if expired:
            self.apply_all()
            return "本轮收音结束，已自动静音防误触（再点左上角可说话）"
        return None

    def remaining_talk_sec(self, now: float) -> int:
        with self._lock:
            if self.mic_mode == "tap_talk" and (not self.mic_muted) and self.talk_until > now:
                return max(1, int(self.talk_until - now + 0.9))
            return 0


class _StatePoller:
    """后台 5Hz 拉取 StarCone 状态，绝不阻塞 20fps 渲染与触摸循环."""

    def __init__(self, api_base: str) -> None:
        self.api_base = api_base
        self._lock = threading.Lock()
        self.ui_state: dict = {
            "state": "IDLE",
            "active_skin": "tuanzi",
            "tuanzi_state": "idle",
            "subtitle_ai": "点左上角「点此说话」发语音，或点右上角「控制台」调功能",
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
                                if ui.get("active_hazard"):
                                    self.ui_state["active_hazard"] = ui["active_hazard"]
                                    self.ui_state["tuanzi_state"] = ui.get("tuanzi_state", "obstacle")
                                if int(ui.get("moku_count", 0)) > int(self.ui_state.get("moku_count", 0)):
                                    self.ui_state["moku_count"] = int(ui["moku_count"])
            except Exception:
                pass
            time.sleep(0.2)

    def patch_optimistic(self, hold_sec: float = 0.65, **updates: object) -> None:
        with self._lock:
            self.ui_state.update(updates)
            self._optimistic_until = time.monotonic() + hold_sec

    def get(self) -> dict:
        with self._lock:
            return dict(self.ui_state)


def _in_rect(x: int, y: int, rect: Tuple[int, int, int, int]) -> bool:
    rx, ry, rw, rh = rect
    return rx <= x <= (rx + rw) and ry <= y <= (ry + rh)


def _draw_centered(
    canvas,
    image_mod,
    rect: Tuple[int, int, int, int],
    text: str,
    rgb: Tuple[int, int, int],
    scale: float = 1.0,
    y_offset: int = 0,
) -> None:
    rx, ry, rw, rh = rect
    sz = image_mod.string_size(text, scale=scale)
    tw, th = sz.width(), sz.height()
    tx = rx + max(4, (rw - tw) // 2)
    ty = ry + max(2, (rh - th) // 2) + y_offset
    canvas.draw_string(tx, ty, text, color=image_mod.Color.from_rgb(*rgb), scale=scale)


def _draw_btn(
    canvas,
    image_mod,
    rect: Tuple[int, int, int, int],
    title: str,
    sub: str,
    border_rgb: Tuple[int, int, int],
    fill_rgb: Tuple[int, int, int],
    title_rgb: Tuple[int, int, int] = (240, 248, 255),
    sub_rgb: Optional[Tuple[int, int, int]] = None,
    title_scale: float = 0.95,
    sub_scale: float = 0.78,
    thickness: int = 2,
) -> None:
    rx, ry, rw, rh = rect
    canvas.draw_rect(rx, ry, rw, rh, color=image_mod.Color.from_rgb(*fill_rgb), thickness=-1)
    canvas.draw_rect(rx, ry, rw, rh, color=image_mod.Color.from_rgb(*border_rgb), thickness=thickness)
    if sub:
        _draw_centered(canvas, image_mod, rect, title, title_rgb, scale=title_scale, y_offset=-12)
        _draw_centered(canvas, image_mod, rect, sub, sub_rgb or border_rgb, scale=sub_scale, y_offset=14)
    else:
        _draw_centered(canvas, image_mod, rect, title, title_rgb, scale=title_scale)


def _wrap_zh(text: str, max_chars: int = 27) -> Tuple[str, str]:
    clean = " ".join(str(text or "").strip().split())
    if len(clean) <= max_chars:
        return clean, ""
    line1 = clean[:max_chars]
    rem = clean[max_chars:]
    if len(rem) > max_chars:
        rem = rem[: max_chars - 1] + "…"
    return line1, rem


def run_native_display(api_base: str = "http://127.0.0.1:8080") -> None:
    global _running, _exit_to_launcher
    try:
        from maix import app, display, image, touchscreen  # type: ignore
    except ImportError:
        print("[ERROR] 当前非松果 CAM (MaixPy) 环境。电脑端请访问 http://192.168.43.23:8090/tuanzi")
        sys.exit(1)

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    # 加载原生中文思源黑体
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
    hw_audio = _HardwareAudioController()
    hw_audio.apply_all()
    local_ip = _get_local_ip()
    print(
        f"[OK] 松果 CAM 2.4寸中文触屏控制台已点亮 ({W}x{H}, zh={zh_loaded}, ip={local_ip})",
        flush=True,
    )

    # ===== 主界面热区定义 (左侧 3 键 / 右侧 4 键 / 中央 380x380 表情 / 底部字幕栏) =====
    H_BTN_MIC = (8, 12, 110, 114)
    H_BTN_MOKU = (8, 138, 110, 114)
    H_BTN_SKIN = (8, 264, 110, 114)

    H_BTN_PANEL = (W - 118, 12, 110, 102)
    H_BTN_VOL_UP = (W - 118, 124, 110, 74)
    H_BTN_VOL_DN = (W - 118, 206, 110, 74)
    H_BTN_ALERT = (W - 118, 290, 110, 88)
    H_FACE_RECT = (126, 8, 388, 382)

    # ===== 控制台顶部导航热区 =====
    P_BTN_BACK = (8, 8, 108, 56)
    P_TAB_0 = (124, 8, 166, 56)  # 声音防误触
    P_TAB_1 = (298, 8, 164, 56)  # 车载功能
    P_TAB_2 = (470, 8, 162, 56)  # 皮肤系统

    # Tab 0: 声音与防误触
    T0_VOL_DN = (14, 116, 92, 66)
    T0_VOL_BAR = (116, 116, 408, 66)
    T0_VOL_UP = (534, 116, 92, 66)
    T0_MODE_TAP = (14, 218, 300, 96)
    T0_MODE_OPEN = (326, 218, 300, 96)
    T0_SENS_NEAR = (14, 354, 196, 94)
    T0_SENS_MID = (222, 354, 196, 94)
    T0_SENS_FAR = (430, 354, 196, 94)

    # Tab 1: 车载核心功能 (2x3 宫格 + 4 色氛围灯)
    T1_LANDSLIDE = (14, 82, 196, 102)
    T1_TREE = (222, 82, 196, 102)
    T1_PARKING = (430, 82, 196, 102)
    T1_MUSE = (14, 196, 196, 102)
    T1_NAV = (222, 196, 196, 102)
    T1_DROWSY = (430, 196, 196, 102)
    T1_L_ORANGE = (14, 314, 146, 68)
    T1_L_BLUE = (169, 314, 146, 68)
    T1_L_MINT = (324, 314, 146, 68)
    T1_L_OFF = (479, 314, 147, 68)

    # Tab 2: 皮肤与系统
    T2_SKINS = [
        ("tuanzi", (14, 82, 146, 104)),
        ("thanos", (169, 82, 146, 104)),
        ("naiwa", (324, 82, 146, 104)),
        ("taffy", (479, 82, 147, 104)),
    ]
    T2_MOKU = (14, 202, 196, 84)
    T2_NORMAL = (222, 202, 196, 84)
    T2_CLEAR = (430, 202, 196, 84)
    T2_RECONNECT_O5 = (352, 306, 274, 72)
    T2_EXIT_HOME = (352, 390, 274, 72)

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
                loaded = loaded.resize(376, 376)
                sprite_cache[key] = loaded
            except Exception as exc:
                print(f"[WARN] 加载素材失败 {key}: {exc}", flush=True)
                return None
        return sprite_cache[key]

    view_mode = "home"  # "home" | "panel"
    active_tab = 0      # 0: 声音防误触 | 1: 车载功能 | 2: 皮肤系统

    was_pressed = False
    last_tap_mono = 0.0
    last_seen_moku = 0
    knock_anim_until = 0.0
    pat_anim_until = 0.0
    ripple_pos: Optional[Tuple[int, int]] = None
    ripple_until = 0.0
    home_arm_until = 0.0
    status_banner = "展厅防误触待机中：点左上「点此说话」发语音，或点「控制台」调功能"
    status_color = (140, 220, 255)
    status_override_until = time.monotonic() + 8.0
    reapply_audio_at = time.monotonic() + 2.5

    def set_banner(msg: str, rgb: Tuple[int, int, int] = (140, 220, 255), dur: float = 4.5) -> None:
        nonlocal status_banner, status_color, status_override_until
        status_banner = msg
        status_color = rgb
        status_override_until = time.monotonic() + dur

    def _restart_o5_async() -> None:
        def _worker() -> None:
            try:
                subprocess.Popen(
                    ["bash", "/root/starcone/scripts/run_tuanzi_on_board.sh"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except Exception as exc:
                set_banner(f"重连语音失败: {exc}", (255, 110, 90), 4.0)

        threading.Thread(target=_worker, daemon=True).start()

    try:
        while _running and not app.need_exit():
            now = time.monotonic()

            # 启动后 2.5 秒再巩固一次硬件静音/音量，避免被 O5 启动初始化覆盖
            if reapply_audio_at > 0 and now >= reapply_audio_at:
                reapply_audio_at = 0.0
                hw_audio.apply_all()

            expired_msg = hw_audio.tick(now)
            if expired_msg:
                set_banner(expired_msg, (145, 200, 245), 3.5)

            ui = poller.get()
            skin = str(ui.get("active_skin", "tuanzi"))
            t_state = str(ui.get("tuanzi_state", "idle"))
            hazard = ui.get("active_hazard")
            pending = ui.get("pending_muse")
            imu = ui.get("imu_physics") or {}
            moku_count = int(ui.get("moku_count", 0))
            subtitle_ai = str(ui.get("subtitle_ai", "")).strip()

            if moku_count > last_seen_moku:
                last_seen_moku = moku_count
                knock_anim_until = now + 0.34
                set_banner(f"咚——功德 +1！（累计 {moku_count} 次 · 点脸可继续连敲）", (255, 215, 70), 3.5)

            # 触摸屏读取（上升沿 + 0.16s 防抖）
            tx, ty, pressed = ts.read()
            is_new_tap = bool(pressed) and (not was_pressed) and ((now - last_tap_mono) >= 0.16)
            was_pressed = bool(pressed)

            if is_new_tap:
                last_tap_mono = now
                ripple_pos = (int(tx), int(ty))
                ripple_until = now + 0.25
                print(f"[touch] view={view_mode} tab={active_tab} ({tx},{ty})", flush=True)

                if view_mode == "home":
                    if _in_rect(tx, ty, H_BTN_PANEL):
                        view_mode = "panel"
                    elif _in_rect(tx, ty, H_BTN_MIC):
                        muted_now, msg = hw_audio.toggle_talk()
                        set_banner(msg, (145, 195, 235) if muted_now else (75, 245, 155), 5.0)
                    elif _in_rect(tx, ty, H_BTN_MOKU):
                        if t_state == "moku":
                            poller.patch_optimistic(tuanzi_state="happy")
                            _post_json_async(api_base, "/api/v1/moku/exit", {"synthesize_audio": False})
                            set_banner("已退出敲木鱼模式，恢复正常陪伴", (130, 215, 255), 3.0)
                        else:
                            nxt_cnt = moku_count + 1
                            last_seen_moku = nxt_cnt
                            knock_anim_until = now + 0.34
                            poller.patch_optimistic(tuanzi_state="moku", moku_count=nxt_cnt)
                            _post_json_async(api_base, "/api/v1/moku", {"synthesize_audio": False})
                            set_banner(f"木鱼模式已开启！功德 +{nxt_cnt}，点脸连敲", (255, 215, 70), 4.0)
                    elif _in_rect(tx, ty, H_BTN_SKIN):
                        nxt_s = SKIN_ORDER[(SKIN_ORDER.index(skin) + 1) % len(SKIN_ORDER)] if skin in SKIN_ORDER else "tuanzi"
                        poller.patch_optimistic(active_skin=nxt_s, tuanzi_state="happy")
                        _post_json_async(api_base, "/api/v1/skin", {"skin": nxt_s, "synthesize_audio": False})
                        set_banner(f"已切换皮肤：{SKIN_NAMES_ZH.get(nxt_s, nxt_s)}", SKIN_ACCENTS.get(nxt_s, (0, 210, 255)), 3.0)
                    elif _in_rect(tx, ty, H_BTN_VOL_UP):
                        v = hw_audio.set_volume(hw_audio.volume_pct + 10)
                        set_banner(f"扬声器音量已调大至 {v}%（实时生效）", (110, 235, 175), 2.8)
                    elif _in_rect(tx, ty, H_BTN_VOL_DN):
                        v = hw_audio.set_volume(hw_audio.volume_pct - 10)
                        set_banner(f"扬声器音量已调小至 {v}%（实时生效）", (140, 200, 245), 2.8)
                    elif _in_rect(tx, ty, H_BTN_ALERT):
                        if hazard:
                            poller.patch_optimistic(active_hazard=None, tuanzi_state="idle")
                            _post_json_async(api_base, "/api/v1/hazard/clear", {})
                            set_banner("前方路障警报已解除，恢复安全巡航", (85, 240, 160), 3.0)
                        else:
                            poller.patch_optimistic(active_hazard={"hazard": "landslide"}, tuanzi_state="obstacle", hold_sec=0.9)
                            _post_json_async(
                                api_base,
                                "/api/v1/hazard/scan",
                                {"simulated_hazard": "landslide", "synthesize_audio": False},
                            )
                            set_banner("高危预警：前方弯道山体滑坡！请立刻减速", (255, 100, 65), 5.0)
                    elif _in_rect(tx, ty, H_FACE_RECT):
                        if pending:
                            poller.patch_optimistic(pending_muse=None, tuanzi_state="happy")
                            _post_json_async(
                                api_base,
                                "/api/v1/muse/approve",
                                {"method": "screen_tap", "synthesize_audio": False},
                                on_done=lambda d: set_banner(
                                    d.get("ui_state", {}).get("subtitle_ai", "Muse 任务已授权执行！"),
                                    (80, 245, 165),
                                    5.0,
                                ),
                            )
                            set_banner("正在执行已授权的 Muse 个人代办...", (80, 245, 165), 3.0)
                        elif hazard:
                            set_banner("障碍警报最高优先级锁定！请点右下「解除警报」", (255, 190, 50), 2.5)
                        elif t_state == "moku":
                            nxt_cnt = moku_count + 1
                            last_seen_moku = nxt_cnt
                            knock_anim_until = now + 0.34
                            poller.patch_optimistic(tuanzi_state="moku", moku_count=nxt_cnt)
                            _post_json_async(api_base, "/api/v1/moku", {"synthesize_audio": False})
                            set_banner(f"咚——功德 +1！（累计 {nxt_cnt} 次）", (255, 215, 70), 3.0)
                        else:
                            pat_anim_until = now + 0.45
                            poller.patch_optimistic(tuanzi_state="shy", hold_sec=0.8)
                            _post_json_async(
                                api_base,
                                "/api/v1/sensor/event",
                                {"type": "event", "event": "touch", "data": {"pressed": True}, "synthesize_audio": False},
                            )
                            set_banner("摸摸头触发害羞表情~ 堵车也要好心情！", (255, 145, 205), 3.0)

                else:
                    # ===== 控制台触控分发 =====
                    if _in_rect(tx, ty, P_BTN_BACK):
                        view_mode = "home"
                    elif _in_rect(tx, ty, P_TAB_0):
                        active_tab = 0
                    elif _in_rect(tx, ty, P_TAB_1):
                        active_tab = 1
                    elif _in_rect(tx, ty, P_TAB_2):
                        active_tab = 2

                    elif active_tab == 0:
                        if _in_rect(tx, ty, T0_VOL_DN):
                            v = hw_audio.set_volume(hw_audio.volume_pct - 10)
                            set_banner(f"扬声器音量：{v}%", (130, 215, 255), 3.0)
                        elif _in_rect(tx, ty, T0_VOL_UP):
                            v = hw_audio.set_volume(hw_audio.volume_pct + 10)
                            set_banner(f"扬声器音量：{v}%", (110, 240, 175), 3.0)
                        elif _in_rect(tx, ty, T0_VOL_BAR):
                            bx, _, bw, _ = T0_VOL_BAR
                            ratio = max(0.0, min(1.0, (tx - bx) / float(bw)))
                            v = hw_audio.set_volume(int(round(ratio * 10)) * 10)
                            set_banner(f"扬声器音量已直调至 {v}%", (110, 240, 175), 3.0)
                        elif _in_rect(tx, ty, T0_MODE_TAP):
                            hw_audio.set_mic_mode("tap_talk")
                            set_banner("已切为「点按对讲」：平时硬件静音，彻底防闲聊误触！", (80, 235, 165), 4.0)
                        elif _in_rect(tx, ty, T0_MODE_OPEN):
                            hw_audio.set_mic_mode("always_on")
                            set_banner("已切为「常开对话」：建议搭配下方极近场档位", (255, 200, 70), 4.0)
                        elif _in_rect(tx, ty, T0_SENS_NEAR):
                            lbl = hw_audio.set_mic_sens("near")
                            set_banner(f"麦克风灵敏度已切为：{lbl}", (90, 235, 175), 3.5)
                        elif _in_rect(tx, ty, T0_SENS_MID):
                            lbl = hw_audio.set_mic_sens("mid")
                            set_banner(f"麦克风灵敏度已切为：{lbl}", (130, 215, 255), 3.5)
                        elif _in_rect(tx, ty, T0_SENS_FAR):
                            lbl = hw_audio.set_mic_sens("far")
                            set_banner(f"麦克风灵敏度已切为：{lbl}", (255, 200, 80), 3.5)

                    elif active_tab == 1:
                        if _in_rect(tx, ty, T1_LANDSLIDE):
                            poller.patch_optimistic(active_hazard={"hazard": "landslide"}, tuanzi_state="obstacle", hold_sec=1.0)
                            _post_json_async(api_base, "/api/v1/hazard/scan", {"simulated_hazard": "landslide", "synthesize_audio": False})
                            set_banner("已触发远距山体滑坡高危预警！", (255, 95, 65), 5.0)
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_TREE):
                            poller.patch_optimistic(active_hazard={"hazard": "fallen_tree"}, tuanzi_state="obstacle", hold_sec=1.0)
                            _post_json_async(api_base, "/api/v1/hazard/scan", {"simulated_hazard": "fallen_tree", "synthesize_audio": False})
                            set_banner("已触发前方路面倒树高危预警！", (255, 140, 50), 5.0)
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_PARKING):
                            _post_json_async(
                                api_base,
                                "/api/v1/parking/engine_off",
                                {"trigger": "touch_panel", "synthesize_audio": False},
                                on_done=lambda d: set_banner(
                                    d.get("parking_reminder", {}).get("speech", "已触发熄火下车防遗忘清单！"),
                                    (255, 215, 80),
                                    7.0,
                                ),
                            )
                            set_banner("正在生成下车防遗忘清单...", (255, 215, 80), 3.0)
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_MUSE):
                            _post_json_async(
                                api_base,
                                "/api/v1/interact/text",
                                {"text": "帮我给家人发个消息说前方路况良好正在回家", "synthesize_audio": False},
                                on_done=lambda d: set_banner(
                                    d.get("ui_state", {}).get("subtitle_ai", "Muse 消息已起草，请点屏幕中央授权发送！"),
                                    (0, 225, 255),
                                    7.0,
                                ),
                            )
                            set_banner("Muse 正在起草消息，返回主屏点脸一键授权！", (0, 225, 255), 4.0)
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_NAV):
                            _post_json_async(
                                api_base,
                                "/api/v1/harness/tool/check_vehicle_and_nav",
                                {"query_fuel": True},
                                on_done=lambda d: set_banner(
                                    d.get("spoken_reply", "已查询最近服务区与加油站"),
                                    (85, 240, 175),
                                    7.0,
                                ),
                            )
                            set_banner("正在查询沿途最近加油站与服务区...", (85, 240, 175), 3.0)
                        elif _in_rect(tx, ty, T1_DROWSY):
                            poller.patch_optimistic(tuanzi_state="drowsy", hold_sec=1.0)
                            _post_json_async(api_base, "/api/v1/drowsy", {"synthesize_audio": False})
                            set_banner("别打瞌睡啦！已开启冰蓝提神灯与防困提醒", (0, 230, 255), 5.0)
                            view_mode = "home"
                        elif _in_rect(tx, ty, T1_L_ORANGE):
                            _post_json_async(api_base, "/api/v1/harness/tool/control_cabin_light", {"mode": "breathe", "color": "落日橙", "brightness": 72})
                            set_banner("氛围灯已切换：落日橙呼吸灯", (255, 145, 65), 3.5)
                        elif _in_rect(tx, ty, T1_L_BLUE):
                            _post_json_async(api_base, "/api/v1/harness/tool/control_cabin_light", {"mode": "solid", "color": "冰蓝", "brightness": 82})
                            set_banner("氛围灯已切换：冰蓝提神灯", (70, 220, 255), 3.5)
                        elif _in_rect(tx, ty, T1_L_MINT):
                            _post_json_async(api_base, "/api/v1/harness/tool/control_cabin_light", {"mode": "breathe", "color": "薄荷绿", "brightness": 65})
                            set_banner("氛围灯已切换：薄荷绿护眼灯", (85, 240, 175), 3.5)
                        elif _in_rect(tx, ty, T1_L_OFF):
                            _post_json_async(api_base, "/api/v1/harness/tool/control_cabin_light", {"mode": "off", "brightness": 0})
                            set_banner("氛围灯已关闭", (160, 175, 195), 3.0)

                    elif active_tab == 2:
                        matched_skin = False
                        for sid, rect in T2_SKINS:
                            if _in_rect(tx, ty, rect):
                                matched_skin = True
                                poller.patch_optimistic(active_skin=sid, tuanzi_state="happy")
                                _post_json_async(api_base, "/api/v1/skin", {"skin": sid, "synthesize_audio": False})
                                set_banner(f"已切换皮肤：{SKIN_NAMES_ZH[sid]}", SKIN_ACCENTS[sid], 3.5)
                                view_mode = "home"
                                break
                        if not matched_skin:
                            if _in_rect(tx, ty, T2_MOKU):
                                nxt_cnt = moku_count + 1
                                last_seen_moku = nxt_cnt
                                knock_anim_until = now + 0.34
                                poller.patch_optimistic(tuanzi_state="moku", moku_count=nxt_cnt)
                                _post_json_async(api_base, "/api/v1/moku", {"synthesize_audio": False})
                                set_banner(f"进入木鱼模式！功德 +{nxt_cnt}", (255, 215, 70), 3.5)
                                view_mode = "home"
                            elif _in_rect(tx, ty, T2_NORMAL):
                                poller.patch_optimistic(tuanzi_state="idle", active_hazard=None)
                                _post_json_async(api_base, "/api/v1/moku/exit", {"synthesize_audio": False})
                                _post_json_async(api_base, "/api/v1/hazard/clear", {})
                                set_banner("已恢复正常陪伴待机状态", (130, 215, 255), 3.0)
                                view_mode = "home"
                            elif _in_rect(tx, ty, T2_CLEAR):
                                poller.patch_optimistic(active_hazard=None, tuanzi_state="idle")
                                _post_json_async(api_base, "/api/v1/hazard/clear", {})
                                set_banner("已清空所有路障警报", (90, 240, 165), 3.0)
                            elif _in_rect(tx, ty, T2_RECONNECT_O5):
                                set_banner("正在重连 MiniCPM-o 5 实时语音通道...", (255, 200, 70), 5.0)
                                _restart_o5_async()
                            elif _in_rect(tx, ty, T2_EXIT_HOME):
                                if now < home_arm_until:
                                    _exit_to_launcher = True
                                    _running = False
                                    break
                                else:
                                    home_arm_until = now + 2.5
                                    set_banner("再点一次「退出回松果桌面」确认退出", (255, 160, 50), 2.5)

            # ======================== 开始绘制 640x480 画面 ========================
            canvas = image.Image(W, H, image.Format.FMT_RGB888)

            if view_mode == "home":
                canvas.draw_rect(0, 0, W, H, color=image.Color.from_rgb(0, 0, 0), thickness=-1)

                dx = int(max(-1.0, min(1.0, float(imu.get("eye_x", 0.0)))) * 16)
                dy = int(max(-1.0, min(1.0, float(imu.get("eye_y", 0.0)))) * 12)

                knock_active = now < knock_anim_until
                if knock_active:
                    prog = (knock_anim_until - now) / 0.34
                    dy += int(15 * prog)

                sprite = get_cached_sprite(skin, t_state)
                if sprite is not None:
                    sx = (W - sprite.width()) // 2 + dx
                    sy = 10 + dy
                    canvas.draw_image(sx, sy, sprite)

                if knock_active:
                    prog = (knock_anim_until - now) / 0.34
                    gold = image.Color.from_rgb(255, 212, 60)
                    canvas.draw_circle(W // 2, 198, int(176 + (1.0 - prog) * 26), color=gold, thickness=4)
                    _draw_centered(canvas, image, (180, max(6, int(36 - (1.0 - prog) * 24)), 280, 32), "功德 +1", (255, 224, 70), scale=1.25)

                if now < pat_anim_until:
                    canvas.draw_circle(W // 2, 198, 186, color=image.Color.from_rgb(255, 130, 195), thickness=3)

                # 左侧按钮 1：核心防误触麦克风按键
                rem_sec = hw_audio.remaining_talk_sec(now)
                if not hw_audio.mic_muted:
                    pulse = (55, 245, 150) if int(now * 3) % 2 == 0 else (35, 195, 120)
                    sub_txt = f"剩余 {rem_sec}秒" if hw_audio.mic_mode == "tap_talk" else "常开收音"
                    _draw_btn(canvas, image, H_BTN_MIC, "聆听中", sub_txt, pulse, (12, 52, 32), title_rgb=(220, 255, 235), thickness=3)
                else:
                    sub_txt = "防误触静音" if hw_audio.mic_mode == "tap_talk" else "已静音"
                    _draw_btn(canvas, image, H_BTN_MIC, "点此说话", sub_txt, (100, 170, 235), (14, 24, 40))

                # 左侧按钮 2：木鱼
                if t_state == "moku":
                    _draw_btn(canvas, image, H_BTN_MOKU, "退出木鱼", f"功德 +{moku_count}", (255, 210, 60), (52, 38, 8))
                else:
                    sub_m = f"功德 +{moku_count}" if moku_count > 0 else "解压模式"
                    _draw_btn(canvas, image, H_BTN_MOKU, "敲木鱼", sub_m, (210, 175, 80), (26, 22, 12))

                # 左侧按钮 3：换皮肤
                accent = SKIN_ACCENTS.get(skin, (0, 210, 255))
                _draw_btn(canvas, image, H_BTN_SKIN, "换皮肤", SKIN_SHORT_ZH.get(skin, skin), accent, (18, 22, 34))

                # 右侧按钮 1：控制台（高亮醒目）
                _draw_btn(canvas, image, H_BTN_PANEL, "控制台", "全部设置", (0, 225, 210), (10, 44, 52), title_rgb=(235, 255, 255), thickness=3)

                # 右侧按钮 2 & 3：音量+ / 音量-（零重启实时硬件调音！）
                _draw_btn(canvas, image, H_BTN_VOL_UP, "音量 +", f"当前 {hw_audio.volume_pct}%", (95, 215, 165), (12, 32, 26), title_scale=0.92, sub_scale=0.72)
                _draw_btn(canvas, image, H_BTN_VOL_DN, "音量 -", "实时调节", (120, 175, 220), (14, 24, 38), title_scale=0.92, sub_scale=0.72)

                # 右侧按钮 4：路障预警 / 解除
                if hazard:
                    _draw_btn(canvas, image, H_BTN_ALERT, "解除警报", "恢复巡航", (255, 85, 65), (62, 14, 12), thickness=3)
                else:
                    _draw_btn(canvas, image, H_BTN_ALERT, "路障预警", "点击演练", (255, 165, 50), (38, 22, 8))

                # 高危路障红黄爆闪框 / Muse 确认框
                if hazard:
                    bcol = image.Color.from_rgb(255, 195, 0) if int(now * 6) % 2 == 0 else image.Color.from_rgb(255, 32, 16)
                    canvas.draw_rect(126, 6, 388, 384, color=bcol, thickness=6)
                    _draw_centered(canvas, image, (132, 12, 376, 34), f"高危路障：{str(hazard.get('label_zh') or hazard.get('hazard', '预警'))}", (255, 230, 80), scale=1.0)
                elif pending:
                    bcol = image.Color.from_rgb(0, 230, 255)
                    canvas.draw_rect(126, 6, 388, 384, color=bcol, thickness=5)
                    pmsg = "点屏幕中央授权执行 Muse" if pending.get("status") == "awaiting_approval" else "驾驶高负荷 · 暂缓打扰"
                    _draw_centered(canvas, image, (132, 12, 376, 34), pmsg, (140, 245, 255), scale=0.92)

                # 底部实时中文状态与字幕栏 (x=8..632, y=396..472)
                bar_col = (255, 90, 60) if hazard else (status_color if now < status_override_until else accent)
                canvas.draw_rect(8, 396, W - 16, 76, color=image.Color.from_rgb(14, 22, 34), thickness=-1)
                canvas.draw_rect(8, 396, 6, 76, color=image.Color.from_rgb(*bar_col), thickness=-1)
                canvas.draw_rect(8, 396, W - 16, 76, color=image.Color.from_rgb(42, 62, 88), thickness=1)

                display_msg = status_banner if now < status_override_until else (subtitle_ai or f"{SKIN_NAMES_ZH.get(skin, skin)} · {STATE_ZH.get(t_state, t_state)}")
                l1, l2 = _wrap_zh(display_msg, max_chars=28)
                if l2:
                    canvas.draw_string(24, 404, l1, color=image.Color.from_rgb(235, 246, 255), scale=0.88)
                    canvas.draw_string(24, 436, l2, color=image.Color.from_rgb(*bar_col), scale=0.84)
                else:
                    canvas.draw_string(24, 420, l1, color=image.Color.from_rgb(235, 246, 255), scale=0.92)

            else:
                # ======================== 全功能中文触屏控制台 ========================
                canvas.draw_rect(0, 0, W, H, color=image.Color.from_rgb(10, 16, 28), thickness=-1)

                # 顶部导航栏
                _draw_btn(canvas, image, P_BTN_BACK, "← 返回", "", (120, 160, 210), (20, 32, 50), title_scale=0.92)
                for idx, (rect, label) in enumerate([(P_TAB_0, "声音防误触"), (P_TAB_1, "车载功能"), (P_TAB_2, "皮肤系统")]):
                    is_sel = active_tab == idx
                    _draw_btn(
                        canvas,
                        image,
                        rect,
                        label,
                        "",
                        (0, 225, 210) if is_sel else (55, 78, 108),
                        (16, 58, 66) if is_sel else (18, 28, 44),
                        title_rgb=(240, 255, 255) if is_sel else (165, 190, 215),
                        title_scale=0.92,
                        thickness=3 if is_sel else 1,
                    )

                if active_tab == 0:
                    # 1. 扬声器音量控制条
                    canvas.draw_string(16, 80, f"扬声器硬件音量：{hw_audio.volume_pct}%（点按或直接拖点进度条，实时生效）", color=image.Color.from_rgb(185, 225, 250), scale=0.84)
                    _draw_btn(canvas, image, T0_VOL_DN, "- 10%", "", (115, 175, 225), (18, 30, 48), title_scale=0.95)
                    _draw_btn(canvas, image, T0_VOL_UP, "+ 10%", "", (85, 230, 170), (14, 44, 34), title_scale=0.95)
                    bx, by, bw, bh = T0_VOL_BAR
                    canvas.draw_rect(bx, by, bw, bh, color=image.Color.from_rgb(20, 32, 50), thickness=-1)
                    fill_w = int(bw * (hw_audio.volume_pct / 100.0))
                    if fill_w > 4:
                        canvas.draw_rect(bx + 2, by + 2, fill_w - 4, bh - 4, color=image.Color.from_rgb(24, 155, 130), thickness=-1)
                    canvas.draw_rect(bx, by, bw, bh, color=image.Color.from_rgb(70, 190, 200), thickness=2)
                    _draw_centered(canvas, image, T0_VOL_BAR, f"音量 {hw_audio.volume_pct}%", (245, 252, 255), scale=1.05)

                    # 2. 语音防误触模式
                    canvas.draw_string(16, 188, "语音防旁人闲聊误触模式：", color=image.Color.from_rgb(185, 225, 250), scale=0.84)
                    is_tap = hw_audio.mic_mode == "tap_talk"
                    _draw_btn(
                        canvas, image, T0_MODE_TAP,
                        "点按对讲（展厅推荐）",
                        "平时硬件静音 · 0误触发",
                        (65, 235, 160) if is_tap else (65, 88, 118),
                        (14, 52, 36) if is_tap else (18, 28, 44),
                        thickness=3 if is_tap else 1,
                    )
                    _draw_btn(
                        canvas, image, T0_MODE_OPEN,
                        "常开对话（安静车内）",
                        "麦克风常开 · 配合近场档",
                        (255, 195, 65) if not is_tap else (65, 88, 118),
                        (48, 36, 12) if not is_tap else (18, 28, 44),
                        thickness=3 if not is_tap else 1,
                    )

                    # 3. 麦克风近场拾音灵敏度
                    canvas.draw_string(16, 324, "麦克风硬件拾音距离（降低可过滤远处说话声）：", color=image.Color.from_rgb(185, 225, 250), scale=0.84)
                    for key, rect, title, sub in [
                        ("near", T0_SENS_NEAR, "极近场 (展厅)", "仅收 25cm 嘴边"),
                        ("mid", T0_SENS_MID, "标准 (主驾)", "收音 50cm 左右"),
                        ("far", T0_SENS_FAR, "高灵敏 (安静)", "全车远场收音"),
                    ]:
                        sel = hw_audio.mic_sens == key
                        _draw_btn(
                            canvas, image, rect, title, sub,
                            (0, 220, 255) if sel else (65, 88, 118),
                            (14, 48, 66) if sel else (18, 28, 44),
                            title_scale=0.88, sub_scale=0.74,
                            thickness=3 if sel else 1,
                        )

                elif active_tab == 1:
                    _draw_btn(canvas, image, T1_LANDSLIDE, "山体滑坡预警", "红黄爆闪 + 播报", (255, 95, 65), (52, 16, 14), title_scale=0.92, sub_scale=0.74)
                    _draw_btn(canvas, image, T1_TREE, "路面倒树预警", "远距非标路障", (255, 150, 50), (48, 26, 10), title_scale=0.92, sub_scale=0.74)
                    _draw_btn(canvas, image, T1_PARKING, "熄火下车清单", "防遗忘 + 待办码", (255, 212, 70), (46, 36, 10), title_scale=0.92, sub_scale=0.74)
                    _draw_btn(canvas, image, T1_MUSE, "Muse 发消息", "起草后点脸授权", (0, 220, 255), (12, 42, 58), title_scale=0.92, sub_scale=0.74)
                    _draw_btn(canvas, image, T1_NAV, "导航与加油站", "查沿途服务区", (80, 235, 165), (12, 44, 34), title_scale=0.92, sub_scale=0.74)
                    _draw_btn(canvas, image, T1_DROWSY, "长途防困醒醒", "冰蓝闪灯提神", (110, 195, 255), (16, 34, 58), title_scale=0.92, sub_scale=0.74)

                    _draw_btn(canvas, image, T1_L_ORANGE, "落日橙灯", "", (255, 130, 55), (46, 22, 10), title_scale=0.88)
                    _draw_btn(canvas, image, T1_L_BLUE, "冰蓝提神", "", (65, 215, 255), (12, 36, 52), title_scale=0.88)
                    _draw_btn(canvas, image, T1_L_MINT, "薄荷护眼", "", (80, 235, 170), (12, 40, 32), title_scale=0.88)
                    _draw_btn(canvas, image, T1_L_OFF, "关闭氛围灯", "", (130, 145, 165), (22, 26, 34), title_scale=0.88)

                    canvas.draw_rect(14, 396, W - 28, 72, color=image.Color.from_rgb(16, 26, 40), thickness=-1)
                    canvas.draw_rect(14, 396, W - 28, 72, color=image.Color.from_rgb(55, 85, 120), thickness=1)
                    l1, l2 = _wrap_zh(status_banner, max_chars=28)
                    canvas.draw_string(26, 406 if l2 else 420, l1, color=image.Color.from_rgb(*status_color), scale=0.86)
                    if l2:
                        canvas.draw_string(26, 436, l2, color=image.Color.from_rgb(225, 238, 250), scale=0.82)

                elif active_tab == 2:
                    for sid, rect in T2_SKINS:
                        is_cur = skin == sid
                        ac = SKIN_ACCENTS[sid]
                        _draw_btn(
                            canvas, image, rect,
                            SKIN_NAMES_ZH[sid],
                            "当前使用" if is_cur else "点击切换",
                            ac if is_cur else (70, 92, 122),
                            (28, 36, 54) if is_cur else (18, 26, 40),
                            title_scale=0.90, sub_scale=0.74,
                            thickness=3 if is_cur else 1,
                        )

                    _draw_btn(canvas, image, T2_MOKU, "进入敲木鱼", f"当前功德 +{moku_count}", (255, 210, 65), (46, 36, 10), title_scale=0.90, sub_scale=0.74)
                    _draw_btn(canvas, image, T2_NORMAL, "恢复正常态", "退出木鱼/警报", (105, 200, 245), (16, 34, 52), title_scale=0.90, sub_scale=0.74)
                    _draw_btn(canvas, image, T2_CLEAR, "清除警报", "解除路障锁定", (90, 235, 165), (14, 42, 32), title_scale=0.90, sub_scale=0.74)

                    # 左侧系统信息卡
                    canvas.draw_rect(14, 306, 326, 156, color=image.Color.from_rgb(16, 26, 40), thickness=-1)
                    canvas.draw_rect(14, 306, 326, 156, color=image.Color.from_rgb(55, 85, 118), thickness=1)
                    canvas.draw_string(26, 318, "星果燃油车 AI 副驾", color=image.Color.from_rgb(0, 225, 210), scale=0.92)
                    canvas.draw_string(26, 352, f"大屏: {local_ip}:8090/tuanzi", color=image.Color.from_rgb(215, 232, 248), scale=0.74)
                    canvas.draw_string(26, 382, f"设置: {local_ip}:8090/settings", color=image.Color.from_rgb(215, 232, 248), scale=0.74)
                    mode_zh = "点按对讲(防误触)" if hw_audio.mic_mode == "tap_talk" else "常开近场"
                    canvas.draw_string(26, 416, f"语音: {mode_zh} | 音量 {hw_audio.volume_pct}%", color=image.Color.from_rgb(140, 220, 175), scale=0.76)

                    _draw_btn(canvas, image, T2_RECONNECT_O5, "一键重连语音服务", "语音无响应时点此", (255, 195, 65), (46, 34, 12), title_scale=0.90, sub_scale=0.72)
                    if now < home_arm_until:
                        _draw_btn(canvas, image, T2_EXIT_HOME, "再点一次确认退出！", "恢复松果原厂桌面", (255, 110, 55), (68, 22, 12), title_scale=0.90, sub_scale=0.72, thickness=3)
                    else:
                        _draw_btn(canvas, image, T2_EXIT_HOME, "退出回松果桌面", "连点两次安全返回", (165, 175, 195), (24, 30, 42), title_scale=0.90, sub_scale=0.72)

            # 触摸点击即时波纹反馈
            if ripple_pos is not None and now < ripple_until:
                rx, ry = ripple_pos
                r_prog = 1.0 - (ripple_until - now) / 0.25
                canvas.draw_circle(
                    rx,
                    ry,
                    int(10 + 24 * r_prog),
                    color=image.Color.from_rgb(235, 248, 255),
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
                subprocess.run(["pkill", "-f", "[f]eeder_camera.py"], check=False)
                subprocess.run(["systemctl", "start", "launcher.service"], check=False)
            except Exception as exc:
                print(f"[face_display] restore launcher warn: {exc}", flush=True)


if __name__ == "__main__":
    api = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
    run_native_display(api)
