#!/usr/bin/env python3
"""【O5 Harness → 星果副驾 自动无缝接管桥】
严守松果 CAM 官方规范（零修改 /maixapp/modelbest/ OTA 目录）：
  - /root/o5_config.json 将 device.displayFeederPath 指向本脚本；
  - 当用户在松果桌面点击原厂「O5 Harness」图标（在线或脱机均生效）时，
    o5-harness-rs 会第一时间拉起本脚本；
  - 本脚本不抢占屏幕句柄、不画无触控的静态英文界面，而是立刻通过
    systemd-run（脱离 launcher.service cgroup，防止被 systemctl stop 误杀）
    一键拉起完整的「星果副驾」（run_tuanzi_on_board.sh）：
      * StarCone 8080/8090 网关 + 原生 LSM6DSOW IMU/电池计/板载灯
      * 2.4 寸全中文极简主屏与二级触控菜单 (pineacam_face_display.py)
      * AX630C NPU 离线唤醒词「团子」+ 无头语音调度器 (starcone_voice_manager.py)
  - 由 starcone_voice_manager.py 内部拉起的无头语音使用 /root/o5_headless_config.json
    （无 displayFeederPath 且带 STARCONE_VOICE_HEADLESS=1），绝不会循环触发本脚本。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

RUN_SCRIPT = Path("/root/starcone/scripts/run_tuanzi_on_board.sh")
LOCK_FILE = Path("/tmp/starcone_handoff.lock")
LOG_FILE = Path("/tmp/starcone_harness_handoff.log")
DEBOUNCE_SEC = 10.0


def _log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [harness_handoff] {msg}\n"
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def _is_debounced() -> bool:
    try:
        if LOCK_FILE.exists():
            age = time.time() - LOCK_FILE.stat().st_mtime
            if 0 <= age < DEBOUNCE_SEC:
                return True
    except Exception:
        pass
    return False


def _touch_lock() -> None:
    try:
        LOCK_FILE.write_text(f"{os.getpid()} {time.time():.3f}\n", encoding="utf-8")
    except Exception:
        pass


def _car_node_healthy() -> bool:
    """仅当 2.4 寸物理屏进程已在运行时才跳过，避免 8080 存活但无屏幕时误跳过闪退."""
    try:
        res = subprocess.run(
            ["pgrep", "-f", "[p]ineacam_face_display.py"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def _launch_starcone() -> bool:
    if not RUN_SCRIPT.exists():
        _log(f"ERROR: {RUN_SCRIPT} not found")
        return False

    cmd_str = f"/bin/bash {RUN_SCRIPT} >> {LOG_FILE} 2>&1"
    systemd_run = shutil.which("systemd-run")
    if systemd_run:
        unit = f"starcone-handoff-{int(time.time())}"
        try:
            res = subprocess.run(
                [
                    systemd_run,
                    "--no-block",
                    "--collect",
                    "-p",
                    "KillMode=none",
                    f"--unit={unit}",
                    "/bin/bash",
                    "-c",
                    cmd_str,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3.0,
                check=False,
            )
            if res.returncode == 0:
                _log(f"Launched StarCone via systemd-run unit={unit}")
                return True
            _log(f"systemd-run returned {res.returncode}, falling back to Popen")
        except Exception as exc:
            _log(f"systemd-run failed ({exc}), falling back to Popen")

    try:
        with LOG_FILE.open("ab") as lf:
            subprocess.Popen(
                ["/bin/bash", str(RUN_SCRIPT)],
                stdout=lf,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
        _log("Launched StarCone via detached Popen")
        return True
    except Exception as exc:
        _log(f"ERROR: detached Popen failed: {exc}")
        return False


def main() -> None:
    if os.environ.get("STARCONE_VOICE_HEADLESS") == "1":
        sys.exit(0)

    if _is_debounced():
        _log("Handoff already in progress (debounced), exiting cleanly")
        sys.exit(0)

    if _car_node_healthy():
        _log("StarCone car node already healthy on :8080, skip relaunch")
        sys.exit(0)

    _touch_lock()
    _log(f"Detected desktop O5 Harness launch (argv={sys.argv[1:]}), handing off to StarCone Co-Pilot...")
    _launch_starcone()
    time.sleep(0.25)
    sys.exit(0)


if __name__ == "__main__":
    main()
