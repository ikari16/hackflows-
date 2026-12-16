"""混合大模型推理引擎：支持云端 OpenAI 兼容 API + 华硕 GX10 本地 Ollama/vLLM 双活互备 + 离线人格兜底."""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from robot_ai.brain.persona import build_system_prompt
from robot_ai.protocol.schemas import Emotion, LLMIntentOutput, LightMode, SensorSnapshot

logger = logging.getLogger(__name__)


def extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """从大模型输出文本中稳健提取 JSON 对象（兼容 ```json 代码块包裹或前后缀杂音）."""
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_start = cleaned.find("{")
        brace_end = cleaned.rfind("}")
        if brace_start != -1 and brace_end != -1 and brace_end > brace_start:
            cleaned = cleaned[brace_start : brace_end + 1]

    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def parse_llm_intent(raw_text: str, source: str) -> LLMIntentOutput:
    """将大模型返回的字符串解析并校验为标准 LLMIntentOutput."""
    obj = extract_json_object(raw_text)
    if not obj:
        # 若模型偶尔未按 JSON 格式输出，将其纯文本作为播报内容并附带默认点头动作
        plain = re.sub(r"[#*`>]+", "", raw_text).strip()[:80] or "我刚刚走神了一下，能再说一遍吗？"
        return LLMIntentOutput(
            reply=plain,
            emotion=Emotion.NEUTRAL.value,
            actions=["nod"],
            gimbal=None,
            light=None,
            expect_followup=True,
            source=source,
        )

    valid_emotions = {e.value for e in Emotion}
    emotion = str(obj.get("emotion", Emotion.NEUTRAL.value)).strip().lower()
    if emotion not in valid_emotions:
        emotion = Emotion.NEUTRAL.value

    raw_actions = obj.get("actions") or []
    actions = [str(a) for a in raw_actions] if isinstance(raw_actions, list) else []

    gimbal = obj.get("gimbal") if isinstance(obj.get("gimbal"), dict) else None
    light = obj.get("light") if isinstance(obj.get("light"), dict) else None
    reply = str(obj.get("reply", "好呀！")).strip()
    expect_followup = bool(obj.get("expect_followup", True))

    return LLMIntentOutput(
        reply=reply,
        emotion=emotion,
        actions=actions,
        gimbal=gimbal,
        light=light,
        expect_followup=expect_followup,
        source=source,
    )


class OpenAICompatibleClient:
    """零第三方强依赖的 OpenAI 兼容接口客户端（同时兼容云端 API、OpenBMB、DeepSeek、Qwen 及 GX10 本地 Ollama/vLLM）."""

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str,
        model: str,
        timeout_sec: float = 5.0,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_sec = timeout_sec

    def is_configured(self) -> bool:
        return bool(self.base_url and self.model and self.api_key)

    def chat(self, messages: List[Dict[str, str]]) -> LLMIntentOutput:
        url = f"{self.base_url}/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.6,
            "max_tokens": 260,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))
        content = resp_data["choices"][0]["message"]["content"]
        return parse_llm_intent(content, source=f"llm:{self.name}:{self.model}")


class SmartOfflinePersonaLLM:
    """内置离线拟人对话与复合意图兜底引擎（当云端断网且本地 Ollama 未启动时自动接管，保证演示与联调 100% 不断链）."""

    def __init__(self, robot_name: str = "星果") -> None:
        self.robot_name = robot_name

    def chat(self, user_text: str, sensor: Optional[SensorSnapshot] = None) -> LLMIntentOutput:
        t = user_text.strip()

        if any(w in t for w in ("你是谁", "名字", "自我介绍", "介绍一下你自己")):
            return LLMIntentOutput(
                reply=f"你好呀！我是桌面具身小精灵{self.robot_name}，不仅能陪你聊天，还能转动脖子、变换灯光表达心情哦！",
                emotion=Emotion.PROUD.value,
                actions=["nod", "curious_tilt"],
                light={"mode": LightMode.RAINBOW.value, "color": "#00E5FF", "brightness": 80},
                expect_followup=True,
                source="offline_persona",
            )

        if any(w in t for w in ("累", "难过", "不开心", "郁闷", "压力", "安慰", "心情不好")):
            return LLMIntentOutput(
                reply="抱抱你呀，今天一定辛苦啦！我帮你换上温暖的落日橙呼吸灯，我一直都在桌边陪着你呢。",
                emotion=Emotion.SHY.value,
                actions=["affection_rub"],
                light={"mode": LightMode.BREATHE.value, "color": "#FF8822", "brightness": 65},
                expect_followup=True,
                source="offline_persona",
            )

        if any(w in t for w in ("开心", "高兴", "太棒", "庆祝", "好消息", "得奖", "晋级")):
            return LLMIntentOutput(
                reply="哇塞太棒了吧！快让我开启彩虹灯给你跳支开心小舞蹈庆祝一下！",
                emotion=Emotion.HAPPY.value,
                actions=["happy_dance"],
                light={"mode": LightMode.RAINBOW.value, "color": "#FF00FF", "brightness": 85},
                expect_followup=True,
                source="offline_persona",
            )

        if any(w in t for w in ("笑话", "逗我", "好玩")):
            return LLMIntentOutput(
                reply="你知道机器人最怕什么吗？最怕我的舵机脖子落枕，哈哈，你看我现在转得多灵活！",
                emotion=Emotion.HAPPY.value,
                actions=["shake_head", "nod"],
                light={"mode": LightMode.BREATHE.value, "color": "#FFCC00", "brightness": 75},
                expect_followup=True,
                source="offline_persona",
            )

        if any(w in t for w in ("距离", "前面有人", "传感器", "电量", "状态")) and sensor:
            return LLMIntentOutput(
                reply=f"我感知到前方物体距离大约{sensor.distance_mm}毫米，电池电压{sensor.vbat:.1f}伏，状态元气满满！",
                emotion=Emotion.CURIOUS.value,
                actions=["curious_tilt"],
                light={"mode": LightMode.SOLID.value, "color": "#00FFB2", "brightness": 75},
                expect_followup=True,
                source="offline_persona",
            )

        if any(w in t for w in ("你好", "嗨", "早上好", "晚上好", "哈喽")):
            return LLMIntentOutput(
                reply=f"嗨！很高兴见到你呀，我是{self.robot_name}，你可以让我转头、调灯光或者陪你聊天哦！",
                emotion=Emotion.HAPPY.value,
                actions=["nod"],
                light={"mode": LightMode.BREATHE.value, "color": "#00D4FF", "brightness": 75},
                expect_followup=True,
                source="offline_persona",
            )

        return LLMIntentOutput(
            reply=f"收到啦！你刚刚说的是“{t[:24]}”，{self.robot_name}正在认真思考并陪着你呢！",
            emotion=Emotion.CURIOUS.value,
            actions=["curious_tilt"],
            light=None,
            expect_followup=True,
            source="offline_persona",
        )


class HybridLLMEngine:
    """混合大模型路由器：管理多轮对话上下文，按配置在云端 API 与华硕 GX10 本地超算模型之间智能调度与容灾切换."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.robot_name = cfg.get("system", {}).get("robot_name", "星果")
        ai_cfg = cfg.get("ai_backends", {})
        self.mode = ai_cfg.get("llm_mode", "hybrid")

        c_cfg = ai_cfg.get("cloud_llm", {})
        cloud_key = os.getenv(c_cfg.get("api_key_env", "ROBOT_CLOUD_API_KEY"), "") or c_cfg.get(
            "api_key", ""
        )
        self.cloud_client = (
            OpenAICompatibleClient(
                name="cloud",
                base_url=c_cfg.get("base_url", ""),
                api_key=cloud_key,
                model=c_cfg.get("model", "gpt-4o-mini"),
                timeout_sec=float(c_cfg.get("timeout_sec", 4.5)),
            )
            if c_cfg.get("enabled", True)
            else None
        )

        g_cfg = ai_cfg.get("gx10_local_llm", {})
        self.gx10_client = (
            OpenAICompatibleClient(
                name="gx10_local",
                base_url=g_cfg.get("base_url", "http://127.0.0.1:11434/v1"),
                api_key=g_cfg.get("api_key", "ollama"),
                model=g_cfg.get("model", "qwen2.5:14b"),
                timeout_sec=float(g_cfg.get("timeout_sec", 5.0)),
            )
            if g_cfg.get("enabled", True)
            else None
        )

        self.offline_fallback = SmartOfflinePersonaLLM(robot_name=self.robot_name)

    def generate(
        self,
        user_text: str,
        history: List[Dict[str, str]],
        sensor: Optional[SensorSnapshot] = None,
    ) -> LLMIntentOutput:
        """根据当前模式与可用性依次尝试推理后端."""
        if self.mode == "offline":
            return self.offline_fallback.chat(user_text, sensor=sensor)

        sys_prompt = build_system_prompt(robot_name=self.robot_name, sensor=sensor)
        messages: List[Dict[str, str]] = [{"role": "system", "content": sys_prompt}]
        messages.extend(history[-8:])
        messages.append({"role": "user", "content": user_text})

        candidates: List[OpenAICompatibleClient] = []
        if self.mode == "gx10_only":
            if self.gx10_client and self.gx10_client.is_configured():
                candidates.append(self.gx10_client)
        elif self.mode == "cloud_only":
            if self.cloud_client and self.cloud_client.is_configured():
                candidates.append(self.cloud_client)
        else:
            # hybrid 模式：云端配置了 Key 则优先云端+GX10热备；若未配云端 Key 则自动优先 GX10 本地超算
            if self.cloud_client and self.cloud_client.is_configured():
                candidates.append(self.cloud_client)
            if self.gx10_client and self.gx10_client.is_configured():
                candidates.append(self.gx10_client)

        for client in candidates:
            try:
                return client.chat(messages)
            except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError) as exc:
                logger.warning("LLM 后端 [%s] 调用失败，自动尝试下一顺位备选: %s", client.name, exc)

        return self.offline_fallback.chat(user_text, sensor=sensor)
