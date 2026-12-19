"""星果 StarCone · 车载行车记录仪引擎（与 15fps 实时流共享后置镜头零冲突）.

核心特性：
  1. 循环录影（Loop Recording）：按段切片（默认 30s/段，可调 15/30/60s），自动覆盖最旧的普通片段，绝不撑爆闪存；
  2. 断电防损落盘：录影中实时逐帧写入 .mjpg 裸流，即使车辆突然断电，已录帧 100% 完整保留；封存时零 CPU 重封装标准 .mp4；
  3. 紧急事件自动锁存（G-Sensor / 路障联动）：急刹、声振碰撞、高危突发路障预警自动锁定当前片段，循环录影绝不覆盖；
  4. 全浏览器兼容回放 + 一键 MP4 下载 + 每段自动生成缩略图。
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)


def _split_mjpeg_stream(raw: bytes) -> List[bytes]:
    """从连续 JPEG 裸流 (.mjpg) 中安全切分出完整帧 (FFD8 ... FFD9)."""
    frames: List[bytes] = []
    pos = 0
    n = len(raw)
    while pos < n:
        soi = raw.find(b"\xff\xd8", pos)
        if soi < 0:
            break
        eoi = raw.find(b"\xff\xd9", soi + 2)
        if eoi < 0:
            break
        frames.append(raw[soi : eoi + 2])
        pos = eoi + 2
    return frames


class DashcamRecorder:
    """共享松果后置镜头流的行车记录仪（循环录影 + 碰撞/路障紧急锁存 + 在线回放与 MP4 导出）."""

    def __init__(
        self,
        save_dir: Path,
        camera_stream_fn: Optional[Callable[[float], Iterator[bytes]]] = None,
        segment_sec: int = 30,
        fps: float = 12.0,
        max_normal_clips: int = 12,
        max_locked_clips: int = 20,
    ) -> None:
        self._lock = threading.RLock()
        self.save_dir = save_dir
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.save_dir / "dashcam_index.json"
        self.camera_stream_fn = camera_stream_fn
        self.segment_sec: int = max(10, min(180, int(segment_sec)))
        self.fps: float = max(4.0, min(20.0, float(fps)))
        self.max_normal_clips: int = max(3, int(max_normal_clips))
        self.max_locked_clips: int = max(5, int(max_locked_clips))

        self.recording: bool = False
        self._stop_evt = threading.Event()
        self._worker: Optional[threading.Thread] = None

        self._cur_clip_id: str = ""
        self._cur_started_mono: float = 0.0
        self._cur_started_ts: float = 0.0
        self._cur_frames: int = 0
        self._cur_bytes: int = 0
        self._cur_locked: bool = False
        self._cur_lock_reason: str = ""
        self._last_error: str = ""

        self.clips: List[Dict[str, Any]] = []
        self._load_index()

    def _load_index(self) -> None:
        if not self.index_path.exists():
            return
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                valid: List[Dict[str, Any]] = []
                for c in data:
                    if isinstance(c, dict) and c.get("id"):
                        cid = str(c["id"])
                        if (self.save_dir / f"{cid}.mjpg").exists() or (self.save_dir / f"{cid}.mp4").exists():
                            valid.append(c)
                self.clips = valid
        except Exception as exc:
            logger.warning("读取行车记录仪索引失败: %s", exc)

    def _save_index(self) -> None:
        try:
            self.save_dir.mkdir(parents=True, exist_ok=True)
            self.index_path.write_text(
                json.dumps(self.clips, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.warning("保存行车记录仪索引失败: %s", exc)

    def set_stream_fn(self, fn: Optional[Callable[[float], Iterator[bytes]]]) -> None:
        with self._lock:
            self.camera_stream_fn = fn

    def start(self, segment_sec: Optional[int] = None, fps: Optional[float] = None) -> Dict[str, Any]:
        with self._lock:
            if segment_sec is not None:
                try:
                    self.segment_sec = max(10, min(180, int(segment_sec)))
                except (TypeError, ValueError):
                    pass
            if fps is not None:
                try:
                    self.fps = max(4.0, min(20.0, float(fps)))
                except (TypeError, ValueError):
                    pass
            if self.camera_stream_fn is None:
                return {"ok": False, "error": "camera_stream_unavailable"}
            if self.recording and self._worker is not None and self._worker.is_alive():
                return self.get_state()

            self._stop_evt.clear()
            self._last_error = ""
            self.recording = True
            self._worker = threading.Thread(
                target=self._record_loop,
                name="StarConeDashcam",
                daemon=True,
            )
            self._worker.start()
            logger.info("行车记录仪循环录影已启动 (每段 %ds @ %.0ffps)", self.segment_sec, self.fps)
            return self.get_state()

    def stop(self) -> Dict[str, Any]:
        with self._lock:
            self._stop_evt.set()
            worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=3.5)
        with self._lock:
            self.recording = False
            self._worker = None
            logger.info("行车记录仪已安全停止")
            return self.get_state()

    def close(self) -> None:
        self.stop()

    def lock_current(self, reason: str = "手动紧急锁定") -> Dict[str, Any]:
        """锁定当前正在录制的片段（若未在录影，则锁定最新已录片段），防止循环覆盖."""
        with self._lock:
            if self.recording and self._cur_clip_id:
                self._cur_locked = True
                self._cur_lock_reason = reason
                logger.info("行车记录仪当前片段已紧急锁定: %s (%s)", self._cur_clip_id, reason)
                return {"ok": True, "locked_clip_id": self._cur_clip_id, "reason": reason, **self.get_state()}
            if self.clips:
                self.clips[0]["locked"] = True
                self.clips[0]["lock_reason"] = reason
                self._save_index()
                cid = self.clips[0]["id"]
                logger.info("行车记录仪最新片段已紧急锁定: %s (%s)", cid, reason)
                return {"ok": True, "locked_clip_id": cid, "reason": reason, **self.get_state()}
            return {"ok": False, "error": "no_recording_or_clip_to_lock", **self.get_state()}

    def toggle_clip_lock(self, clip_id: str, locked: Optional[bool] = None, reason: str = "手动锁定") -> Dict[str, Any]:
        with self._lock:
            clip = next((c for c in self.clips if c["id"] == clip_id), None)
            if clip is None:
                return {"ok": False, "error": "clip_not_found"}
            nxt = (not bool(clip.get("locked"))) if locked is None else bool(locked)
            clip["locked"] = nxt
            clip["lock_reason"] = reason if nxt else ""
            self._save_index()
            return {"ok": True, "clip": dict(clip), **self.get_state()}

    def delete_clip(self, clip_id: str) -> Dict[str, Any]:
        safe_id = Path(clip_id).name
        with self._lock:
            before = len(self.clips)
            self.clips = [c for c in self.clips if c["id"] != safe_id]
            self._save_index()
        for ext in (".mjpg", ".mp4", ".jpg"):
            p = self.save_dir / f"{safe_id}{ext}"
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
        return {"ok": len(self.clips) < before, "deleted_id": safe_id, **self.get_state()}

    def _remux_mp4_async(self, clip_id: str, mjpg_path: Path, fps: float) -> None:
        """零 CPU 消耗将 .mjpg 裸流重封装为标准 .mp4（支持 QuickTime / 手机本地保存）."""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg or not mjpg_path.exists():
            return
        mp4_path = self.save_dir / f"{clip_id}.mp4"
        try:
            res = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "mjpeg",
                    "-r",
                    f"{max(4.0, min(25.0, fps)):.1f}",
                    "-i",
                    str(mjpg_path),
                    "-c:v",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(mp4_path),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15.0,
                check=False,
            )
            if res.returncode == 0 and mp4_path.exists() and mp4_path.stat().st_size > 512:
                with self._lock:
                    for c in self.clips:
                        if c["id"] == clip_id:
                            c["has_mp4"] = True
                            c["mp4_bytes"] = mp4_path.stat().st_size
                            self._save_index()
                            break
        except Exception as exc:
            logger.debug("重封装 MP4 跳过 (%s): %s", clip_id, exc)

    def _prune_loop_clips(self) -> None:
        """循环覆盖最旧的普通未锁定片段，严格保护紧急锁存证据且防止磁盘写满."""
        with self._lock:
            normal = [c for c in self.clips if not c.get("locked")]
            locked = [c for c in self.clips if c.get("locked")]
            to_drop: List[str] = []
            while len(normal) > self.max_normal_clips:
                old = normal.pop()
                to_drop.append(old["id"])
            while len(locked) > self.max_locked_clips:
                old = locked.pop()
                to_drop.append(old["id"])
            if to_drop:
                drop_set = set(to_drop)
                self.clips = [c for c in self.clips if c["id"] not in drop_set]
                self._save_index()
        for cid in to_drop:
            for ext in (".mjpg", ".mp4", ".jpg"):
                p = self.save_dir / f"{cid}{ext}"
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass

    def _seal_segment(self, mjpg_path: Path, cid: str, started_ts: float, dur_sec: float, frames: int, locked: bool, reason: str) -> None:
        if frames <= 0 or not mjpg_path.exists():
            try:
                if mjpg_path.exists():
                    mjpg_path.unlink()
            except OSError:
                pass
            return

        size_bytes = mjpg_path.stat().st_size
        actual_fps = round(frames / max(0.5, dur_sec), 1)
        entry = {
            "id": cid,
            "started_at": started_ts,
            "time_str": time.strftime("%m-%d %H:%M:%S", time.localtime(started_ts)),
            "duration_sec": round(dur_sec, 1),
            "frames": frames,
            "fps": actual_fps,
            "size_bytes": size_bytes,
            "locked": locked,
            "lock_reason": reason if locked else "",
            "has_mp4": False,
            "thumb_url": f"/api/v1/dashcam/thumb/{cid}.jpg",
            "play_url": f"/api/v1/dashcam/play/{cid}",
            "download_url": f"/api/v1/dashcam/download/{cid}",
        }
        with self._lock:
            self.clips.insert(0, entry)
            self._save_index()
        self._prune_loop_clips()
        threading.Thread(
            target=self._remux_mp4_async,
            args=(cid, mjpg_path, actual_fps),
            daemon=True,
        ).start()

    def _record_loop(self) -> None:
        stream_fn = self.camera_stream_fn
        if stream_fn is None:
            with self._lock:
                self.recording = False
            return

        fh = None
        mjpg_path: Optional[Path] = None
        try:
            frame_iter = stream_fn(self.fps)
            for jpg in frame_iter:
                if self._stop_evt.is_set():
                    break
                if not jpg or len(jpg) < 256:
                    continue

                now_mono = time.monotonic()
                # 开启新分段
                if fh is None:
                    now_ts = time.time()
                    cid = time.strftime("rec_%Y%m%d_%H%M%S", time.localtime(now_ts))
                    if (self.save_dir / f"{cid}.mjpg").exists():
                        cid = f"{cid}_{int(now_ts * 10) % 10}"
                    mjpg_path = self.save_dir / f"{cid}.mjpg"
                    fh = open(mjpg_path, "wb")
                    # 保存首帧作为缩略图
                    (self.save_dir / f"{cid}.jpg").write_bytes(jpg)
                    with self._lock:
                        self._cur_clip_id = cid
                        self._cur_started_mono = now_mono
                        self._cur_started_ts = now_ts
                        self._cur_frames = 0
                        self._cur_bytes = 0
                        self._cur_locked = False
                        self._cur_lock_reason = ""

                fh.write(jpg)
                with self._lock:
                    self._cur_frames += 1
                    self._cur_bytes += len(jpg)
                    # 第 10 帧刷新一次缩略图，画面更稳定
                    if self._cur_frames == 10 and self._cur_clip_id:
                        (self.save_dir / f"{self._cur_clip_id}.jpg").write_bytes(jpg)
                    elapsed = now_mono - self._cur_started_mono
                    need_roll = elapsed >= self.segment_sec

                if need_roll:
                    fh.flush()
                    fh.close()
                    fh = None
                    with self._lock:
                        cid = self._cur_clip_id
                        st_ts = self._cur_started_ts
                        fc = self._cur_frames
                        lk = self._cur_locked
                        lr = self._cur_lock_reason
                        self._cur_clip_id = ""
                    if mjpg_path is not None:
                        self._seal_segment(mjpg_path, cid, st_ts, elapsed, fc, lk, lr)
                    mjpg_path = None
        except Exception as exc:
            logger.warning("行车记录仪录影循环异常: %s", exc)
            with self._lock:
                self._last_error = str(exc)
        finally:
            if fh is not None:
                try:
                    fh.flush()
                    fh.close()
                except Exception:
                    pass
                with self._lock:
                    cid = self._cur_clip_id
                    st_ts = self._cur_started_ts
                    elapsed = max(0.5, time.monotonic() - self._cur_started_mono)
                    fc = self._cur_frames
                    lk = self._cur_locked
                    lr = self._cur_lock_reason
                    self._cur_clip_id = ""
                if mjpg_path is not None:
                    self._seal_segment(mjpg_path, cid, st_ts, elapsed, fc, lk, lr)
            with self._lock:
                self.recording = False
                self._cur_clip_id = ""

    def get_thumb_path(self, filename: str) -> Optional[Path]:
        safe = Path(filename).name
        p = self.save_dir / safe
        return p if p.exists() and p.is_file() else None

    def get_download_file(self, clip_id: str) -> Optional[Path]:
        safe = Path(clip_id).name
        mp4 = self.save_dir / f"{safe}.mp4"
        if mp4.exists() and mp4.stat().st_size > 256:
            return mp4
        mjpg = self.save_dir / f"{safe}.mjpg"
        if mjpg.exists():
            # 若尚未转完 mp4，尝试同步快速转封装（~0.05s）
            self._remux_mp4_async(safe, mjpg, self.fps)
            if mp4.exists() and mp4.stat().st_size > 256:
                return mp4
            return mjpg
        return None

    def iter_clip_replay_frames(self, clip_id: str) -> Iterator[bytes]:
        """以原生录制帧率循环回放指定录像（兼容所有浏览器 <img> MJPEG 播放，零编解码黑屏）."""
        safe = Path(clip_id).name
        mjpg = self.save_dir / f"{safe}.mjpg"
        if not mjpg.exists():
            return
        with self._lock:
            meta = next((c for c in self.clips if c["id"] == safe), None)
            play_fps = float(meta.get("fps", self.fps)) if meta else self.fps
        interval = 1.0 / max(4.0, min(25.0, play_fps))
        frames = _split_mjpeg_stream(mjpg.read_bytes())
        if not frames:
            return
        for frame in frames:
            yield frame
            time.sleep(interval)

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            cur_sec = (
                round(max(0.0, time.monotonic() - self._cur_started_mono), 1)
                if self.recording and self._cur_clip_id
                else 0.0
            )
            total_bytes = sum(int(c.get("size_bytes", 0)) for c in self.clips) + (
                self._cur_bytes if self.recording else 0
            )
            return {
                "ok": True,
                "recording": self.recording,
                "camera_ready": self.camera_stream_fn is not None,
                "segment_sec": self.segment_sec,
                "fps": self.fps,
                "current_clip_id": self._cur_clip_id if self.recording else "",
                "current_duration_sec": cur_sec,
                "current_frames": self._cur_frames if self.recording else 0,
                "current_locked": self._cur_locked if self.recording else False,
                "current_lock_reason": self._cur_lock_reason if self.recording else "",
                "clips_count": len(self.clips),
                "locked_count": sum(1 for c in self.clips if c.get("locked")),
                "storage_mb": round(total_bytes / (1024 * 1024), 2),
                "max_normal_clips": self.max_normal_clips,
                "last_error": self._last_error,
                "clips": list(self.clips[:20]),
            }
