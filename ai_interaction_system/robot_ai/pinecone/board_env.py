"""松果 CAM（Sipeed MaixCAM2）板端系统约定工具：/maixapp/modelbest/run/busy 防 OTA 中断锁与平台检测."""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

PINEACAM_BUSY_LOCK = Path("/maixapp/modelbest/run/busy")
PINEACAM_O5_DIR = Path("/maixapp/modelbest/current/apps/map_omni_cam2")


def is_pineacam_board() -> bool:
    """判断当前是否运行在真实松果 CAM (MaixCAM2) 板端环境."""
    return PINEACAM_O5_DIR.parent.parent.exists() or Path("/maixapp").exists()


class PineacamBusyGuard:
    """遵循 pineacam-docs/docs/04-板端开发.md 约定：占用硬件/会话期间写入 PID 至 run/busy 防止演示中途触发 OTA 升级."""

    def __init__(self, lock_path: Path = PINEACAM_BUSY_LOCK) -> None:
        self.lock_path = lock_path
        self._acquired = False

    def acquire(self) -> bool:
        if not self.lock_path.parent.exists():
            return False
        try:
            self.lock_path.write_text(str(os.getpid()), encoding="utf-8")
            self._acquired = True
            logger.info("已写入松果 CAM 忙碌锁 %s (PID=%d)，防止演示中途 OTA 升级", self.lock_path, os.getpid())
            return True
        except OSError as exc:
            logger.debug("写入忙碌锁跳过: %s", exc)
            return False

    def release(self) -> None:
        if not self._acquired:
            return
        try:
            if self.lock_path.exists():
                self.lock_path.unlink()
            self._acquired = False
        except OSError:
            pass

    def __enter__(self) -> "PineacamBusyGuard":
        self.acquire()
        return self

    def __exit__(self, *args: object) -> None:
        self.release()
