"""燃油车行车手账与沿途旅拍记录器：记录急刹、颠簸、摸头、对话与后置镜头抓拍，供 GX10 私有大脑生成《今日出行手账》."""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


class TripJournal:
    """记录单次行程的驾驶平稳度事件、对话精彩片段与后置摄像头旅拍照片."""

    def __init__(self, snapshot_dir: Path) -> None:
        self._lock = threading.RLock()
        self.snapshot_dir = snapshot_dir
        self.started_at: float = time.time()
        self.events: List[Dict[str, Any]] = []
        self.stats: Dict[str, int] = {
            "interactions": 0,
            "hard_brakes": 0,
            "rapid_accels": 0,
            "bumps": 0,
            "snapshots": 0,
            "touches": 0,
        }
        self.last_summary: Optional[Dict[str, Any]] = None

    def save_snapshot_bytes(self, jpeg_bytes: bytes, tag: str = "road") -> str:
        """将后置摄像头 JPEG 落盘并返回可供前端访问的文件名."""
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{int(time.time())}_{tag}_{uuid.uuid4().hex[:6]}.jpg"
        (self.snapshot_dir / fname).write_bytes(jpeg_bytes)
        (self.snapshot_dir / "latest_road.jpg").write_bytes(jpeg_bytes)
        self.prune_snapshots()
        return fname

    MAX_SNAPSHOTS = 60
    MAX_TOTAL_WITH_TRAVEL = 120

    def prune_snapshots(self) -> int:
        """最多保留 60 张最新抓拍：先删最旧的非 travel_ 照片；总数超过 120 时再删最旧的 travel_；永不删 latest_road.jpg."""
        removed = 0
        try:
            files = [
                p for p in self.snapshot_dir.glob("*.jpg")
                if p.is_file() and p.name != "latest_road.jpg"
            ]
            if len(files) <= self.MAX_SNAPSHOTS:
                return 0

            def _mt(p: Path) -> float:
                try:
                    return p.stat().st_mtime
                except OSError:
                    return 0.0

            files.sort(key=_mt)
            normal = [p for p in files if not p.name.startswith("travel_")]
            travel = [p for p in files if p.name.startswith("travel_")]
            total = len(files)
            while total > self.MAX_SNAPSHOTS and normal:
                normal.pop(0).unlink(missing_ok=True)
                total -= 1
                removed += 1
            while total > self.MAX_TOTAL_WITH_TRAVEL and travel:
                travel.pop(0).unlink(missing_ok=True)
                total -= 1
                removed += 1
        except Exception:
            pass
        return removed

    def save_latest_preview(self, jpeg_bytes: bytes) -> str:
        """覆写最新实时前视预览帧（不累积历史文件，防止板端闪存膨胀）."""
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        (self.snapshot_dir / "latest_road.jpg").write_bytes(jpeg_bytes)
        return "latest_road.jpg"

    def get_snapshot_path(self, filename: str) -> Optional[Path]:
        safe_name = Path(filename).name
        target = self.snapshot_dir / safe_name
        return target if target.exists() and target.is_file() else None

    def record_event(
        self,
        category: str,
        title: str,
        detail: str,
        emotion: str = "neutral",
        engine: str = "",
        snapshot_filename: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            entry = {
                "id": len(self.events) + 1,
                "ts": time.time(),
                "time_str": time.strftime("%H:%M:%S", time.localtime()),
                "category": category,
                "title": title,
                "detail": detail,
                "emotion": emotion,
                "engine": engine,
                "snapshot_url": f"/api/v1/snapshots/{snapshot_filename}" if snapshot_filename else "",
            }
            self.events.append(entry)
            if len(self.events) > 80:
                self.events = self.events[-80:]

            if category == "hard_brake":
                self.stats["hard_brakes"] += 1
            elif category == "rapid_accel":
                self.stats["rapid_accels"] += 1
            elif category in ("rough_bump", "imu_alert"):
                self.stats["bumps"] += 1
            elif category == "touch":
                self.stats["touches"] += 1
            elif category in ("chat", "vision"):
                self.stats["interactions"] += 1

            if snapshot_filename:
                self.stats["snapshots"] += 1

            return entry

    def compute_smoothness_score(self) -> int:
        with self._lock:
            penalty = (
                self.stats["hard_brakes"] * 8
                + self.stats["bumps"] * 3
                + self.stats["rapid_accels"] * 4
            )
            return max(55, 100 - penalty)

    def build_summary_prompt_text(self) -> str:
        with self._lock:
            lines = [
                f"驾驶平稳度评分：{self.compute_smoothness_score()}分",
                (
                    f"统计：对话互动{self.stats['interactions']}次、后置镜头旅拍{self.stats['snapshots']}张、"
                    f"急刹{self.stats['hard_brakes']}次、颠簸{self.stats['bumps']}次、堵车摸头解压{self.stats['touches']}次。"
                ),
                "重点事件流水：",
            ]
            for ev in self.events[-15:]:
                lines.append(f"- [{ev['time_str']}] {ev['title']}：{ev['detail']}")
            return "\n".join(lines)

    def get_payload(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "started_at": self.started_at,
                "smoothness_score": self.compute_smoothness_score(),
                "stats": dict(self.stats),
                "events": list(reversed(self.events)),
                "last_summary": self.last_summary,
            }
