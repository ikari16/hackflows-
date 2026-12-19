#!/usr/bin/env python3
"""松果 CAM 高帧率后置镜头常驻推流子进程（按需拉起、闲置自动退出释放 AX_POOL）。
输出协议：向 stdout 持续写入 `[4字节大端帧长度][JPEG 原始字节]`，由父进程 camera.py 零拷贝分发给
MJPEG 实时流 (/api/v1/camera/stream) 与毫秒级零等待拍照识别。
"""

from __future__ import annotations

import signal
import struct
import sys
import time

_running = True


def _on_stop(signum, frame) -> None:
    global _running
    _running = False


def main() -> None:
    signal.signal(signal.SIGTERM, _on_stop)
    signal.signal(signal.SIGINT, _on_stop)

    width = int(sys.argv[1]) if len(sys.argv) > 1 else 512
    height = int(sys.argv[2]) if len(sys.argv) > 2 else 384
    quality = int(sys.argv[3]) if len(sys.argv) > 3 else 74
    target_fps = float(sys.argv[4]) if len(sys.argv) > 4 else 15.0
    frame_interval = 1.0 / max(1.0, min(30.0, target_fps))

    from maix import camera  # type: ignore

    cam = camera.Camera(width, height)
    out = sys.stdout.buffer
    try:
        # 仅在启动时预热 14 帧让 AX630C ISP AE/AWB 彻底收敛，之后零开销连续高帧率吐帧
        for _ in range(14):
            if not _running:
                return
            cam.read()

        while _running:
            t0 = time.monotonic()
            img = cam.read()
            if img is not None:
                jpg = bytes(img.to_jpeg(quality).to_bytes())
                if len(jpg) > 256:
                    try:
                        out.write(struct.pack(">I", len(jpg)))
                        out.write(jpg)
                        out.flush()
                    except (BrokenPipeError, OSError):
                        break
            elapsed = time.monotonic() - t0
            sleep_s = frame_interval - elapsed
            if sleep_s > 0.002:
                time.sleep(sleep_s)
    finally:
        try:
            cam.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
