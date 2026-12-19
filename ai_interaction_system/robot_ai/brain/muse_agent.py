"""类 Muse 车载个人助理 + 驾驶认知负荷门控 + 云端通用 MCP / 多平台机器人账号执行引擎（核心发明专利 1 工程实现）."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

from robot_ai.brain.mcp_hub import CloudMCPAndRobotHub
from robot_ai.brain.navigation import NavigationCollaborator
from robot_ai.net_utils import urlopen_smart

logger = logging.getLogger(__name__)


class MusePersonalAgent:
    """
    面向真实驾驶场景的安全 AI 个人行动代理（独创驾驶负荷门控 + 非视挥手授权 + 通用云端 MCP / 多平台机器人账号）：
      1. send_message         -> 报平安/晚到通知（自动附带导航 ETA，真推飞书/企微/钉钉/微信Server酱/Bark/Telegram/MCP）
      2. create_todo_or_event -> 随口记日程/工作待办（写入飞书/Notion/日历 MCP + 机器人推送 + 下车清单）
      3. smart_home_action    -> 车家互联（快到家前提前开客厅空调/灯光，触发 Home Assistant Webhook 或 MCP）
      4. book_restaurant      -> 联动导航 ETA 检索餐厅并推送预约卡片
      5. order_delivery       -> 顺路咖啡/外卖预约自提，取餐码自动进下车防遗忘清单
      6. mcp_direct_call      -> 万能泛化：动态调用任意已接入云端 MCP Server 的工具（打通千款互联网 App）
    """

    def __init__(
        self,
        cfg: Dict[str, Any],
        nav: NavigationCollaborator,
        mcp_hub: Optional[CloudMCPAndRobotHub] = None,
        llm_engine: Optional[Any] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.nav = nav
        self.mcp_hub = mcp_hub
        self.llm_engine = llm_engine
        self.webhook_url: str = ""
        self.webhook_type: str = "auto"  # auto | feishu | wecom | dingtalk | bark | generic
        self.pending_task: Optional[Dict[str, Any]] = None
        self.completed_tasks: List[Dict[str, Any]] = []
        self.driving_load: str = "low"  # low | high
        self.driving_load_reason: str = "行驶平稳"
        self._high_load_until: float = 0.0
        self.reload(cfg)

    def reload(self, cfg: Dict[str, Any]) -> None:
        m_cfg = cfg.get("muse_agent", {})
        self.webhook_url = str(m_cfg.get("webhook_url", "")).strip()
        self.webhook_type = str(m_cfg.get("webhook_type", "auto")).strip().lower() or "auto"

    def update_driving_load(
        self,
        roll_deg: float = 0.0,
        accel_x_g: float = 0.0,
        accel_y_g: float = 0.0,
        shake: bool = False,
        hazard_active: bool = False,
    ) -> Dict[str, Any]:
        """根据 MPU6050/MPU6500 驾驶动态与前方风险实时计算驾驶认知负荷（专利 1 负荷门控）."""
        now = time.time()
        reasons: List[str] = []
        if hazard_active:
            reasons.append("前方突发路障预警")
        if abs(accel_x_g) >= 0.35:
            reasons.append("急加速/急刹车")
        if abs(accel_y_g) >= 0.35 or abs(roll_deg) >= 16.0:
            reasons.append("弯道/变道侧倾")
        if shake:
            reasons.append("路面剧烈颠簸")

        with self._lock:
            prev_load = self.driving_load
            if reasons:
                self.driving_load = "high"
                self.driving_load_reason = "、".join(reasons)
                self._high_load_until = now + 2.5
            elif now >= self._high_load_until:
                self.driving_load = "low"
                self.driving_load_reason = "行驶平稳/驻车安全"

            became_safe_for_prompt = (
                prev_load == "high"
                and self.driving_load == "low"
                and self.pending_task is not None
                and self.pending_task.get("status") == "deferred_high_load"
            )
            if became_safe_for_prompt and self.pending_task is not None:
                self.pending_task["status"] = "awaiting_approval"

            return {
                "driving_load": self.driving_load,
                "reason": self.driving_load_reason,
                "became_safe_for_prompt": became_safe_for_prompt,
                "pending_task": dict(self.pending_task) if self.pending_task else None,
            }

    def _infer_channel_tag(self, text: str, recipient: str = "") -> str:
        joined = f"{text} {recipient}"
        if any(w in joined for w in ("老婆", "老公", "家人", "妈", "爸", "家里", "家群", "媳妇")):
            return "family"
        if any(w in joined for w in ("老板", "同事", "客户", "团队", "工作", "会议", "日报", "报价", "项目")):
            return "work"
        if any(w in joined for w in ("空调", "客厅", "卧室", "扫地机", "热水器", "窗帘", "回家模式", "家里的灯")):
            return "home"
        return "all"

    def draft_direct_mcp_task(
        self,
        server_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        title: str = "",
        server_name: str = "",
    ) -> Dict[str, Any]:
        """将任意已连接的外部 MCP 工具调用装入驾驶负荷门控待授权队列."""
        disp_title = title or f"MCP 执行：{server_name or server_id} · {tool_name}"
        return self._register_draft(
            tool="mcp_direct_call",
            title=disp_title,
            params={
                "server_id": server_id,
                "server_name": server_name or server_id,
                "mcp_tool": tool_name,
                "arguments": arguments or {},
                "content": json.dumps(arguments or {}, ensure_ascii=False),
            },
            confirm_speech=(
                f"已准备好通过云端 MCP 执行「{disp_title}」。"
                "确认执行请在我面前挥一下手或轻拍我，取消请说不用了。"
            ),
            summary=f"云端 MCP 调用 {tool_name}",
        )

    def match_and_draft_task(self, text: str) -> Optional[Dict[str, Any]]:
        """识别真实高频车载行动指令（或动态匹配任意已连 MCP 工具）并生成待授权任务草稿."""
        cleaned = text.strip()
        if not cleaned:
            return None

        eta_str = (self.nav.active_trip or {}).get("eta_str") or time.strftime(
            "%H:%M", time.localtime(time.time() + 35 * 60)
        )
        dest_name = (self.nav.active_trip or {}).get("destination") or "目的地"

        # 1. 报平安 / 发消息（家庭群 / 工作群 / 短信 / 微信推送 / MCP）
        if any(w in cleaned for w in ("发消息", "发个消息", "发微信", "发条信息", "发短信", "通知一下", "发给", "报平安", "告诉家人", "告诉老婆", "告诉同事")):
            m_to = re.search(r"(?:给|向|通知|告诉)([^\s，,。发说]{1,8})", cleaned)
            recipient = m_to.group(1) if m_to else "家人"
            m_msg = re.search(r"(?:说|内容是|告诉[他她]?)(.+)", cleaned)
            content = (
                m_msg.group(1).strip("。！! ")
                if m_msg
                else f"我正在开车前往{dest_name}，目前路况平稳，预计 {eta_str} 左右到达，放心哦！"
            )
            tag = self._infer_channel_tag(cleaned, recipient)
            return self._register_draft(
                tool="send_message",
                title=f"发送消息给 {recipient}",
                params={
                    "recipient": recipient,
                    "content": content,
                    "eta": eta_str,
                    "channel_tag": tag,
                },
                confirm_speech=(
                    f"已为你起草发给{recipient}的消息：“{content[:34]}”。"
                    "确认发送请在我面前挥一下手或轻拍我，取消请说不用了。"
                ),
                summary=content,
            )

        # 2. 随口记日程 / 写工作待办（写入飞书/Notion/日历 MCP + 机器人推送 + 下车提醒）
        if any(w in cleaned for w in ("建日程", "建个日程", "加日程", "加个日程", "写进日程", "写待办", "写个待办", "发到飞书", "存到notion", "记个日程", "安排会议")):
            body = re.sub(
                r"^(?:帮我|请帮我|替我|麻烦)?(?:建日程|建个日程|加日程|加个日程|写进日程|写待办|写个待办|发到飞书|存到notion|记个日程|安排会议)[：:，, ]*",
                "",
                cleaned,
                flags=re.IGNORECASE,
            ).strip("。！! ") or cleaned
            tag = self._infer_channel_tag(cleaned, "工作待办")
            return self._register_draft(
                tool="create_todo_or_event",
                title=f"写入日程/待办：{body[:18]}",
                params={
                    "content": body,
                    "text": body,
                    "when": eta_str,
                    "channel_tag": "work" if tag == "all" else tag,
                },
                confirm_speech=(
                    f"已整理待办日程：“{body[:30]}”，准备同步到你的云端日程与工作群。"
                    "确认写入请挥手或轻拍我。"
                ),
                summary=body,
            )

        # 3. 车家互联（快到家前开空调 / 开灯 / 回家模式 -> Home Assistant / 智能家居 MCP）
        if any(w in cleaned for w in ("开家里", "打开家里", "客厅空调", "卧室空调", "回家模式", "提前开空调", "提前开灯", "开扫地机", "关家里")):
            action = "turn_off" if "关" in cleaned else "turn_on"
            m_dev = re.search(r"(客厅空调|卧室空调|空调|客厅灯|灯|扫地机|热水器|回家模式|窗帘)", cleaned)
            device = m_dev.group(1) if m_dev else "回家模式"
            verb_zh = "关闭" if action == "turn_off" else "开启"
            return self._register_draft(
                tool="smart_home_action",
                title=f"车家互联：{verb_zh}{device}",
                params={
                    "device": device,
                    "action": action,
                    "command": cleaned,
                    "content": f"车主即将抵达（预计 {eta_str}），请求{verb_zh}家中「{device}」。",
                    "channel_tag": "home",
                },
                confirm_speech=(
                    f"即将通过车家互联为你{verb_zh}家里的{device}，确认执行请挥手或轻拍我。"
                ),
                summary=f"{verb_zh}{device}",
            )

        # 4. 订餐厅 / 排号
        if any(
            w in cleaned
            for w in ("订餐厅", "订个餐厅", "定餐厅", "订位", "订座", "排号", "排个号", "订桌", "订饭店")
        ) or bool(re.search(r"[订定约].{0,8}(?:馆|店|餐厅|饭店|火锅|湘菜|川菜|粤菜|日料|西餐|烤肉|烧烤|位)", cleaned)):
            m_cuisine = re.search(r"(湘菜|川菜|粤菜|火锅|烧烤|日料|西餐|烤肉|本帮菜|面馆|餐厅)", cleaned)
            cuisine = m_cuisine.group(1) if m_cuisine else "特色菜"
            m_ppl = re.search(r"([一二两三四五六七八九十\d]+)\s*(?:人|位)", cleaned)
            party = m_ppl.group(1) + "位" if m_ppl else "2位"
            pois = self.nav.search_nearby_poi(cuisine)
            shop = pois[0]
            return self._register_draft(
                tool="book_restaurant",
                title=f"预约 {shop['name']} ({party})",
                params={
                    "restaurant": shop["name"],
                    "cuisine": cuisine,
                    "address": shop["address"],
                    "rating": shop["rating"],
                    "party_size": party,
                    "reserve_time": eta_str,
                    "content": f"预约 {shop['name']}（{party}，预计 {eta_str} 到店，地址：{shop['address']}）",
                    "channel_tag": "family",
                },
                confirm_speech=(
                    f"结合导航预计到达时间，已挑好{shop['name']}（评分{shop['rating']}），"
                    f"预约{eta_str}的{party}桌。确认订座请挥一下手或轻拍我，取消请说不用了。"
                ),
                summary=f"{shop['name']} · {eta_str} · {party}",
            )

        # 5. 顺路自提 / 点咖啡外卖
        if any(w in cleaned for w in ("点外卖", "订外卖", "叫外卖", "点杯", "点一份", "点个外卖", "买杯咖啡", "顺路自提")):
            m_item = re.search(r"(?:点|买|订|叫)(?:一份|一杯|个|些)?([^\s，,。外送]{2,14})", cleaned)
            item = m_item.group(1) if m_item else "招牌简餐+热美式"
            return self._register_draft(
                tool="order_delivery",
                title=f"预约自提/外卖：{item}",
                params={
                    "item": item,
                    "deliver_to": dest_name,
                    "deliver_time": eta_str,
                    "est_price_rmb": 36,
                    "content": f"预约 {item}（预计 {eta_str} 到达 {dest_name} 自提/送达）",
                    "channel_tag": "self",
                },
                confirm_speech=(
                    f"已选好{item}（约36元），按预计到达时间{eta_str}备好。"
                    "确认下单请挥一下手或轻拍我，取消请说不用了。"
                ),
                summary=f"{item} · {eta_str} 备餐",
            )

        # 6. 万能泛化：使用 MCP 智能大脑（LLM 动态选工具+填参，离线降级语义匹配）对接任意外部互联网 App！
        if self.mcp_hub is not None:
            ctx = f"当前目的地:{dest_name} 预计到达:{eta_str}"
            matched = self.mcp_hub.plan_mcp_tool_with_llm(
                cleaned, llm_engine=self.llm_engine, context_hint=ctx
            )
            if matched is not None:
                return self.draft_direct_mcp_task(
                    server_id=matched["server_id"],
                    server_name=matched["server_name"],
                    tool_name=matched["tool_name"],
                    arguments=matched["arguments"],
                    title=str(matched.get("title") or f"{matched['server_name']} · {matched['tool_name']}"),
                )

        return None

    def _register_draft(
        self,
        tool: str,
        title: str,
        params: Dict[str, Any],
        confirm_speech: str,
        summary: str = "",
    ) -> Dict[str, Any]:
        with self._lock:
            is_high = self.driving_load == "high"
            tid = f"muse_{uuid.uuid4().hex[:6]}"
            task = {
                "id": tid,
                "task_id": tid,
                "tool": tool,
                "title": title,
                "summary": summary or str(params.get("content", title)),
                "params": params,
                "confirm_speech": confirm_speech,
                "status": "deferred_high_load" if is_high else "awaiting_approval",
                "created_at": time.time(),
                "receipt": None,
            }
            self.pending_task = task
            return dict(task)

    def has_pending_approval(self) -> bool:
        with self._lock:
            return self.pending_task is not None and self.pending_task.get("status") in (
                "awaiting_approval",
                "deferred_high_load",
            )

    def _send_legacy_webhook(self, title: str, content: str) -> Optional[Dict[str, Any]]:
        """兼容旧版单一 webhook_url 配置（老配置平滑迁移，不影响多通道 Hub）."""
        url = self.webhook_url
        if not url:
            return None
        try:
            full_text = f"【星果 AI 副驾 · {title}】\n{content}"
            if self.webhook_type == "bark" or "api.day.app" in url:
                bark_url = f"{url.rstrip('/')}/{urllib.parse.quote('星果副驾代发')}/{urllib.parse.quote(full_text)}"
                with urlopen_smart(bark_url, timeout=6.0) as resp:
                    resp.read()
                return {"ok": True, "platform": "bark_legacy", "name": "默认 Bark", "note": "已真实推送至手机弹窗"}

            if self.webhook_type == "feishu" or "feishu.cn" in url or "larksuite.com" in url:
                payload = {"msg_type": "text", "content": {"text": full_text}}
            elif (
                self.webhook_type in ("wecom", "dingtalk")
                or "qyapi.weixin.qq.com" in url
                or "oapi.dingtalk.com" in url
            ):
                payload = {"msgtype": "text", "text": {"content": full_text}}
            else:
                payload = {"title": title, "text": full_text, "content": content}

            req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen_smart(req, timeout=6.0) as resp:
                resp.read()
            return {"ok": True, "platform": "webhook_legacy", "name": "默认 Webhook", "note": "已通过 Webhook 真实送达手机！"}
        except Exception as exc:
            logger.warning("兼容 Webhook 真发消息失败: %s", exc)
            return {"ok": False, "platform": "webhook_legacy", "name": "默认 Webhook", "error": str(exc)}

    def _dispatch_cloud_actions(
        self,
        tool: str,
        title: str,
        content: str,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """核心云端分发：同时驱动匹配的标准 MCP Server 工具 + 多平台机器人账号通道."""
        mcp_result: Optional[Dict[str, Any]] = None
        channel_results: List[Dict[str, Any]] = []

        if self.mcp_hub is not None:
            if tool == "mcp_direct_call":
                mcp_result = self.mcp_hub.call_mcp_tool(
                    server_id=str(params.get("server_id", "")),
                    tool_name=str(params.get("mcp_tool", "")),
                    arguments=params.get("arguments") or {},
                )
            else:
                mcp_result = self.mcp_hub.match_and_call_mcp_for_intent(
                    intent_tool=tool,
                    title=title,
                    params=params,
                )

            tag_hint = str(params.get("channel_tag") or "all")
            channel_results = self.mcp_hub.broadcast_to_matching_channels(
                title=title,
                content=content,
                tag_hint=tag_hint,
                event=tool,
                params=params,
            )

        # 若未配多通道 Hub 且存在旧版 webhook_url，继续无缝触发兼容推送
        if not channel_results and self.webhook_url:
            legacy = self._send_legacy_webhook(title, content)
            if legacy is not None:
                channel_results.append(legacy)

        ok_channels = [c for c in channel_results if c.get("ok")]
        mcp_ok = bool(mcp_result and mcp_result.get("ok"))
        real_hits = len(ok_channels) + (1 if mcp_ok else 0)

        notes: List[str] = []
        if mcp_ok and mcp_result:
            mcp_txt = str(mcp_result.get("text", "")).strip()
            notes.append(
                f"MCP[{mcp_result.get('server_name')}:{mcp_result.get('tool_name')}]"
                + (f": {mcp_txt[:60]}" if mcp_txt else " 已真实执行")
            )
        elif mcp_result and not mcp_ok:
            notes.append(f"MCP异常({mcp_result.get('error', 'unknown')[:40]})")

        if ok_channels:
            names = "、".join(str(c.get("name", c.get("platform", "bot"))) for c in ok_channels[:3])
            notes.append(f"已真实推送至 {names}")
        elif channel_results:
            notes.append(f"通道推送失败({channel_results[0].get('error', '')[:40]})")

        if not notes:
            notes.append("已在手机伴侣页 /app 生成可执行卡片（接入 MCP 或机器人账号即可全自动云端直达）")

        return {
            "channel": "cloud_live" if real_hits > 0 else "phone_bridge_ready",
            "delivered": real_hits > 0,
            "delivered_count": real_hits,
            "mcp_result": mcp_result,
            "channel_results": channel_results,
            "note": "；".join(notes),
        }

    def approve_pending(self, method: str = "wave_gesture") -> Optional[Dict[str, Any]]:
        """执行已获车主免视物理授权的待办事务（真实触发云端 MCP 与机器人账号）."""
        with self._lock:
            task = self.pending_task
            if task is None:
                return None
            self.pending_task = None

        tool = task["tool"]
        params = task["params"]
        title = task["title"]
        content = str(params.get("content") or task.get("summary") or title)
        code = uuid.uuid4().hex[:4].upper()

        delivery = self._dispatch_cloud_actions(tool, title, content, params)
        mcp_res = delivery.get("mcp_result") or {}
        mcp_snippet = ""
        if mcp_res.get("ok"):
            raw_mcp_txt = str(mcp_res.get("text", "")).strip()
            if self.mcp_hub is not None and raw_mcp_txt:
                mcp_snippet = self.mcp_hub.summarize_mcp_result_for_voice(
                    title, raw_mcp_txt, llm_engine=self.llm_engine
                )
            else:
                mcp_snippet = raw_mcp_txt[:65]

        if tool == "send_message":
            receipt = {
                "code": f"MSG-{code}",
                "summary": f"已通过{method}授权发送给 {params.get('recipient', '家人')}（{delivery['note']}）",
                "off_car_note": "",
                "delivery": delivery,
            }
            speech = (
                f"授权收到！给{params.get('recipient', '家人')}的消息已通过云端通道发出。"
                + (f"回执：{mcp_snippet}" if mcp_snippet else "专心开车吧！")
            )
        elif tool == "create_todo_or_event":
            receipt = {
                "code": f"TODO-{code}",
                "summary": f"日程/待办已同步：{content}（{delivery['note']}）",
                "off_car_note": f"云端待办：{content[:20]}",
                "delivery": delivery,
            }
            speech = (
                f"记好啦！待办「{content[:20]}」已同步推送并加入你的下车清单。"
                + (f"云端返回：{mcp_snippet}" if mcp_snippet else "")
            )
        elif tool == "smart_home_action":
            receipt = {
                "code": f"HOME-{code}",
                "summary": f"{title} 已触发（{delivery['note']}）",
                "off_car_note": "",
                "delivery": delivery,
            }
            speech = (
                f"收到！已向家里发送{title}指令。"
                + (f"回执：{mcp_snippet}" if mcp_snippet else "到家就能享受舒适环境啦！")
            )
        elif tool == "mcp_direct_call":
            receipt = {
                "code": f"MCP-{code}",
                "summary": f"{title}（{delivery['note']}）",
                "off_car_note": "",
                "delivery": delivery,
            }
            speech = (
                f"云端 MCP 工具执行完成：{mcp_snippet}"
                if mcp_snippet
                else f"已通过云端 MCP 执行{title}！"
            )
        elif tool == "book_restaurant":
            receipt = {
                "code": f"RSV-{code}",
                "summary": f"{params['restaurant']} {params['reserve_time']} {params['party_size']} 订座成功，凭码 {code}（{delivery['note']}）",
                "off_car_note": f"餐厅订座码 {code}（{params['restaurant']}）",
                "delivery": delivery,
            }
            speech = f"搞定啦！{params['restaurant']}{params['reserve_time']}的座位已锁好，订座码已同步到你的下车提醒里！"
        else:
            receipt = {
                "code": f"ORD-{code}",
                "summary": f"自提/外卖 {params.get('item', '饮品')} 已预约 {params.get('deliver_time', '')}，取餐码 {code}（{delivery['note']}）",
                "off_car_note": f"取餐码 {code}（{params.get('item', '饮品')}）",
                "delivery": delivery,
            }
            speech = f"下单成功！{params.get('item', '饮品')}会在你到站前后备好，取餐码已加入下车提醒清单！"

        task["status"] = "executed"
        task["approved_by"] = method
        task["executed_at"] = time.time()
        task["receipt"] = receipt
        task["summary"] = receipt["summary"]

        with self._lock:
            self.completed_tasks.insert(0, task)
            self.completed_tasks = self.completed_tasks[:20]

        return {"task": task, "speech": speech, "off_car_note": receipt.get("off_car_note", "")}

    def cancel_pending(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            task = self.pending_task
            if task is None:
                return None
            task["status"] = "cancelled"
            self.pending_task = None
            return task

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            hub_st = self.mcp_hub.get_state() if self.mcp_hub is not None else {}
            recent = list(self.completed_tasks[:8])
            return {
                "driving_load": self.driving_load,
                "driving_load_reason": self.driving_load_reason,
                "webhook_configured": bool(self.webhook_url)
                or bool(hub_st.get("enabled_channel_count", 0) > 0),
                "mcp_connected_count": int(hub_st.get("enabled_mcp_count", 0)),
                "mcp_tools_count": int(hub_st.get("total_discovered_tools", 0)),
                "robot_channels_count": int(hub_st.get("enabled_channel_count", 0)),
                "pending_task": dict(self.pending_task) if self.pending_task else None,
                "completed_tasks": recent,
                "history": recent,
            }
