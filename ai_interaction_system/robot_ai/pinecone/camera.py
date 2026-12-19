"""松果 CAM 后置固定视角摄像头抓拍模块（优先使用 MaixPy 并严格遵循拍完即 close() 防 AX_POOL 重启规范）."""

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
    """封装松果 CAM 后置固定视角摄像头（MaixPy -> OpenCV -> fswebcam/ffmpeg -> 演示兜底）."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        cam_cfg = cfg.get("camera", {})
        self.device_index: int = int(cam_cfg.get("device_index", 0))
        self.width: int = int(cam_cfg.get("width", 640))
        self.height: int = int(cam_cfg.get("height", 480))
        self.jpeg_quality: int = int(cam_cfg.get("jpeg_quality", 85))

    def capture_jpeg(self, allow_fallback: bool = True) -> Optional[bytes]:
        """抓取一帧后置摄像头 JPEG；在松果 CAM 上严格拍完即 close() 释放 AX_POOL 避免重启."""
        # 1. 优先尝试松果 CAM 原生 MaixPy (docs/02-模型API.md & docs/04-板端开发.md 官方推荐用法)
        try:
            from maix import camera as maix_camera  # type: ignore

            cam = None
            try:
                cam = maix_camera.Camera(self.width, self.height)
                img = None
                # 丢弃前 2 帧让 AE 自动曝光适应前挡风玻璃逆光
                for _ in range(3):
                    img = cam.read()
                if img is not None:
                    jpeg_bytes = bytes(img.to_jpeg(self.jpeg_quality).to_bytes())
                    if len(jpeg_bytes) > 100:
                        return jpeg_bytes
            finally:
                # 官方硬性规定：必须在调用模型 API 前关闭摄像头，否则下次初始化会触发 AX_POOL 报错重启！
                if cam is not None:
                    try:
                        cam.close()
                    except Exception:
                        pass
        except ImportError:
            logger.debug("非 MaixPy 环境，尝试 OpenCV 抓拍")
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
