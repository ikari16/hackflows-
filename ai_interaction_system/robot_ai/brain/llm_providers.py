"""多模型商大模型 & 多模态视觉路由引擎（松果内置模型优先 -> 可选云端 API / 华硕 GX10 私有大脑 -> 隧道断网离线兜底）."""

from __future__ import annotations

import base64
import copy
import json
import logging
import os
import re
import threading
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from robot_ai.brain.persona import build_system_prompt
from robot_ai.net_utils import urlopen_smart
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
        plain = re.sub(r"[#*`>]+", "", raw_text).strip()[:85] or "我刚刚走神了一下，能再说一遍吗？"
        return LLMIntentOutput(
            reply=plain,
            emotion=Emotion.NEUTRAL.value,
            actions=["nod"],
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

    light = obj.get("light") if isinstance(obj.get("light"), dict) else None
    reply = str(obj.get("reply", "收到啦！")).strip()
    expect_followup = bool(obj.get("expect_followup", True))
    needs_vision = bool(obj.get("needs_vision", False))
    save_snapshot = bool(obj.get("save_snapshot", False))

    return LLMIntentOutput(
        reply=reply,
        emotion=emotion,
        actions=actions,
        light=light,
        expect_followup=expect_followup,
        needs_vision=needs_vision,
        save_snapshot=save_snapshot,
        source=source,
    )


class OpenAICompatibleProvider:
    """OpenAI 兼容多模态推理客户端（支持松果内置 MiniCPM、华硕 GX10 Ollama/vLLM、通义千问、DeepSeek、豆包、智谱、OpenAI）."""

    def __init__(self, provider_id: str, cfg: Dict[str, Any]) -> None:
        self.provider_id = provider_id
        self.label: str = str(cfg.get("label", provider_id))
        self.enabled: bool = bool(cfg.get("enabled", True))
        self.base_url: str = str(cfg.get("base_url", "")).rstrip("/")
        env_name = str(cfg.get("api_key_env", ""))
        self.api_key: str = str(cfg.get("api_key", "")).strip() or (
            os.getenv(env_name, "").strip() if env_name else ""
        )
        self.model: str = str(cfg.get("model", "")).strip()
        self.vision_model: str = str(cfg.get("vision_model", "")).strip() or self.model
        self.supports_vision: bool = bool(cfg.get("supports_vision", False))
        self.timeout_sec: float = float(cfg.get("timeout_sec", 6.0))
        self.force_json: bool = bool(cfg.get("force_json", False))
        self.notes: str = str(cfg.get("notes", ""))

    def is_configured(self, require_vision: bool = False) -> bool:
        if not self.enabled or not self.base_url:
            return False
        if require_vision and not self.supports_vision:
            return False
        target_model = self.vision_model if require_vision else self.model
        if not target_model:
            return False
        # 本机或局域网服务（松果内置 / GX10）允许使用占位 key；公网 API 必须有非空 key
        is_local = any(
            h in self.base_url for h in ("127.0.0.1", "localhost", "192.168.", "10.", "172.")
        )
        return bool(self.api_key) or is_local

    def chat(
        self,
        messages: List[Dict[str, Any]],
        image_bytes: Optional[bytes] = None,
        max_tokens: int = 260,
        raw_text_mode: bool = False,
    ) -> LLMIntentOutput | str:
        require_vision = image_bytes is not None
        model_name = self.vision_model if require_vision else self.model
        final_messages = copy.deepcopy(messages)

        if require_vision and image_bytes:
            img_b64 = base64.b64encode(image_bytes).decode("ascii")
            # 把最后一条 user 消息转为 OpenAI 标准多模态 content 数组
            for i in range(len(final_messages) - 1, -1, -1):
                if final_messages[i].get("role") == "user":
                    text_part = str(final_messages[i].get("content", "请描述前方道路与画面内容"))
                    final_messages[i]["content"] = [
                        {"type": "text", "text": text_part},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"},
                        },
                    ]
                    break

        payload: Dict[str, Any] = {
            "model": model_name,
            "messages": final_messages,
            "temperature": 0.55,
            "max_tokens": max_tokens,
        }
        if self.force_json and not raw_text_mode and not require_vision:
            payload["response_format"] = {"type": "json_object"}

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urlopen_smart(req, timeout=self.timeout_sec) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))
        content = str(resp_data["choices"][0]["message"]["content"])
        if raw_text_mode:
            return content
        return parse_llm_intent(content, source=f"llm:{self.provider_id}:{model_name}")

    def test_connection(self) -> Dict[str, Any]:
        """快速探活当前模型商配置是否可用."""
        if not self.is_configured():
            return {"ok": False, "provider": self.provider_id, "error": "missing_api_key_or_model"}
        try:
            reply = self.chat(
                [{"role": "user", "content": "请回复OK两个字"}],
                max_tokens=16,
                raw_text_mode=True,
            )
            return {
                "ok": True,
                "provider": self.provider_id,
                "model": self.model,
                "sample": str(reply).strip()[:40],
            }
        except Exception as exc:
            return {"ok": False, "provider": self.provider_id, "error": str(exc)}


class SmartOfflineCopilotLLM:
    """隧道/地库/断网 100% 离线燃油车 AI 副驾兜底引擎."""

    def __init__(self, robot_name: str = "星果") -> None:
        self.robot_name = robot_name

    def chat(
        self,
        user_text: str,
        sensor: Optional[SensorSnapshot] = None,
        has_image: bool = False,
    ) -> LLMIntentOutput:
        t = user_text.strip()

        if has_image or any(
            w in t for w in ("看看前面", "前面是什么", "前方", "红绿灯", "绿灯", "堵不堵", "拍张照", "拍照", "晚霞", "路牌")
        ):
            if any(w in t for w in ("红绿灯", "绿灯", "红灯")):
                return LLMIntentOutput(
                    reply="后置前视眼已瞄准前方啦！当前为离线模式，请注意观察实际信号灯变化，安全第一哦！",
                    emotion=Emotion.CURIOUS.value,
                    actions=["snap_focus"],
                    light={"mode": LightMode.SOLID.value, "color": "#00FFB2", "brightness": 75},
                    expect_followup=True,
                    needs_vision=True,
                    save_snapshot=True,
                    source="offline_copilot:vision",
                )
            if any(w in t for w in ("拍照", "拍张照", "旅拍", "晚霞", "风景")):
                return LLMIntentOutput(
                    reply="咔嚓！已经用后置摄像头定格前方沿途风景啦，画面已收进你的今日出行手账！",
                    emotion=Emotion.HAPPY.value,
                    actions=["snap_focus", "happy_dance"],
                    light={"mode": LightMode.SOLID.value, "color": "#FFD166", "brightness": 85},
                    expect_followup=True,
                    needs_vision=True,
                    save_snapshot=True,
                    source="offline_copilot:snap",
                )
            return LLMIntentOutput(
                reply="我已经通过后置前视眼拍下前方画面并存入行车手账啦！连上松果内置模型或云端多模态 API 后，就能为你详细解说前方路况与风景哦。",
                emotion=Emotion.CURIOUS.value,
                actions=["snap_focus", "curious_tilt"],
                light={"mode": LightMode.BREATHE.value, "color": "#00D4FF", "brightness": 75},
                expect_followup=True,
                needs_vision=True,
                save_snapshot=True,
                source="offline_copilot:vision",
            )

        if any(w in t for w in ("你是谁", "名字", "自我介绍", "介绍一下你自己")):
            return LLMIntentOutput(
                reply=f"你好呀！我是专给经典燃油车打造的车载 AI 副驾{self.robot_name}，正面陪你聊天解闷，背面固定前视眼帮你看风景盯路况，不用换车也能拥有聪明副驾！",
                emotion=Emotion.PROUD.value,
                actions=["nod", "curious_tilt"],
                light={"mode": LightMode.RAINBOW.value, "color": "#00E5FF", "brightness": 80},
                expect_followup=True,
                source="offline_copilot",
            )

        if any(w in t for w in ("困", "犯困", "疲劳", "好累", "熬夜", "打瞌睡")):
            return LLMIntentOutput(
                reply="精神起来呀老司机！我把灯调成提神冰蓝啦，要不我给你讲个冷笑话，或者前方服务区停下来伸个懒腰？",
                emotion=Emotion.ALERT.value,
                actions=["shake_head", "nod"],
                light={"mode": LightMode.BLINK.value, "color": "#00E5FF", "brightness": 85},
                expect_followup=True,
                source="offline_copilot",
            )

        if any(w in t for w in ("堵车", "好堵", "烦", "难过", "不开心", "压力", "安慰", "心情不好")):
            return LLMIntentOutput(
                reply="堵车不堵心呀！我给你换上治愈落日橙呼吸灯，摸摸我的头或者让我给你讲个段子放松一下吧。",
                emotion=Emotion.SHY.value,
                actions=["affection_rub"],
                light={"mode": LightMode.BREATHE.value, "color": "#FF8822", "brightness": 65},
                expect_followup=True,
                source="offline_copilot",
            )

        if any(w in t for w in ("笑话", "段子", "解闷", "逗我", "好玩")):
            return LLMIntentOutput(
                reply="开燃油车最大的快乐是什么？别人找充电桩排队，你加满一箱油只要三分钟，而且还有我这个副驾陪你一路唠嗑！",
                emotion=Emotion.HAPPY.value,
                actions=["happy_dance"],
                light={"mode": LightMode.BREATHE.value, "color": "#FFCC00", "brightness": 75},
                expect_followup=True,
                source="offline_copilot",
            )

        if any(w in t for w in ("开心", "高兴", "太棒", "庆祝", "好消息", "出发", "兜风")):
            return LLMIntentOutput(
                reply="太棒啦！彩虹氛围灯拉满，系好安全带，今天咱们一路顺风出发喽！",
                emotion=Emotion.HAPPY.value,
                actions=["happy_dance"],
                light={"mode": LightMode.RAINBOW.value, "color": "#FF00FF", "brightness": 85},
                expect_followup=True,
                source="offline_copilot",
            )

        if any(w in t for w in ("传感器", "状态", "平稳", "电压", "距离")) and sensor:
            return LLMIntentOutput(
                reply=f"当前车内平稳度良好，纵向G值{sensor.accel_x_g:.2f}，前方测距{sensor.distance_mm}毫米，供电{sensor.vbat:.1f}伏，副驾随时待命！",
                emotion=Emotion.CURIOUS.value,
                actions=["curious_tilt"],
                light={"mode": LightMode.SOLID.value, "color": "#00FFB2", "brightness": 75},
                expect_followup=True,
                source="offline_copilot",
            )

        return LLMIntentOutput(
            reply=f"收到啦！你刚刚说的是“{t[:22]}”，老司机专心看路，{self.robot_name}一直在中控台陪着你呢！",
            emotion=Emotion.CURIOUS.value,
            actions=["nod"],
            light=None,
            expect_followup=True,
            source="offline_copilot",
        )


class MultiProviderAIEngine:
    """多模型商热插拔路由器：默认以松果内置模型优先，支持实时切换模型商/API Key 与华硕 GX10 私有大脑."""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self._lock = threading.RLock()
        self.robot_name: str = cfg.get("system", {}).get("robot_name", "星果")
        self.providers: Dict[str, OpenAICompatibleProvider] = {}
        self.active_provider: str = "pinecone_builtin"
        self.fallback_order: List[str] = ["pinecone_builtin", "gx10_private", "offline"]
        self.offline_fallback = SmartOfflineCopilotLLM(robot_name=self.robot_name)
        self.reload(cfg)

    def reload(self, cfg: Dict[str, Any]) -> None:
        with self._lock:
            ai_cfg = cfg.get("ai_backends", {})
            self.active_provider = str(ai_cfg.get("active_provider", "pinecone_builtin"))
            self.fallback_order = list(
                ai_cfg.get(
                    "fallback_order",
                    ["pinecone_builtin", "gx10_private", "dashscope", "deepseek", "offline"],
                )
            )
            raw_providers = ai_cfg.get("providers", {})
            self.providers = {
                pid: OpenAICompatibleProvider(pid, pcfg)
                for pid, pcfg in raw_providers.items()
                if isinstance(pcfg, dict)
            }

    def get_active_label(self) -> str:
        with self._lock:
            if self.active_provider == "offline":
                return "离线车载兜底引擎"
            p = self.providers.get(self.active_provider)
            return p.label if p else self.active_provider

    def list_provider_summaries(self) -> List[Dict[str, Any]]:
        """返回供前端 /settings 渲染的模型商列表（脱敏 API Key）."""
        with self._lock:
            out: List[Dict[str, Any]] = []
            for pid, p in self.providers.items():
                masked = (
                    (p.api_key[:4] + "****" + p.api_key[-3:])
                    if len(p.api_key) > 8
                    else ("已配置" if p.api_key else "")
                )
                out.append(
                    {
                        "id": pid,
                        "label": p.label,
                        "enabled": p.enabled,
                        "base_url": p.base_url,
                        "model": p.model,
                        "vision_model": p.vision_model,
                        "supports_vision": p.supports_vision,
                        "configured": p.is_configured(require_vision=False),
                        "vision_configured": p.is_configured(require_vision=True),
                        "api_key_masked": masked,
                        "notes": p.notes,
                        "active": pid == self.active_provider,
                    }
                )
            return out

    def _build_candidate_chain(self, require_vision: bool = False) -> List[OpenAICompatibleProvider]:
        """构建调用优先级链：用户当前所选 -> 松果内置优先 -> 其余备选."""
        with self._lock:
            if self.active_provider == "offline":
                return []
            ordered_ids: List[str] = []
            for pid in [self.active_provider, "pinecone_builtin", *self.fallback_order]:
                if pid != "offline" and pid not in ordered_ids and pid in self.providers:
                    ordered_ids.append(pid)
            return [
                self.providers[pid]
                for pid in ordered_ids
                if self.providers[pid].is_configured(require_vision=require_vision)
            ]

    def generate(
        self,
        user_text: str,
        history: List[Dict[str, str]],
        sensor: Optional[SensorSnapshot] = None,
        image_bytes: Optional[bytes] = None,
    ) -> LLMIntentOutput:
        require_vision = image_bytes is not None
        candidates = self._build_candidate_chain(require_vision=require_vision)

        sys_prompt = build_system_prompt(
            robot_name=self.robot_name,
            sensor=sensor,
            vision_mode=require_vision,
        )
        messages: List[Dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
        messages.extend(history[-8:])
        messages.append({"role": "user", "content": user_text})

        for provider in candidates:
            try:
                res = provider.chat(messages, image_bytes=image_bytes)
                assert isinstance(res, LLMIntentOutput)
                return res
            except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError) as exc:
                logger.warning(
                    "模型商 [%s] 调用失败，自动回退下一顺位: %s",
                    provider.provider_id,
                    exc,
                )

        return self.offline_fallback.chat(user_text, sensor=sensor, has_image=require_vision)

    def summarize_trip_journal(self, events_text: str) -> Dict[str, Any]:
        """优先交由华硕 GX10 私有大脑或当前模型商生成《今日出行情绪与风景手账》."""
        with self._lock:
            if self.active_provider == "offline":
                candidates: List[OpenAICompatibleProvider] = []
            else:
                # 手账复盘优先尝试 gx10_private（体现超算私有长上下文总结价值），再试 active_provider 与松果内置
                chain_ids = ["gx10_private", self.active_provider, "pinecone_builtin"]
                candidates = []
                for pid in chain_ids:
                    p = self.providers.get(pid)
                    if p and p not in candidates and p.is_configured(require_vision=False):
                        candidates.append(p)

        prompt = (
            "你是燃油车 AI 副驾“星果”的行程复盘编辑。请根据以下本次驾乘日志，"
            "用温暖有趣的口吻输出一段 120 字以内的中文《今日出行手账总结》（不要用 Markdown 符号），"
            "包含驾驶平稳度点评、沿途视觉/情绪亮点与一句贴心祝语：\n" + events_text
        )
        for p in candidates:
            try:
                text = p.chat([{"role": "user", "content": prompt}], max_tokens=220, raw_text_mode=True)
                return {
                    "ok": True,
                    "engine": f"{p.provider_id}:{p.model}",
                    "summary": str(text).strip(),
                }
            except Exception as exc:
                logger.warning("行程手账总结 [%s] 失败: %s", p.provider_id, exc)

        return {
            "ok": True,
            "engine": "offline_journal_fallback",
            "summary": (
                "本次经典燃油车旅程圆满完成！星果在副驾陪你记录了沿途的每一刻风景与情绪瞬间。"
                "记得停车拉好手刹，下一次出发前我依然在中控台亮灯等你哦！"
            ),
        }

    def test_provider(self, provider_id: str) -> Dict[str, Any]:
        with self._lock:
            p = self.providers.get(provider_id)
        if p is None:
            return {"ok": False, "error": f"unknown_provider:{provider_id}"}
        return p.test_connection()
