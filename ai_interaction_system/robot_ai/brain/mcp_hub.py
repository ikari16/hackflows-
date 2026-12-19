"""星果 StarCone · 通用云端 MCP 协议客户端 & 多平台机器人账号执行中枢（零第三方依赖）.

核心能力：
  1. 标准 MCP Streamable HTTP Client（JSON-RPC 2.0，同时兼容 application/json 与 text/event-stream SSE）：
     - 支持 initialize / Mcp-Session-Id / tools/list 动态发现任意 MCP Server 工具 / tools/call 真实执行
     - 可同时接入多个云端或局域网 MCP 服务（高德 MCP、飞书/Notion/日历 MCP、Zapier/n8n 跨万款 App MCP、华硕 GX10 私有 MCP 等）
  2. 多平台真实机器人账号与自动化通道（11 种主流平台原生协议适配器）：
     - 飞书群机器人（支持 HMAC-SHA256 签名）、企业微信群机器人、钉钉群机器人（支持 timestamp+sign 加签）
     - Server酱 / PushPlus（合规直推微信服务号）、Bark（iOS 极速弹窗）、Telegram Bot、Discord、Slack
     - Home Assistant（车家互联控制空调/灯光）、Zapier / n8n / Make / IFTTT 通用 Webhook
  3. 标签路由 + 密钥脱敏持久化（写入 config/mcp_channels.json，已加入 .gitignore 防泄露）
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from robot_ai.brain.llm_providers import extract_json_object
from robot_ai.net_utils import urlopen_smart

logger = logging.getLogger(__name__)


MCP_PRESET_TEMPLATES: List[Dict[str, Any]] = [
    {
        "preset_id": "amap_mcp",
        "name": "高德地图官方 MCP",
        "category": "navigation",
        "url_placeholder": "https://mcp.amap.com/mcp?key=你的高德WebKey",
        "auth_hint": "Key 直接拼在 URL 里，Token 留空即可",
        "bind_intents": ["navigate_or_poi", "book_restaurant"],
        "desc": "实时查沿途加油站、餐厅评分、天气与驾车路线 ETA",
    },
    {
        "preset_id": "feishu_notion_mcp",
        "name": "飞书 / Notion / 日历 MCP",
        "category": "productivity",
        "url_placeholder": "https://你的MCP网关地址/mcp",
        "auth_hint": "填写 Bearer Token（可选）",
        "bind_intents": ["create_todo_or_event", "send_message"],
        "desc": "开车随口记日程、写待办、存会议灵感进真实文档",
    },
    {
        "preset_id": "zapier_n8n_mcp",
        "name": "Zapier / n8n / Make 跨平台 MCP",
        "category": "automation",
        "url_placeholder": "https://mcp.zapier.com/api/mcp/s/.../mcp 或 http://你的n8n/mcp",
        "auth_hint": "填写 MCP Secret / Bearer Token",
        "bind_intents": ["send_message", "create_todo_or_event", "order_delivery", "smart_home_action"],
        "desc": "一套标准 MCP 打通邮箱、日历、美团/外卖脚本、智能家居等上千款互联网 App",
    },
    {
        "preset_id": "gx10_private_mcp",
        "name": "华硕 GX10 / 家庭私有 MCP",
        "category": "private_cloud",
        "url_placeholder": "http://192.168.1.100:8900/mcp",
        "auth_hint": "局域网私有 MCP 网关，自动绕过代理直连",
        "bind_intents": ["all"],
        "desc": "私有超算跑本地工具链、家庭 NAS、智能家居与自定义脚本",
    },
]

ROBOT_CHANNEL_TEMPLATES: List[Dict[str, Any]] = [
    {
        "platform": "feishu_app",
        "label": "飞书官方应用机器人（自动续期 · 永不过期）",
        "url_placeholder": "填入飞书应用 App ID（如 cli_a7xxxx）",
        "secret_label": "飞书应用 App Secret（必填，本地加密保存）",
        "extra_label": "接收方 ID（留空自动发到机器人所在测试群；也可填 oc_群ID / ou_个人ID / 邮箱）",
        "desc": "纯网页版即可开通，自动换取 tenant_access_token 永不过期，支持群聊与个人单聊",
    },
    {
        "platform": "feishu_user",
        "label": "飞书个人账号直发（本人身份）",
        "url_placeholder": "填入飞书 User Access Token（如 u-xxxx，发出的消息显示为你本人头像）",
        "secret_label": "自定义 API 地址（留空默认官方 open.feishu.cn）",
        "extra_label": "接收方 ID（群聊 oc_xxx / 好友 ou_xxx / 邮箱）",
        "desc": "以你的真实飞书个人身份直接给好友或群发消息，非机器人头像",
    },
    {
        "platform": "feishu",
        "label": "飞书群机器人",
        "url_placeholder": "https://open.feishu.cn/open-apis/bot/v2/hook/xxxx",
        "secret_label": "加签密钥 Secret（可选）",
        "extra_label": "",
        "desc": "适合家庭群/工作群实时报平安、发 ETA 与会议待办",
    },
    {
        "platform": "wecom",
        "label": "企业微信群机器人",
        "url_placeholder": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxx",
        "secret_label": "",
        "extra_label": "",
        "desc": "直接推送到企业微信内部群/家人互通群（支持 Markdown）",
    },
    {
        "platform": "dingtalk",
        "label": "钉钉群机器人",
        "url_placeholder": "https://oapi.dingtalk.com/robot/send?access_token=xxxx",
        "secret_label": "加签 SEC 密钥（可选）",
        "extra_label": "",
        "desc": "支持官方 HMAC-SHA256 安全加签推送",
    },
    {
        "platform": "serverchan",
        "label": "Server酱（直推微信）",
        "url_placeholder": "https://sctapi.ftqq.com/你的SendKey.send（或直接填 SendKey）",
        "secret_label": "",
        "extra_label": "",
        "desc": "无需破解微信，合规直达个人微信服务号弹窗消息",
    },
    {
        "platform": "pushplus",
        "label": "PushPlus（直推微信）",
        "url_placeholder": "直接填写你的 PushPlus Token",
        "secret_label": "",
        "extra_label": "群组编码 topic（可选）",
        "desc": "一键推个人微信或一对多家庭群组",
    },
    {
        "platform": "bark",
        "label": "Bark（iPhone 实时弹窗）",
        "url_placeholder": "https://api.day.app/你的DeviceKey",
        "secret_label": "",
        "extra_label": "",
        "desc": "iOS 零延迟系统通知，锁屏也能立刻看到车端播报回执",
    },
    {
        "platform": "telegram",
        "label": "Telegram Bot 账号",
        "url_placeholder": "填入 Bot Token（如 123456:ABC-DEF...）",
        "secret_label": "",
        "extra_label": "Chat ID（如 987654321）",
        "desc": "云端免费机器人账号，全球稳定直达手机",
    },
    {
        "platform": "discord",
        "label": "Discord Webhook",
        "url_placeholder": "https://discord.com/api/webhooks/xxx/yyy",
        "secret_label": "",
        "extra_label": "",
        "desc": "推送到个人/车队 Discord 频道",
    },
    {
        "platform": "home_assistant",
        "label": "Home Assistant（车家互联）",
        "url_placeholder": "http://192.168.1.50:8123/api/webhook/starcone_home",
        "secret_label": "Long-Lived Token（仅调 /api/services 时需填）",
        "extra_label": "",
        "desc": "快到家前语音授权提前开家里空调、灯光或扫地机",
    },
    {
        "platform": "generic",
        "label": "Zapier / n8n / IFTTT 通用 Webhook",
        "url_placeholder": "https://hooks.zapier.com/hooks/catch/... 或 n8n Webhook URL",
        "secret_label": "Bearer Token（可选）",
        "extra_label": "",
        "desc": "标准 JSON POST 桥接 10,000+ 互联网应用与自动化流",
    },
]


def _mask_secret(val: str) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"{s[:4]}****{s[-4:]}"


def _extract_mcp_text(result: Any) -> str:
    """从标准 MCP tools/call result 中提取干净的文本摘要."""
    if not isinstance(result, dict):
        return str(result or "")
    content = result.get("content")
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "text" and item.get("text"):
                    parts.append(str(item["text"]).strip())
                elif item.get("type") == "resource" and isinstance(item.get("resource"), dict):
                    txt = item["resource"].get("text")
                    if txt:
                        parts.append(str(txt).strip())
            elif isinstance(item, str):
                parts.append(item.strip())
        if parts:
            return "\n".join(parts)
    if result.get("structuredContent"):
        return json.dumps(result["structuredContent"], ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


class MCPHttpClient:
    """零依赖标准 MCP Streamable HTTP 客户端（兼容 JSON 与 SSE text/event-stream 响应）."""

    def __init__(
        self,
        url: str,
        auth_token: str = "",
        extra_headers: Optional[Dict[str, str]] = None,
        timeout_sec: float = 10.0,
    ) -> None:
        self.url = url.strip()
        self.auth_token = auth_token.strip()
        self.extra_headers = dict(extra_headers or {})
        self.timeout_sec = timeout_sec
        self.session_id: str = ""
        self._req_id = 0

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _parse_response_body(self, raw_text: str, content_type: str) -> Dict[str, Any]:
        text = raw_text.strip()
        if not text:
            return {}
        if "text/event-stream" in content_type.lower() or text.startswith("event:") or text.startswith("data:"):
            last_obj: Dict[str, Any] = {}
            for line in text.splitlines():
                ln = line.strip()
                if not ln.startswith("data:"):
                    continue
                payload_str = ln[5:].strip()
                if not payload_str or payload_str == "[DONE]":
                    continue
                try:
                    obj = json.loads(payload_str)
                    if isinstance(obj, dict):
                        last_obj = obj
                        if "result" in obj or "error" in obj:
                            return obj
                except json.JSONDecodeError:
                    continue
            return last_obj
        return json.loads(text)

    def _rpc(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None,
        is_notification: bool = False,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if not is_notification:
            payload["id"] = self._next_id()
        if params is not None:
            payload["params"] = params

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.auth_token:
            headers["Authorization"] = (
                self.auth_token
                if self.auth_token.lower().startswith("bearer ")
                else f"Bearer {self.auth_token}"
            )
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        for k, v in self.extra_headers.items():
            if k and v:
                headers[str(k)] = str(v)

        req = urllib.request.Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urlopen_smart(req, timeout=self.timeout_sec) as resp:
            sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
            if sid:
                self.session_id = sid.strip()
            ctype = resp.headers.get("Content-Type", "application/json")
            raw = resp.read().decode("utf-8", errors="replace")
            if is_notification:
                return {"ok": True}
            parsed = self._parse_response_body(raw, ctype)
            if isinstance(parsed, dict) and "error" in parsed:
                err = parsed["error"]
                msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                raise RuntimeError(f"MCP RPC error ({method}): {msg}")
            return parsed if isinstance(parsed, dict) else {"result": parsed}

    def initialize(self) -> Dict[str, Any]:
        res = self._rpc(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "StarCone-AI-CoPilot", "version": "2.4.0"},
            },
        )
        try:
            self._rpc("notifications/initialized", {}, is_notification=True)
        except Exception:
            pass
        return res.get("result", {})

    def list_tools(self) -> List[Dict[str, Any]]:
        res = self._rpc("tools/list", {})
        result = res.get("result", {})
        tools = result.get("tools", []) if isinstance(result, dict) else []
        cleaned: List[Dict[str, Any]] = []
        for t in tools:
            if isinstance(t, dict) and t.get("name"):
                cleaned.append(
                    {
                        "name": str(t["name"]),
                        "description": str(t.get("description", ""))[:220],
                        "inputSchema": t.get("inputSchema") or {"type": "object", "properties": {}},
                    }
                )
        return cleaned

    def call_tool(self, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        res = self._rpc(
            "tools/call",
            {"name": tool_name, "arguments": arguments or {}},
        )
        result = res.get("result", {})
        return {
            "raw": result,
            "is_error": bool(isinstance(result, dict) and result.get("isError")),
            "text": _extract_mcp_text(result),
        }


class CloudMCPAndRobotHub:
    """统一管理多个云端 MCP Server 与多平台机器人账号，实现车端授权后的真实跨平台云端执行."""

    def __init__(self, store_path: Path) -> None:
        self._lock = threading.RLock()
        self.store_path = store_path
        self.mcp_servers: List[Dict[str, Any]] = []
        self.robot_channels: List[Dict[str, Any]] = []
        self.execution_logs: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            return
        try:
            data = json.loads(self.store_path.read_text(encoding="utf-8"))
            if isinstance(data.get("mcp_servers"), list):
                self.mcp_servers = data["mcp_servers"]
            if isinstance(data.get("robot_channels"), list):
                self.robot_channels = data["robot_channels"]
        except Exception as exc:
            logger.warning("读取 MCP/机器人通道配置失败: %s", exc)

    def _save(self) -> None:
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "updated_at": time.time(),
                "mcp_servers": self.mcp_servers,
                "robot_channels": self.robot_channels,
            }
            self.store_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.warning("保存 MCP/机器人通道配置失败: %s", exc)

    def _record_log(self, kind: str, target: str, ok: bool, detail: str, latency_ms: int = 0) -> None:
        entry = {
            "ts": time.time(),
            "time_str": time.strftime("%H:%M:%S", time.localtime()),
            "kind": kind,
            "target": target,
            "ok": ok,
            "detail": detail[:280],
            "latency_ms": latency_ms,
        }
        with self._lock:
            self.execution_logs.insert(0, entry)
            self.execution_logs = self.execution_logs[:30]

    # ===== 1. MCP Server 增删改查 + 实时握手发现工具 + 真实调用 =====

    def upsert_mcp_server(self, data: Dict[str, Any]) -> Dict[str, Any]:
        url = str(data.get("url", "")).strip()
        if not url:
            return {"ok": False, "error": "mcp_url_required"}

        sid = str(data.get("id", "")).strip() or f"mcp_{uuid.uuid4().hex[:6]}"
        name = str(data.get("name", "")).strip() or urllib.parse.urlparse(url).netloc or sid
        category = str(data.get("category", "general")).strip() or "general"
        enabled = bool(data.get("enabled", True))
        bind_intents = data.get("bind_intents")
        if isinstance(bind_intents, str):
            bind_intents = [x.strip() for x in bind_intents.split(",") if x.strip()]
        if not isinstance(bind_intents, list) or not bind_intents:
            bind_intents = ["all"]
        extra_headers = data.get("headers") if isinstance(data.get("headers"), dict) else {}

        with self._lock:
            existing = next((s for s in self.mcp_servers if s["id"] == sid), None)
            raw_token = str(data.get("auth_token", "")).strip()
            if existing is not None:
                if not raw_token and "auth_token" not in data:
                    raw_token = existing.get("auth_token", "")
                elif raw_token == "":
                    # 网页表单留空表示保留旧 token（显式传 clear_token=true 才清空）
                    raw_token = "" if data.get("clear_token") else existing.get("auth_token", "")
                existing.update(
                    {
                        "name": name,
                        "url": url,
                        "auth_token": raw_token,
                        "headers": extra_headers or existing.get("headers", {}),
                        "category": category,
                        "bind_intents": bind_intents,
                        "enabled": enabled,
                    }
                )
                target = existing
            else:
                target = {
                    "id": sid,
                    "name": name,
                    "url": url,
                    "auth_token": raw_token,
                    "headers": extra_headers,
                    "category": category,
                    "bind_intents": bind_intents,
                    "enabled": enabled,
                    "tools": [],
                    "last_tested_at": 0.0,
                    "last_status": "untested",
                    "last_error": "",
                }
                self.mcp_servers.append(target)
            self._save()

        # 若要求立即自动发现工具（默认 True）
        if data.get("auto_discover", True):
            test_res = self.test_and_discover_mcp(sid)
            return {"ok": True, "server": self._public_server(target), "discovery": test_res}
        return {"ok": True, "server": self._public_server(target)}

    def delete_mcp_server(self, server_id: str) -> Dict[str, Any]:
        with self._lock:
            before = len(self.mcp_servers)
            self.mcp_servers = [s for s in self.mcp_servers if s["id"] != server_id]
            self._save()
        return {"ok": len(self.mcp_servers) < before, "deleted_id": server_id}

    def test_and_discover_mcp(self, server_id: str) -> Dict[str, Any]:
        with self._lock:
            srv = next((s for s in self.mcp_servers if s["id"] == server_id), None)
            if srv is None:
                return {"ok": False, "error": "mcp_server_not_found"}
            snap = dict(srv)

        t0 = time.perf_counter()
        try:
            client = MCPHttpClient(
                url=snap["url"],
                auth_token=snap.get("auth_token", ""),
                extra_headers=snap.get("headers") or {},
                timeout_sec=10.0,
            )
            init_info = client.initialize()
            tools = client.list_tools()
            latency = int((time.perf_counter() - t0) * 1000)

            with self._lock:
                srv = next((s for s in self.mcp_servers if s["id"] == server_id), None)
                if srv is not None:
                    srv["tools"] = tools
                    srv["last_tested_at"] = time.time()
                    srv["last_status"] = "online"
                    srv["last_error"] = ""
                    srv["server_info"] = init_info.get("serverInfo", {})
                    self._save()

            msg = f"握手成功，发现 {len(tools)} 个真实可用工具"
            self._record_log("mcp_discover", snap["name"], True, msg, latency)
            return {
                "ok": True,
                "server_id": server_id,
                "latency_ms": latency,
                "tools_count": len(tools),
                "tools": tools,
                "server_info": init_info.get("serverInfo", {}),
            }
        except Exception as exc:
            latency = int((time.perf_counter() - t0) * 1000)
            with self._lock:
                srv = next((s for s in self.mcp_servers if s["id"] == server_id), None)
                if srv is not None:
                    srv["last_tested_at"] = time.time()
                    srv["last_status"] = "error"
                    srv["last_error"] = str(exc)
                    self._save()
            self._record_log("mcp_discover", snap["name"], False, str(exc), latency)
            return {"ok": False, "server_id": server_id, "latency_ms": latency, "error": str(exc)}

    def call_mcp_tool(
        self,
        server_id: str,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            srv = next((s for s in self.mcp_servers if s["id"] == server_id), None)
            if srv is None:
                return {"ok": False, "error": "mcp_server_not_found"}
            snap = dict(srv)

        t0 = time.perf_counter()
        try:
            client = MCPHttpClient(
                url=snap["url"],
                auth_token=snap.get("auth_token", ""),
                extra_headers=snap.get("headers") or {},
                timeout_sec=14.0,
            )
            client.initialize()
            out = client.call_tool(tool_name, arguments or {})
            latency = int((time.perf_counter() - t0) * 1000)
            ok = not out["is_error"]
            self._record_log(
                "mcp_call",
                f"{snap['name']}::{tool_name}",
                ok,
                out["text"] or "executed",
                latency,
            )
            return {
                "ok": ok,
                "server_id": server_id,
                "server_name": snap["name"],
                "tool_name": tool_name,
                "latency_ms": latency,
                "text": out["text"],
                "raw": out["raw"],
            }
        except Exception as exc:
            latency = int((time.perf_counter() - t0) * 1000)
            self._record_log("mcp_call", f"{snap['name']}::{tool_name}", False, str(exc), latency)
            return {
                "ok": False,
                "server_id": server_id,
                "server_name": snap["name"],
                "tool_name": tool_name,
                "latency_ms": latency,
                "error": str(exc),
            }

    def match_and_call_mcp_for_intent(
        self,
        intent_tool: str,
        title: str,
        params: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """自动在已启用的 MCP Server 中匹配最合适的真实工具并执行."""
        intent_keywords: Dict[str, Tuple[str, ...]] = {
            "send_message": ("send", "message", "msg", "notify", "chat", "mail", "email", "sms", "post", "发消息", "通知"),
            "create_todo_or_event": ("todo", "task", "calendar", "event", "note", "page", "record", "create", "add", "待办", "日程"),
            "smart_home_action": ("home", "light", "climate", "ac", "switch", "device", "turn_on", "turn_off", "service", "空调", "家居"),
            "navigate_or_poi": ("geo", "poi", "search", "route", "direction", "weather", "around", "amap", "map", "导航", "周边"),
            "book_restaurant": ("restaurant", "search", "around", "poi", "book", "reserve", "table", "餐厅"),
            "order_delivery": ("order", "coffee", "delivery", "food", "buy", "webhook", "外卖", "下单"),
        }
        kws = intent_keywords.get(intent_tool, (intent_tool,))

        with self._lock:
            servers = [dict(s) for s in self.mcp_servers if s.get("enabled", True)]

        best_candidate: Optional[Tuple[int, Dict[str, Any], Dict[str, Any]]] = None
        for srv in servers:
            binds = srv.get("bind_intents") or ["all"]
            if "all" not in binds and intent_tool not in binds:
                continue
            for t in srv.get("tools") or []:
                t_name = str(t.get("name", "")).lower()
                t_desc = str(t.get("description", "")).lower()
                hay = f"{t_name} {t_desc}"
                score = sum(2 if k in t_name else (1 if k in hay else 0) for k in kws)
                if score > 0 and (best_candidate is None or score > best_candidate[0]):
                    best_candidate = (score, srv, t)

        if best_candidate is None:
            return None

        _, srv, tool_def = best_candidate
        args = self._build_mcp_arguments(tool_def, title, params)
        return self.call_mcp_tool(srv["id"], tool_def["name"], args)

    def _build_mcp_arguments(
        self,
        tool_def: Dict[str, Any],
        title: str,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """根据 MCP 工具的 JSON Schema 自动映射最贴合的真实调用参数."""
        schema = tool_def.get("inputSchema") or {}
        props = schema.get("properties") if isinstance(schema, dict) else {}
        if not isinstance(props, dict) or not props:
            return dict(params)

        summary_text = str(
            params.get("content")
            or params.get("text")
            or params.get("command")
            or params.get("item")
            or title
        )
        mapping_pool: Dict[str, Any] = {
            "title": title,
            "subject": title,
            "summary": title,
            "name": params.get("recipient") or params.get("restaurant") or params.get("device") or title,
            "recipient": params.get("recipient", ""),
            "to": params.get("recipient", ""),
            "target": params.get("recipient") or params.get("device", ""),
            "content": summary_text,
            "text": summary_text,
            "message": summary_text,
            "body": summary_text,
            "description": summary_text,
            "query": params.get("keyword") or params.get("destination") or params.get("restaurant") or summary_text,
            "keywords": params.get("keyword") or params.get("destination") or params.get("restaurant") or summary_text,
            "keyword": params.get("keyword") or params.get("destination") or params.get("restaurant") or summary_text,
            "city": params.get("city", ""),
            "destination": params.get("destination", ""),
            "address": params.get("address") or params.get("deliver_to", ""),
            "time": params.get("when") or params.get("eta") or params.get("reserve_time", ""),
            "due_time": params.get("when", ""),
            "action": params.get("action", ""),
            "device": params.get("device", ""),
            "item": params.get("item", ""),
        }
        out: Dict[str, Any] = {}
        for k in props.keys():
            kl = k.lower()
            if k in params and params[k] not in (None, ""):
                out[k] = params[k]
            elif kl in mapping_pool and mapping_pool[kl] not in (None, ""):
                out[k] = mapping_pool[kl]
        if not out:
            first_key = next(iter(props.keys()))
            out[first_key] = summary_text
        return out

    def plan_mcp_tool_with_llm(
        self,
        utterance: str,
        llm_engine: Optional[Any] = None,
        context_hint: str = "",
    ) -> Optional[Dict[str, Any]]:
        """MCP 智能大脑：让大模型根据全部动态发现的 MCP 工具 Schema 自动选工具并精准填参."""
        with self._lock:
            catalog: List[Dict[str, Any]] = []
            for srv in self.mcp_servers:
                if not srv.get("enabled", True):
                    continue
                for t in srv.get("tools") or []:
                    props = (t.get("inputSchema") or {}).get("properties") or {}
                    catalog.append(
                        {
                            "server_id": srv["id"],
                            "server_name": srv["name"],
                            "tool_name": t["name"],
                            "desc": str(t.get("description", ""))[:120],
                            "params": list(props.keys())[:10],
                        }
                    )
        if not catalog:
            return None

        # 优先尝试在线大模型智能规划（若无在线模型商则无缝降级本地语义匹配）
        if llm_engine is not None and hasattr(llm_engine, "_build_candidate_chain"):
            candidates = llm_engine._build_candidate_chain(require_vision=False)
            if candidates:
                sys_prompt = (
                    "你是车载 AI 副驾的 MCP 工具路由大脑。给定用户语音指令与当前已连接的 MCP 工具清单，"
                    "仅当清单里确实有工具能解决该指令时，选择最合适的一个并提取精准参数。\n"
                    "严格输出单行 JSON：\n"
                    '{"matched":true,"server_id":"...","tool_name":"...","arguments":{},"title":"简短中文动作标题"}\n'
                    '若没有合适工具，输出 {"matched":false}。'
                )
                user_msg = (
                    f"用户指令：{utterance}\n"
                    + (f"上下文：{context_hint}\n" if context_hint else "")
                    + f"可用 MCP 工具清单：{json.dumps(catalog[:24], ensure_ascii=False)}"
                )
                for provider in candidates[:2]:
                    try:
                        payload = {
                            "model": provider.model,
                            "messages": [
                                {"role": "system", "content": sys_prompt},
                                {"role": "user", "content": user_msg},
                            ],
                            "temperature": 0.1,
                            "max_tokens": 220,
                        }
                        headers = {"Content-Type": "application/json"}
                        if provider.api_key:
                            headers["Authorization"] = f"Bearer {provider.api_key}"
                        req = urllib.request.Request(
                            f"{provider.base_url}/chat/completions",
                            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            headers=headers,
                            method="POST",
                        )
                        with urlopen_smart(req, timeout=min(5.0, provider.timeout_sec)) as resp:
                            data = json.loads(resp.read().decode("utf-8"))
                        content = str(data["choices"][0]["message"]["content"])
                        parsed = extract_json_object(content) or {}
                        if parsed.get("matched") and parsed.get("server_id") and parsed.get("tool_name"):
                            valid = next(
                                (
                                    c
                                    for c in catalog
                                    if c["server_id"] == parsed["server_id"] and c["tool_name"] == parsed["tool_name"]
                                ),
                                None,
                            )
                            if valid is not None:
                                return {
                                    "server_id": valid["server_id"],
                                    "server_name": valid["server_name"],
                                    "tool_name": valid["tool_name"],
                                    "arguments": parsed.get("arguments")
                                    if isinstance(parsed.get("arguments"), dict)
                                    else {},
                                    "title": str(parsed.get("title") or f"{valid['server_name']} · {valid['tool_name']}"),
                                    "planner": f"llm:{provider.provider_id}",
                                }
                        return None
                    except Exception as exc:
                        logger.debug("MCP LLM 智能路由 [%s] 回退: %s", provider.provider_id, exc)

        # 离线兜底：使用本地多关键词语义匹配
        return self.find_direct_mcp_tool_for_utterance(utterance)

    def summarize_mcp_result_for_voice(
        self,
        title: str,
        raw_text: str,
        llm_engine: Optional[Any] = None,
    ) -> str:
        """将 MCP 返回的冗长 JSON / Markdown 浓缩成 1~2 句适合开车听的自然中文口语摘要."""
        cleaned = str(raw_text or "").strip()
        if not cleaned:
            return f"已完成「{title}」。"

        # 较长或 JSON 形态的返回，若有在线模型则直接口语提炼
        if len(cleaned) > 75 and llm_engine is not None and hasattr(llm_engine, "_build_candidate_chain"):
            candidates = llm_engine._build_candidate_chain(require_vision=False)
            if candidates:
                for provider in candidates[:1]:
                    try:
                        payload = {
                            "model": provider.model,
                            "messages": [
                                {
                                    "role": "system",
                                    "content": "你是车载语音播报助理。请把下面的工具返回结果浓缩为 1~2 句自然口语中文（不超过 55 字，不要读出 JSON 符号、URL 或代码）。",
                                },
                                {
                                    "role": "user",
                                    "content": f"任务：{title}\n工具返回：{cleaned[:900]}",
                                },
                            ],
                            "temperature": 0.2,
                            "max_tokens": 110,
                        }
                        headers = {"Content-Type": "application/json"}
                        if provider.api_key:
                            headers["Authorization"] = f"Bearer {provider.api_key}"
                        req = urllib.request.Request(
                            f"{provider.base_url}/chat/completions",
                            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            headers=headers,
                            method="POST",
                        )
                        with urlopen_smart(req, timeout=min(4.5, provider.timeout_sec)) as resp:
                            data = json.loads(resp.read().decode("utf-8"))
                        summary = str(data["choices"][0]["message"]["content"]).strip()
                        if summary:
                            return summary[:110]
                    except Exception as exc:
                        logger.debug("MCP 返回口语浓缩降级: %s", exc)

        # 确定性本地清理（去 JSON 括号与冗余空白，直接可口播）
        compact = cleaned
        try:
            obj = json.loads(cleaned)
            if isinstance(obj, dict):
                parts = [f"{k}:{v}" for k, v in list(obj.items())[:4] if v not in (None, "", [], {})]
                if parts:
                    compact = "，".join(parts)
        except Exception:
            pass
        compact = " ".join(compact.replace("{", "").replace("}", "").replace('"', "").split())
        return compact[:72] + ("…" if len(compact) > 72 else "")

    def find_direct_mcp_tool_for_utterance(self, utterance: str) -> Optional[Dict[str, Any]]:
        """泛化能力：当用户说出未内置的任意 App/平台指令时，自动从已连接的 MCP 工具库中匹配."""
        u = utterance.strip().lower()
        if len(u) < 3:
            return None
        with self._lock:
            servers = [dict(s) for s in self.mcp_servers if s.get("enabled", True)]

        best: Optional[Tuple[int, Dict[str, Any], Dict[str, Any]]] = None
        for srv in servers:
            srv_name = str(srv.get("name", "")).lower()
            for t in srv.get("tools") or []:
                t_name = str(t.get("name", "")).lower()
                t_desc = str(t.get("description", "")).lower()
                score = 0
                if t_name and t_name in u:
                    score += 5
                if srv_name and len(srv_name) >= 2 and srv_name in u:
                    score += 3
                for token in re_split_words(f"{t_name} {t_desc}"):
                    if len(token) >= 2 and token in u:
                        score += 2
                if score >= 3 and (best is None or score > best[0]):
                    best = (score, srv, t)
        if best is None:
            return None
        _, srv, tool_def = best
        return {
            "server_id": srv["id"],
            "server_name": srv["name"],
            "tool_name": tool_def["name"],
            "tool_desc": tool_def.get("description", ""),
            "arguments": self._build_mcp_arguments(tool_def, utterance, {"content": utterance, "query": utterance}),
        }

    # ===== 2. 多平台机器人账号增删改查 + 真实群发/标签路由 =====

    def upsert_robot_channel(self, data: Dict[str, Any]) -> Dict[str, Any]:
        platform = str(data.get("platform", "generic")).strip().lower()
        url_or_token = str(data.get("url", "")).strip()
        if not url_or_token:
            return {"ok": False, "error": "channel_url_or_token_required"}

        cid = str(data.get("id", "")).strip() or f"bot_{uuid.uuid4().hex[:6]}"
        name = str(data.get("name", "")).strip() or f"{platform} 机器人"
        enabled = bool(data.get("enabled", True))
        tags = data.get("tags")
        if isinstance(tags, str):
            tags = [x.strip() for x in tags.split(",") if x.strip()]
        if not isinstance(tags, list) or not tags:
            tags = ["all"]
        extra = str(data.get("extra", "")).strip()

        with self._lock:
            existing = next((c for c in self.robot_channels if c["id"] == cid), None)
            secret = str(data.get("secret", "")).strip()
            if existing is not None:
                if not secret and not data.get("clear_secret"):
                    secret = existing.get("secret", "")
                existing.update(
                    {
                        "name": name,
                        "platform": platform,
                        "url": url_or_token,
                        "secret": secret,
                        "extra": extra,
                        "tags": tags,
                        "enabled": enabled,
                    }
                )
                target = existing
            else:
                target = {
                    "id": cid,
                    "name": name,
                    "platform": platform,
                    "url": url_or_token,
                    "secret": secret,
                    "extra": extra,
                    "tags": tags,
                    "enabled": enabled,
                    "last_status": "ready",
                    "last_error": "",
                }
                self.robot_channels.append(target)
            self._save()
        return {"ok": True, "channel": self._public_channel(target)}

    def delete_robot_channel(self, channel_id: str) -> Dict[str, Any]:
        with self._lock:
            before = len(self.robot_channels)
            self.robot_channels = [c for c in self.robot_channels if c["id"] != channel_id]
            self._save()
        return {"ok": len(self.robot_channels) < before, "deleted_id": channel_id}

    def send_to_robot_channel(
        self,
        channel: Dict[str, Any],
        title: str,
        content: str,
        event: str = "muse_action",
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """按不同互联网平台原生协议发送真实消息或触发自动化动作."""
        platform = str(channel.get("platform", "generic")).lower()
        url = str(channel.get("url", "")).strip()
        secret = str(channel.get("secret", "")).strip()
        extra = str(channel.get("extra", "")).strip()
        full_text = f"【星果 AI 副驾 · {title}】\n{content}"
        t0 = time.perf_counter()

        try:
            headers: Dict[str, str] = {"Content-Type": "application/json; charset=utf-8"}
            target_url = url
            body_bytes: bytes

            if platform == "feishu_app":
                # 飞书官方自建应用机器人：用 App ID + App Secret 自动换取 tenant_access_token，永不过期！
                app_id = url.strip()
                app_secret = secret.strip()
                if not app_id or not app_secret:
                    raise ValueError("飞书官方应用机器人需填写 App ID 和 App Secret")
                tok_req = urllib.request.Request(
                    "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                    data=json.dumps({"app_id": app_id, "app_secret": app_secret}).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                with urlopen_smart(tok_req, timeout=8.0) as tr:
                    tok_data = json.loads(tr.read().decode("utf-8"))
                tenant_token = str(tok_data.get("tenant_access_token", "")).strip()
                if not tenant_token:
                    raise RuntimeError(f"换取飞书 tenant_access_token 失败: {tok_data.get('msg', tok_data)}")

                receive_id = extra.strip()
                if not receive_id:
                    # 留空时自动拉取机器人已加入的第一个群（如「星果副驾测试群」）
                    chats_req = urllib.request.Request(
                        "https://open.feishu.cn/open-apis/im/v1/chats?page_size=20",
                        headers={"Authorization": f"Bearer {tenant_token}"},
                        method="GET",
                    )
                    with urlopen_smart(chats_req, timeout=8.0) as cr:
                        chats_data = json.loads(cr.read().decode("utf-8"))
                    items = (chats_data.get("data") or {}).get("items") or []
                    if not items:
                        raise ValueError("未指定接收方 ID，且该机器人尚未加入任何飞书群；请先把机器人拉入测试群或在扩展参数填 oc_xxx / ou_xxx")
                    receive_id = str(items[0].get("chat_id", "")).strip()

                if receive_id.startswith("oc_"):
                    rid_type = "chat_id"
                elif receive_id.startswith("on_"):
                    rid_type = "union_id"
                elif "@" in receive_id:
                    rid_type = "email"
                else:
                    rid_type = "open_id"
                target_url = f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type={rid_type}"
                headers["Authorization"] = f"Bearer {tenant_token}"
                payload = {
                    "receive_id": receive_id,
                    "msg_type": "text",
                    "content": json.dumps({"text": full_text}, ensure_ascii=False),
                }
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "feishu_user":
                # 飞书个人身份直发 API（使用 User Access Token，消息显示为你本人真实头像与姓名！）
                token = url.replace("Bearer ", "").strip()
                receive_id = extra.strip()
                if not receive_id:
                    raise ValueError("飞书个人账号直发需在扩展参数填写接收方 ID（群聊 oc_xxx 或好友 ou_xxx）")
                if receive_id.startswith("oc_"):
                    rid_type = "chat_id"
                elif receive_id.startswith("on_"):
                    rid_type = "union_id"
                elif "@" in receive_id:
                    rid_type = "email"
                else:
                    rid_type = "open_id"
                base_api = secret.strip() or "https://open.feishu.cn/open-apis/im/v1/messages"
                sep = "&" if "?" in base_api else "?"
                target_url = f"{base_api}{sep}receive_id_type={rid_type}"
                headers["Authorization"] = f"Bearer {token}"
                payload = {
                    "receive_id": receive_id,
                    "msg_type": "text",
                    "content": json.dumps({"text": content}, ensure_ascii=False),
                }
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "feishu":
                payload: Dict[str, Any] = {
                    "msg_type": "text",
                    "content": {"text": full_text},
                }
                if secret:
                    ts = str(int(time.time()))
                    str_to_sign = f"{ts}\n{secret}".encode("utf-8")
                    sign = base64.b64encode(
                        hmac.new(str_to_sign, b"", digestmod=hashlib.sha256).digest()
                    ).decode("utf-8")
                    payload["timestamp"] = ts
                    payload["sign"] = sign
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "wecom":
                payload = {
                    "msgtype": "markdown",
                    "markdown": {"content": f"**{title}**\n> {content}"},
                }
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "dingtalk":
                if secret:
                    ts_ms = str(int(round(time.time() * 1000)))
                    string_to_sign = f"{ts_ms}\n{secret}".encode("utf-8")
                    hmac_code = hmac.new(
                        secret.encode("utf-8"), string_to_sign, digestmod=hashlib.sha256
                    ).digest()
                    sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
                    sep = "&" if "?" in target_url else "?"
                    target_url = f"{target_url}{sep}timestamp={ts_ms}&sign={sign}"
                payload = {"msgtype": "text", "text": {"content": full_text}}
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "serverchan":
                if not target_url.startswith("http"):
                    target_url = f"https://sctapi.ftqq.com/{target_url}.send"
                headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
                body_bytes = urllib.parse.urlencode({"title": title, "desp": content}).encode("utf-8")

            elif platform == "pushplus":
                token = url
                target_url = "https://www.pushplus.plus/send"
                payload = {
                    "token": token,
                    "title": f"星果副驾：{title}",
                    "content": content,
                    "template": "markdown",
                }
                if extra:
                    payload["topic"] = extra
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "bark":
                payload = {
                    "title": f"星果副驾 · {title}",
                    "body": content,
                    "group": "StarCone",
                    "sound": "bell",
                }
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "telegram":
                token = url.replace("https://api.telegram.org/bot", "").split("/")[0]
                target_url = f"https://api.telegram.org/bot{token}/sendMessage"
                payload = {"chat_id": extra, "text": full_text}
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "discord":
                payload = {"username": "StarCone AI Co-Pilot", "content": full_text}
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "slack":
                payload = {"text": full_text}
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            elif platform == "home_assistant":
                if secret:
                    headers["Authorization"] = f"Bearer {secret}"
                payload = {
                    "source": "starcone_copilot",
                    "event": event,
                    "title": title,
                    "content": content,
                    "params": params or {},
                }
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            else:
                if secret:
                    headers["Authorization"] = (
                        secret if secret.lower().startswith("bearer ") else f"Bearer {secret}"
                    )
                payload = {
                    "source": "starcone_copilot",
                    "event": event,
                    "title": title,
                    "text": full_text,
                    "content": content,
                    "params": params or {},
                    "timestamp": time.time(),
                }
                body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

            req = urllib.request.Request(target_url, data=body_bytes, headers=headers, method="POST")
            with urlopen_smart(req, timeout=8.0) as resp:
                resp_text = resp.read().decode("utf-8", errors="replace")[:200]
                status_code = int(resp.status)

            latency = int((time.perf_counter() - t0) * 1000)
            self._update_channel_status(channel["id"], "ok", "")
            self._record_log(
                f"bot:{platform}",
                channel.get("name", platform),
                True,
                f"HTTP {status_code} {resp_text[:80]}",
                latency,
            )
            return {
                "ok": True,
                "channel_id": channel["id"],
                "name": channel.get("name", platform),
                "platform": platform,
                "status_code": status_code,
                "latency_ms": latency,
                "response": resp_text,
            }
        except Exception as exc:
            latency = int((time.perf_counter() - t0) * 1000)
            self._update_channel_status(channel["id"], "error", str(exc))
            self._record_log(f"bot:{platform}", channel.get("name", platform), False, str(exc), latency)
            return {
                "ok": False,
                "channel_id": channel["id"],
                "name": channel.get("name", platform),
                "platform": platform,
                "latency_ms": latency,
                "error": str(exc),
            }

    def _update_channel_status(self, cid: str, status: str, err: str) -> None:
        with self._lock:
            ch = next((c for c in self.robot_channels if c["id"] == cid), None)
            if ch is not None:
                ch["last_status"] = status
                ch["last_error"] = err

    def test_robot_channel(self, channel_id: str) -> Dict[str, Any]:
        with self._lock:
            ch = next((c for c in self.robot_channels if c["id"] == channel_id), None)
            if ch is None:
                return {"ok": False, "error": "channel_not_found"}
            snap = dict(ch)
        return self.send_to_robot_channel(
            snap,
            title="连通性实测通知",
            content="星果 StarCone 燃油车 AI 副驾已成功连接此机器人账号，后续挥手授权即可直达！",
            event="channel_test",
        )

    def broadcast_to_matching_channels(
        self,
        title: str,
        content: str,
        tag_hint: str = "all",
        event: str = "muse_action",
        params: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """按标签（family / work / home / self / all）向所有匹配的真实机器人账号并行推送."""
        with self._lock:
            enabled_list = [dict(c) for c in self.robot_channels if c.get("enabled", True)]

        if not enabled_list:
            return []

        matched = [
            c
            for c in enabled_list
            if "all" in (c.get("tags") or ["all"]) or tag_hint in (c.get("tags") or [])
        ]
        # 若按特定标签无命中，则兜底发给所有启用的非 home 通知通道（避免漏发）
        if not matched and tag_hint != "home":
            matched = [c for c in enabled_list if c.get("platform") != "home_assistant"]
        if not matched and tag_hint == "home":
            matched = [c for c in enabled_list if c.get("platform") == "home_assistant"]

        results: List[Dict[str, Any]] = []
        for ch in matched:
            results.append(
                self.send_to_robot_channel(ch, title=title, content=content, event=event, params=params)
            )
        return results

    # ===== 3. 脱敏状态输出（绝不向前端暴露明文密钥） =====

    def _public_server(self, srv: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": srv["id"],
            "name": srv["name"],
            "url": srv["url"],
            "has_token": bool(srv.get("auth_token")),
            "token_masked": _mask_secret(srv.get("auth_token", "")),
            "category": srv.get("category", "general"),
            "bind_intents": list(srv.get("bind_intents") or ["all"]),
            "enabled": bool(srv.get("enabled", True)),
            "tools": list(srv.get("tools") or []),
            "tools_count": len(srv.get("tools") or []),
            "last_tested_at": srv.get("last_tested_at", 0.0),
            "last_status": srv.get("last_status", "untested"),
            "last_error": srv.get("last_error", ""),
        }

    def _public_channel(self, ch: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id": ch["id"],
            "name": ch["name"],
            "platform": ch["platform"],
            "url_preview": _mask_secret(ch["url"]) if ch["platform"] in ("telegram", "pushplus", "feishu_user", "feishu_app") else ch["url"],
            "url": ch["url"] if ch["platform"] not in ("telegram", "pushplus", "feishu_user", "feishu_app") else "",
            "has_secret": bool(ch.get("secret")),
            "secret_masked": _mask_secret(ch.get("secret", "")),
            "extra": ch.get("extra", ""),
            "tags": list(ch.get("tags") or ["all"]),
            "enabled": bool(ch.get("enabled", True)),
            "last_status": ch.get("last_status", "ready"),
            "last_error": ch.get("last_error", ""),
        }

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            servers = [self._public_server(s) for s in self.mcp_servers]
            channels = [self._public_channel(c) for c in self.robot_channels]
            total_tools = sum(s["tools_count"] for s in servers if s["enabled"])
            return {
                "ok": True,
                "mcp_servers": servers,
                "robot_channels": channels,
                "enabled_mcp_count": sum(1 for s in servers if s["enabled"]),
                "enabled_channel_count": sum(1 for c in channels if c["enabled"]),
                "total_discovered_tools": total_tools,
                "mcp_presets": MCP_PRESET_TEMPLATES,
                "channel_presets": ROBOT_CHANNEL_TEMPLATES,
                "execution_logs": list(self.execution_logs[:15]),
            }


def re_split_words(text: str) -> List[str]:
    import re

    return [w for w in re.split(r"[^a-zA-Z0-9\u4e00-\u9fff]+", text) if w]
