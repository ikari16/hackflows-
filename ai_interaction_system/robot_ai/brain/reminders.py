"""燃油车下车防遗忘物品清单 & 待办事项管理器（支持默认常带清单自由编辑 + 语音对话隐式抽取临时物品 + 熄火自动播报）."""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


DEFAULT_PERMANENT_ITEMS = [
    {"id": "perm_phone", "name": "手机", "enabled": True},
    {"id": "perm_keys", "name": "车钥匙", "enabled": True},
    {"id": "perm_badge", "name": "证件/工牌", "enabled": True},
    {"id": "perm_glasses", "name": "眼镜/墨镜", "enabled": False},
]


class ParkingReminderManager:
    """管理固定下车常带清单、单次行程临时遗忘物品与待办提醒，自动落盘持久化."""

    def __init__(self, store_path: Path) -> None:
        self._lock = threading.RLock()
        self.store_path = store_path
        self.permanent_items: List[Dict[str, Any]] = [dict(i) for i in DEFAULT_PERMANENT_ITEMS]
        self.temp_items: List[Dict[str, Any]] = []
        self.todos: List[Dict[str, Any]] = []
        self.remind_style: str = "warm"  # warm | concise | strict
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            return
        try:
            data = json.loads(self.store_path.read_text(encoding="utf-8"))
            if isinstance(data.get("permanent_items"), list):
                self.permanent_items = data["permanent_items"]
            if isinstance(data.get("temp_items"), list):
                self.temp_items = data["temp_items"]
            if isinstance(data.get("todos"), list):
                self.todos = data["todos"]
            if isinstance(data.get("remind_style"), str):
                self.remind_style = data["remind_style"]
        except (OSError, json.JSONDecodeError):
            pass

    def _save(self) -> None:
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "permanent_items": self.permanent_items,
                "temp_items": self.temp_items,
                "todos": self.todos,
                "remind_style": self.remind_style,
            }
            self.store_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "remind_style": self.remind_style,
                "permanent_items": list(self.permanent_items),
                "temp_items": list(self.temp_items),
                "todos": list(self.todos),
            }

    def update_permanent_items(
        self,
        items: Optional[List[Dict[str, Any]]] = None,
        remind_style: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if items is not None:
                cleaned = []
                for idx, it in enumerate(items):
                    name = str(it.get("name", "")).strip()
                    if not name:
                        continue
                    cleaned.append(
                        {
                            "id": str(it.get("id") or f"perm_{idx}_{uuid.uuid4().hex[:4]}"),
                            "name": name[:24],
                            "enabled": bool(it.get("enabled", True)),
                        }
                    )
                self.permanent_items = cleaned
            if remind_style in ("warm", "concise", "strict"):
                self.remind_style = remind_style
            self._save()
            return self.get_state()

    def add_temp_item(self, name: str, location: str = "", source: str = "voice") -> Dict[str, Any]:
        label = f"{location}的{name}" if location and location not in name else name
        entry = {
            "id": f"tmp_{uuid.uuid4().hex[:6]}",
            "name": label.strip()[:32],
            "location": location,
            "source": source,
            "created_at": time.time(),
        }
        with self._lock:
            if not any(x["name"] == entry["name"] for x in self.temp_items):
                self.temp_items.append(entry)
                self._save()
        return entry

    def add_todo(self, text: str, trigger: str = "on_park") -> Dict[str, Any]:
        entry = {
            "id": f"todo_{uuid.uuid4().hex[:6]}",
            "text": text.strip()[:60],
            "trigger": trigger,  # on_park | general
            "done": False,
            "created_at": time.time(),
        }
        with self._lock:
            self.todos.append(entry)
            self._save()
        return entry

    def toggle_todo(self, todo_id: str, done: Optional[bool] = None) -> Dict[str, Any]:
        with self._lock:
            for td in self.todos:
                if td["id"] == todo_id:
                    td["done"] = (not td["done"]) if done is None else bool(done)
                    break
            self._save()
            return self.get_state()

    def delete_item(self, item_id: str) -> Dict[str, Any]:
        with self._lock:
            self.permanent_items = [x for x in self.permanent_items if x["id"] != item_id]
            self.temp_items = [x for x in self.temp_items if x["id"] != item_id]
            self.todos = [x for x in self.todos if x["id"] != item_id]
            self._save()
            return self.get_state()

    def extract_from_utterance(self, text: str) -> Optional[Dict[str, Any]]:
        """从车主随口说的话中自动捕捉“临时下车要拿的东西”或“待办事项”（专利 2 核心语义抽取）."""
        cleaned = text.strip()
        if not cleaned:
            return None

        # 模式 1：隐式存放物品，例如“我把给客户的合同放后备箱了” / “把伴手礼放后排了”
        m_put = re.search(
            r"把(.{1,18}?)(?:放|搁|扔)(?:在|进|到)?(后备箱|后排|副驾|手套箱|中控台|车里|门边)",
            cleaned,
        )
        if m_put:
            item_name = m_put.group(1).strip("的 ")
            loc = m_put.group(2)
            entry = self.add_temp_item(item_name, location=loc, source="implicit_voice")
            return {"kind": "temp_item", "entry": entry}

        # 模式 2：显式下车提醒，例如“下车提醒我拿雨伞” / “待会儿别忘了带电脑”
        m_off = re.search(
            r"(?:下车|待会儿|到站|停车).{0,6}?(?:提醒我|别忘了|记得)(?:拿|带|取)?(.{1,22})",
            cleaned,
        )
        if m_off:
            target = m_off.group(1).strip("哦呀啦！!。 ")
            if target:
                if any(v in target for v in ("拿", "带", "取")) or len(target) <= 8:
                    entry = self.add_temp_item(target.lstrip("拿带取"), source="explicit_voice")
                    return {"kind": "temp_item", "entry": entry}
                entry = self.add_todo(target, trigger="on_park")
                return {"kind": "todo", "entry": entry}

        # 模式 3：通用待办记录，例如“帮我记个待办：晚上给妈妈回电话” / “提醒我明天去保养换机油”
        m_todo = re.search(r"(?:记个待办|加个待办|添加待办|提醒我)(?:[:：，,\s]*)(.{2,35})", cleaned)
        if m_todo:
            todo_txt = m_todo.group(1).strip("哦呀啦！!。 ")
            if todo_txt:
                entry = self.add_todo(todo_txt, trigger="on_park")
                return {"kind": "todo", "entry": entry}

        return None

    def build_engine_off_announcement(
        self,
        extra_notes: Optional[List[str]] = None,
        clear_temp_after: bool = True,
    ) -> Dict[str, Any]:
        """燃油车熄火停稳瞬间生成完整语音播报清单（固定常带 + 本次临时存放 + 驻车待办 + 订单取餐码）."""
        with self._lock:
            perm_names = [x["name"] for x in self.permanent_items if x.get("enabled", True)]
            temp_names = [x["name"] for x in self.temp_items]
            pending_todos = [x["text"] for x in self.todos if not x.get("done", False)]

            all_items = temp_names + [n for n in perm_names if n not in temp_names]
            items_str = "、".join(all_items) if all_items else "随身物品"

            parts: List[str] = []
            if self.remind_style == "concise":
                parts.append(f"已熄火，请带好：{items_str}。")
            elif self.remind_style == "strict":
                parts.append(f"驻车熄火确认！务必检查并带走：{items_str}，拉紧手刹锁好车门！")
            else:
                parts.append(f"熄火停稳啦！下车别忘带好：{items_str}。")

            if pending_todos:
                parts.append(f"另外你还有待办事项：{'；'.join(pending_todos[:2])}。")
            if extra_notes:
                parts.append(" ".join(extra_notes[:2]))
            parts.append("开门前注意后方来车哦！")

            if clear_temp_after and self.temp_items:
                self.temp_items = []
                self._save()

            return {
                "speech": "".join(parts),
                "permanent_items": perm_names,
                "temp_items_reminded": temp_names,
                "pending_todos": pending_todos,
            }
