"""松果 CAM 后置固定视角摄像头抓拍模块（优先使用 MaixPy 并严格遵循拍完即 close() 防 AX_POOL 重启规范）."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
import threading
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# 极简合法 1x1 蓝天占位 JPEG（仅在无物理摄像头的开发机/单元测试环境兜底使用）
_FALLBACK_DEMO_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010101004800480000ffdb004300030202030202030303030403030405080505040405"
    "0a070706080c0a0c0c0b0a0b0b0d0e12100d0e110e0b0b1016101113141515150c0f171816141812141514ffc000"
    "0b080001000101011100ffc40014000100000000000000000000000000000009ffc4001410010000000000000000"
    "0000000000000000ffda0008010100003f00d2cf20ffd9"
)


class RearRoadCamera:
    """封装松果 CAM 后置固定视角摄像头（MaixPy -> OpenCV -> fswebcam/ffmpeg -> 演示兜底）."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        cam_cfg = cfg.get("camera", {})
        self.device_index: int = int(cam_cfg.get("device_index", 0))
        self.width: int = int(cam_cfg.get("width", 512))
        self.height: int = int(cam_cfg.get("height", 384))
        self.jpeg_quality: int = int(cam_cfg.get("jpeg_quality", 82))
        self._lock = threading.Lock()

    def capture_jpeg(self, allow_fallback: bool = True) -> Optional[bytes]:
        """抓取一帧后置摄像头 JPEG；在松果 CAM 上严格加锁且拍完即 close() 释放 AX_POOL 避免重启."""
        with self._lock:
            return self._capture_jpeg_unlocked(allow_fallback=allow_fallback)

    def _capture_maixpy_subprocess(self) -> Optional[bytes]:
        """在独立短命子进程主线程中执行 MaixPy 抓拍并立即 close()，
        既规避 HTTP 工作线程报 `signal only works in main thread`，又确保进程退出时 100% 释放 AX_POOL."""
        tmp_path: Optional[str] = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as f:
                tmp_path = f.name
            code = (
                "from maix import camera; "
                f"c = camera.Camera({self.width}, {self.height}); "
                "img = None\n"
                "try:\n"
                "  # AX630C ISP 自动曝光/白平衡需预热约 15 帧（~0.45s），否则前 3 帧会过曝全白\n"
                "  for _ in range(15): img = c.read()\n"
                f"  data = bytes(img.to_jpeg({self.jpeg_quality}).to_bytes()) if img is not None else b''\n"
                f"  open({tmp_path!r}, 'wb').write(data)\n"
                "finally:\n"
                "  c.close()\n"
            )
            res = subprocess.run(
                [sys.executable, "-c", code],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=8.0,
                check=False,
            )
            if res.returncode == 0 and tmp_path and os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 256:
                with open(tmp_path, "rb") as img_f:
                    return img_f.read()
            err = res.stderr.decode("utf-8", errors="ignore").strip().splitlines()
            if err:
                logger.warning("MaixPy 子进程抓拍未返回图像: %s", err[-1])
        except Exception as exc:
            logger.warning("MaixPy 子进程抓拍异常: %s", exc)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
        return None

    def _capture_jpeg_unlocked(self, allow_fallback: bool = True) -> Optional[bytes]:
        # 1. 优先尝试松果 CAM 原生 MaixPy（在子进程主线程运行，彻底规避非主线程 signal 报错与 AX_POOL 残留）
        try:
            import importlib.util

            if importlib.util.find_spec("maix") is not None:
                if threading.current_thread() is threading.main_thread():
                    from maix import camera as maix_camera  # type: ignore

                    cam = None
                    try:
                        cam = maix_camera.Camera(self.width, self.height)
                        img = None
                        for _ in range(15):
                            img = cam.read()
                        if img is not None:
                            jpeg_bytes = bytes(img.to_jpeg(self.jpeg_quality).to_bytes())
                            if len(jpeg_bytes) > 256:
                                return jpeg_bytes
                    finally:
                        if cam is not None:
                            try:
                                cam.close()
                            except Exception:
                                pass
                else:
                    sub_jpg = self._capture_maixpy_subprocess()
                    if sub_jpg:
                        return sub_jpg
        except Exception as exc:
            logger.warning("MaixPy 抓拍异常（若 O5 Harness 正独占摄像头属正常现象）: %s", exc)

        # 2. 尝试 OpenCV (cv2)
        try:
            import cv2  # type: ignore

            cap = cv2.VideoCapture(self.device_index)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                frame = None
                for _ in range(3):
                    ok, f = cap.read()
                    if ok:
                        frame = f
                cap.release()
                if frame is not None:
                    ok, encoded = cv2.imencode(
                        ".jpg",
                        frame,
                        [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality],
                    )
                    if ok:
                        return bytes(encoded.tobytes())
            else:
                cap.release()
        except ImportError:
            logger.debug("未安装 opencv-python，尝试系统命令行抓拍工具")
        except Exception as exc:
            logger.warning("OpenCV 抓拍异常: %s", exc)

        # 3. 尝试 Linux fswebcam / ffmpeg
        tmp_path: Optional[str] = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".jpg") as f:
                tmp_path = f.name
            for cmd in (
                ["fswebcam", "-r", f"{self.width}x{self.height}", "--no-banner", "-S", "3", tmp_path],
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "v4l2",
                    "-i",
                    f"/dev/video{self.device_index}",
                    "-frames:v",
                    "1",
                    "-loglevel",
                    "quiet",
                    tmp_path,
                ],
            ):
                try:
                    res = subprocess.run(cmd, check=False, timeout=5)
                    if res.returncode == 0 and os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 200:
                        with open(tmp_path, "rb") as img_f:
                            return img_f.read()
                except FileNotFoundError:
                    continue
        except Exception as exc:
            logger.debug("命令行摄像头抓拍跳过: %s", exc)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        return _FALLBACK_DEMO_JPEG if allow_fallback else None
