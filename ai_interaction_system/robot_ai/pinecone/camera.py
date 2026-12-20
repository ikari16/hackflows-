"""松果 CAM 后置固定视角摄像头抓拍模块（优先使用 MaixPy 并严格遵循拍完即 close() 防 AX_POOL 重启规范）."""

from __future__ import annotations

import importlib.util
import logging
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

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
        self.jpeg_quality: int = int(cam_cfg.get("jpeg_quality", 80))
        self.stream_fps: float = float(cam_cfg.get("stream_fps", 15.0))
        self.warm_idle_sec: float = max(3.0, float(cam_cfg.get("warm_idle_sec", 15.0)))
        self._lock = threading.Lock()

        # 按需高帧率流式子进程状态（有浏览器观看实时流或高频巡检拍照时保活复用，闲置 warm_idle_sec 后自动 close 释放 AX_POOL）
        self._stream_lock = threading.Lock()
        self._stream_cond = threading.Condition(self._stream_lock)
        self._stream_proc: Optional[subprocess.Popen] = None
        self._stream_thread: Optional[threading.Thread] = None
        self._stream_clients: int = 0
        self._latest_frame: Optional[bytes] = None
        self._latest_frame_seq: int = 0
        self._latest_frame_mono: float = 0.0
        self._last_request_mono: float = 0.0
        self._idle_timer: Optional[threading.Timer] = None
        self._streamer_script = (
            Path(__file__).resolve().parent.parent.parent / "scripts" / "starcone_cam_streamer.py"
        )

    def close(self) -> None:
        self._stop_streamer_now()

    def _has_maix(self) -> bool:
        try:
            return importlib.util.find_spec("maix") is not None
        except Exception:
            return False

    def _ensure_streamer_running(self) -> bool:
        """在松果 MaixPy 环境下按需拉起高帧率流子进程."""
        if not self._has_maix() or not self._streamer_script.exists():
            return False
        with self._stream_lock:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
            if self._stream_proc is not None and self._stream_proc.poll() is None:
                return True
            try:
                proc = subprocess.Popen(
                    [
                        sys.executable,
                        str(self._streamer_script),
                        str(self.width),
                        str(self.height),
                        str(min(78, self.jpeg_quality)),
                        str(self.stream_fps),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                )
                self._stream_proc = proc
                self._stream_thread = threading.Thread(
                    target=self._read_streamer_loop,
                    args=(proc,),
                    name="PineCamStreamReader",
                    daemon=True,
                )
                self._stream_thread.start()
                logger.info(
                    "已启动松果高帧率后置镜头推流子进程 (%dx%d @ %.0ffps)",
                    self.width,
                    self.height,
                    self.stream_fps,
                )
                return True
            except Exception as exc:
                logger.warning("启动高帧率镜头推流子进程失败: %s", exc)
                self._stream_proc = None
                return False

    def _read_exact(self, pipe, n: int) -> Optional[bytes]:
        buf = bytearray()
        while len(buf) < n:
            chunk = pipe.read(n - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def _read_streamer_loop(self, proc: subprocess.Popen) -> None:
        stdout = proc.stdout
        if stdout is None:
            return
        try:
            while proc.poll() is None:
                hdr = self._read_exact(stdout, 4)
                if not hdr:
                    break
                (size,) = struct.unpack(">I", hdr)
                if size <= 0 or size > 4 * 1024 * 1024:
                    break
                frame = self._read_exact(stdout, size)
                if not frame:
                    break
                with self._stream_cond:
                    self._latest_frame = frame
                    self._latest_frame_seq += 1
                    self._latest_frame_mono = time.monotonic()
                    self._stream_cond.notify_all()
        except Exception as exc:
            logger.debug("镜头推流读取线程结束: %s", exc)
        finally:
            with self._stream_cond:
                if self._stream_proc is proc:
                    self._stream_proc = None
                self._stream_cond.notify_all()

    def _stop_streamer_now(self, only_if_idle: bool = False) -> None:
        with self._stream_lock:
            if only_if_idle:
                if self._stream_clients > 0:
                    return
                idle_for = time.monotonic() - self._last_request_mono
                remaining = self.warm_idle_sec - idle_for
                if remaining > 0.15:
                    self._ensure_idle_timer_locked(delay_sec=remaining)
                    return
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
            proc = self._stream_proc
            self._stream_proc = None
            self._latest_frame = None
            self._latest_frame_mono = 0.0
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            logger.info("高帧率镜头推流已空闲停止，AX_POOL 已完全释放")

    def _ensure_idle_timer_locked(self, delay_sec: Optional[float] = None) -> None:
        if self._stream_clients > 0:
            return
        if self._idle_timer is not None and self._idle_timer.is_alive():
            return
        delay = self.warm_idle_sec if delay_sec is None else max(0.5, float(delay_sec))
        t = threading.Timer(delay, self._maybe_idle_stop)
        t.daemon = True
        self._idle_timer = t
        t.start()

    def _schedule_idle_stop(self, delay_sec: Optional[float] = None) -> None:
        with self._stream_lock:
            if self._stream_clients > 0:
                return
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
            self._ensure_idle_timer_locked(delay_sec=delay_sec)

    def _maybe_idle_stop(self) -> None:
        with self._stream_lock:
            self._idle_timer = None
            if self._stream_clients > 0:
                return
            if self._stream_proc is None or self._stream_proc.poll() is not None:
                return
            idle_for = time.monotonic() - self._last_request_mono
            remaining = self.warm_idle_sec - idle_for
            if remaining > 0.15:
                self._ensure_idle_timer_locked(delay_sec=remaining)
                return
        self._stop_streamer_now(only_if_idle=True)

    def iter_mjpeg_frames(self, max_fps: float = 15.0) -> Iterator[bytes]:
        """持续产出高帧率 JPEG 帧供 HTTP multipart/x-mixed-replace 推流使用."""
        with self._stream_lock:
            self._stream_clients += 1
            self._last_request_mono = time.monotonic()
        use_streamer = self._ensure_streamer_running()
        min_interval = 1.0 / max(1.0, min(25.0, max_fps))
        last_seq = 0
        try:
            if use_streamer:
                while True:
                    t0 = time.monotonic()
                    with self._stream_cond:
                        if self._latest_frame_seq == last_seq:
                            self._stream_cond.wait(timeout=2.5)
                        if self._stream_proc is None or self._stream_proc.poll() is not None:
                            break
                        if self._latest_frame is None or self._latest_frame_seq == last_seq:
                            continue
                        frame = self._latest_frame
                        last_seq = self._latest_frame_seq
                    yield frame
                    dt = time.monotonic() - t0
                    if dt < min_interval:
                        time.sleep(min_interval - dt)
            else:
                # 非 MaixPy 开发机兜底：用 OpenCV/回退按 ~6fps 推送
                while True:
                    frame = self.capture_jpeg(allow_fallback=True)
                    if frame:
                        yield frame
                    time.sleep(max(0.15, min_interval))
        finally:
            with self._stream_lock:
                self._stream_clients = max(0, self._stream_clients - 1)
                self._last_request_mono = time.monotonic()
            self._schedule_idle_stop()

    def _capture_via_warm_streamer(self, wait_timeout: float = 4.0) -> Optional[bytes]:
        """在松果 MaixPy 环境下保活复用常驻推流子进程，避免每 1-2s 巡检重复冷启动与 15 帧 ISP 预热."""
        if not self._has_maix() or not self._streamer_script.exists():
            return None
        if not self._ensure_streamer_running():
            return None
        deadline = time.monotonic() + max(0.5, wait_timeout)
        with self._stream_cond:
            self._last_request_mono = time.monotonic()
            while True:
                now = time.monotonic()
                if (
                    self._stream_proc is not None
                    and self._stream_proc.poll() is None
                    and self._latest_frame is not None
                    and (now - self._latest_frame_mono) < 2.0
                ):
                    frame = self._latest_frame
                    self._last_request_mono = now
                    self._ensure_idle_timer_locked()
                    return frame
                if self._stream_proc is None or self._stream_proc.poll() is not None:
                    return None
                rem = deadline - now
                if rem <= 0:
                    return None
                self._stream_cond.wait(timeout=min(0.5, rem))

    def capture_jpeg(self, allow_fallback: bool = True) -> Optional[bytes]:
        """抓取一帧后置摄像头 JPEG；松果环境下优先复用热态常驻流（<10ms，闲置自动释放 AX_POOL），否则安全单拍."""
        now = time.monotonic()
        with self._stream_lock:
            if (
                self._stream_proc is not None
                and self._stream_proc.poll() is None
                and self._latest_frame is not None
                and (now - self._latest_frame_mono) < 2.0
            ):
                self._last_request_mono = now
                self._ensure_idle_timer_locked()
                return self._latest_frame
        with self._lock:
            # 双检：若并行请求刚刚拉起常驻流，直接毫秒级复用
            now2 = time.monotonic()
            with self._stream_lock:
                if (
                    self._stream_proc is not None
                    and self._stream_proc.poll() is None
                    and self._latest_frame is not None
                    and (now2 - self._latest_frame_mono) < 2.0
                ):
                    self._last_request_mono = now2
                    self._ensure_idle_timer_locked()
                    return self._latest_frame
            if self._has_maix() and self._streamer_script.exists():
                warm_jpg = self._capture_via_warm_streamer(wait_timeout=4.0)
                if warm_jpg:
                    return warm_jpg
                self._stop_streamer_now()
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
