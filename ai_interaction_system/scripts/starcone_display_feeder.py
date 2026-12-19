#!/usr/bin/env python3
"""【松果 CAM 官方 O5 Harness displayFeederPath 四皮肤实时显示喂流器】
严格兼容 o5-harness-rs 官方显示管道协议：
    stdin: [u32 LE len][len 字节 RGB888 640x480]
用成员5（济宁下小雨）的四套 240x320 安全圆 PNG（团子 / 紫金灭霸 / 抽象奶蛙 / 永雏塔菲）
无缝替换 O5 默认摄像头预览界面，同时不干扰 MiniCPM-o 5 实时视频上行、双麦消回声与 8 个自定义工具！
"""

from __future__ import annotations

import json
import os
import signal
import struct
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Dict, Optional

# 避免 libmaix C 层 stdout 日志干扰任何管道
os.environ.setdefault("PYTHONUNBUFFERED", "1")

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.net_utils import urlopen_smart

SKINS_DIR = ROOT_DIR / "assets" / "skins"
STARCONE_STATE_URL = "http://127.0.0.1:8080/api/v1/state"

W, H = 640, 480
if len(sys.argv) >= 3:
    try:
        W, H = int(sys.argv[1]), int(sys.argv[2])
    except ValueError:
        pass

_running = True


def _stop(*_: object) -> None:
    global _running
    _running = False


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)

from maix import display, image  # type: ignore

disp = display.Display(width=W, height=H)


class _StatePoller:
    """后台 4Hz 拉取 StarCone 状态，绝不阻塞 O5 主喂流循环."""

    def __init__(self, url: str) -> None:
        self.url = url
        self._lock = threading.Lock()
        self.ui_state: dict = {
            "state": "IDLE",
            "active_skin": "tuanzi",
            "tuanzi_state": "idle",
            "imu_physics": {"eye_x": 0.0, "eye_y": 0.0},
            "active_hazard": None,
            "pending_muse": None,
        }
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while _running:
            try:
                with urlopen_smart(self.url, timeout=0.6) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    if isinstance(data.get("ui_state"), dict):
                        with self._lock:
                            self.ui_state = data["ui_state"]
            except Exception:
                pass
            time.sleep(0.25)

    def get(self) -> dict:
        with self._lock:
            return dict(self.ui_state)


def _resolve_sprite_path(skin: str, tuanzi_state: str) -> Optional[Path]:
    for p in (
        SKINS_DIR / skin / f"{tuanzi_state}.png",
        SKINS_DIR / skin / "idle.png",
        SKINS_DIR / "tuanzi" / f"{tuanzi_state}.png",
        SKINS_DIR / "tuanzi" / "idle.png",
    ):
        if p.exists():
            return p
    return None


def main() -> None:
    poller = _StatePoller(STARCONE_STATE_URL)
    sprite_cache: Dict[str, object] = {}

    def get_sprite(skin: str, state: str):
        p = _resolve_sprite_path(skin, state)
        if p is None:
            return None
        key = str(p)
        if key not in sprite_cache:
            try:
                loaded = image.load(key)
                if loaded.width() == 240 and loaded.height() == 320:
                    loaded = loaded.crop(0, 40, 240, 240)
                sz = min(W - 32, H - 36)
                loaded = loaded.resize(sz, sz)
                sprite_cache[key] = loaded
            except Exception as exc:
                print(f"[starcone_display_feeder] load fail {key}: {exc}", file=sys.stderr, flush=True)
                return None
        return sprite_cache[key]

    raw = sys.stdin.buffer
    frame_len = W * H * 3

    while _running:
        hdr = raw.read(4)
        if not hdr or len(hdr) < 4:
            break
        (ln,) = struct.unpack("<I", hdr)
        # 消费掉 O5 发来的字节流保持管道畅通不报 Broken pipe
        remain = ln
        while remain > 0:
            chunk = raw.read(min(remain, 1 << 18))
            if not chunk:
                return
            remain -= len(chunk)

        if ln != frame_len:
            continue

        now = time.time()
        ui = poller.get()
        skin = str(ui.get("active_skin", "tuanzi"))
        t_state = str(ui.get("tuanzi_state", "idle"))
        hazard = ui.get("active_hazard")
        pending = ui.get("pending_muse")
        imu = ui.get("imu_physics") or {}

        dx = int(max(-1.0, min(1.0, float(imu.get("eye_x", 0.0)))) * 22)
        dy = int(max(-1.0, min(1.0, float(imu.get("eye_y", 0.0)))) * 14)

        canvas = image.Image(W, H, image.Format.FMT_RGB888)
        canvas.draw_rect(0, 0, W, H, color=image.Color.from_rgb(0, 0, 0), thickness=-1)

        sprite = get_sprite(skin, t_state)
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
            msg = "WAVE TO APPROVE" if pending.get("status") == "awaiting_approval" else "HIGH LOAD DEFERRED"
            canvas.draw_string(20, 14, msg, color=bcol, scale=1.6)
        else:
            moku_cnt = int(ui.get("moku_count", 0))
            label = f"{skin.upper()} | {t_state.upper()}" + (f" | +{moku_cnt}" if moku_cnt > 0 else "")
            canvas.draw_string(
                16, 12, label, color=image.Color.from_rgb(255, 212, 70) if t_state == "moku" else image.Color.from_rgb(130, 190, 235), scale=1.4
            )

        try:
            disp.show(canvas)
        except Exception as exc:
            print(f"[starcone_display_feeder] show fail: {exc}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    try:
        main()
    finally:
        try:
            disp.close()
        except Exception:
            pass
