"""松果 CAM 后置固定视角摄像头抓拍模块（面向前挡风玻璃拍路况/风景，支持 OpenCV/fswebcam/无摄像头演示兜底）."""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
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
    """封装松果 CAM 后置固定视角摄像头，按需抓取单帧 JPEG，平时不占算力与功耗."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        cam_cfg = cfg.get("camera", {})
        self.device_index: int = int(cam_cfg.get("device_index", 0))
        self.width: int = int(cam_cfg.get("width", 640))
        self.height: int = int(cam_cfg.get("height", 480))
        self.jpeg_quality: int = int(cam_cfg.get("jpeg_quality", 78))

    def capture_jpeg(self, allow_fallback: bool = True) -> Optional[bytes]:
        """抓取一帧后置摄像头 JPEG 字节流."""
        # 1. 优先尝试 OpenCV (cv2)
        try:
            import cv2  # type: ignore

            cap = cv2.VideoCapture(self.device_index)
            if cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                # 丢弃前 2 帧让自动曝光稳定（前挡风玻璃逆光场景尤为重要）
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

        # 2. 尝试 Linux (松果 CAM) fswebcam / ffmpeg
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
