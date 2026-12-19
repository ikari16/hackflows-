"""L0 毫秒级本地极速规则引擎：针对车内控灯、屏幕视线互动、静音与休眠实现 <5ms 断网可用快反."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from robot_ai.brain.action_compiler import COLOR_MAP
from robot_ai.brain.persona import is_vision_query
from robot_ai.protocol.schemas import Emotion, LLMIntentOutput, LightMode

# 包含开放问答、情感倾诉或复杂聊天特征的词，交给大模型深度理解，不走 L0 硬规则截胡
CHAT_GUARD_KEYWORDS = (
    "为什么",
    "怎么",
    "是什么",
    "是谁",
    "介绍",
    "讲个",
    "故事",
    "笑话",
    "段子",
    "天气",
    "心情",
    "难过",
    "开心吗",
    "累了",
    "犯困",
    "好困",
    "安慰",
    "堵车",
    "觉得",
    "如果",
    "帮我想",
    "写一",
    "算一",
)

SLEEP_KEYWORDS = ("退下", "休息吧", "去睡觉", "进入休眠", "闭嘴", "安静一会儿", "拜拜", "再见")


class FastRuleMatcher:
    """L0 快反意图匹配器（进隧道/地库无网时依然 100% 秒响）."""

    def match(
        self,
        text: str,
        current_brightness: int = 70,
    ) -> Optional[LLMIntentOutput]:
        cleaned = text.strip()
        if not cleaned:
            return None

        # 视觉看前路指令一律交给多模态管线处理
        if is_vision_query(cleaned):
            return None

        # 1. 休眠/安静模式
        if any(k in cleaned for k in SLEEP_KEYWORDS) and len(cleaned) <= 12:
            return LLMIntentOutput(
                reply="好嘞，那我先眯眼省电待机，开车专心看路，有事随时叫我！",
                emotion=Emotion.SLEEPY.value,
                actions=["sleep_bow"],
                light={"mode": LightMode.OFF.value, "color": "#000000", "brightness": 0},
                expect_followup=False,
                source="fast_rule:sleep",
            )

        # 带有明显闲聊/情感/问答特征时交由大模型处理
        if any(k in cleaned for k in CHAT_GUARD_KEYWORDS):
            return None

        actions: List[str] = []
        light: Optional[Dict[str, Any]] = None
        reply_parts: List[str] = []
        emotion = Emotion.HAPPY.value

        # 2. 解析车内 WS2812 氛围灯控制
        if any(w in cleaned for w in ("关灯", "关闭灯光", "把灯关", "熄灯", "灭灯")):
            light = {"mode": LightMode.OFF.value, "color": "#000000", "brightness": 0}
            reply_parts.append("氛围灯已经关掉啦")
        elif any(w in cleaned for w in ("夜间模式", "护眼模式", "防刺眼")):
            light = {"mode": LightMode.BREATHE.value, "color": "落日橙", "brightness": 28}
            reply_parts.append("已切换夜间柔和护眼氛围灯")
            emotion = Emotion.SHY.value
        elif any(w in cleaned for w in ("提神模式", "防困模式", "防困提醒", "精神一点", "好困", "犯困", "打瞌睡")):
            light = {"mode": LightMode.BLINK.value, "color": "冰蓝", "brightness": 85}
            actions.append("shake_head")
            reply_parts.append("别打瞌睡啦，醒醒！冰蓝提神灯已点亮")
            emotion = Emotion.DROWSY.value
        else:
            matched_color: Optional[str] = None
            for cname in sorted(COLOR_MAP.keys(), key=len, reverse=True):
                if re.fullmatch(r"[a-z]+", cname):
                    continue
                if cname in cleaned and ("灯" in cleaned or "色" in cleaned or "亮" in cleaned or "光" in cleaned):
                    matched_color = cname
                    break

            has_light_word = any(
                w in cleaned
                for w in (
                    "开灯",
                    "打开灯",
                    "把灯打开",
                    "呼吸灯",
                    "闪烁",
                    "彩虹灯",
                    "流光灯",
                    "氛围灯",
                    "调亮",
                    "亮一点",
                    "调暗",
                    "暗一点",
                )
            )

            if matched_color or has_light_word:
                mode = LightMode.SOLID.value
                if "彩虹" in cleaned or "流光" in cleaned or "炫彩" in cleaned:
                    mode = LightMode.RAINBOW.value
                elif "呼吸" in cleaned or "氛围" in cleaned:
                    mode = LightMode.BREATHE.value
                elif "闪" in cleaned:
                    mode = LightMode.BLINK.value
                elif matched_color:
                    mode = LightMode.BREATHE.value

                brightness = current_brightness if current_brightness > 0 else 70
                if any(w in cleaned for w in ("调亮", "亮一点", "最亮")):
                    brightness = min(85, brightness + 25)
                elif any(w in cleaned for w in ("调暗", "暗一点", "柔和")):
                    brightness = max(20, brightness - 25)

                color_str = matched_color or "天蓝"
                light = {
                    "mode": mode,
                    "color": color_str,
                    "brightness": brightness,
                }
                if mode == LightMode.RAINBOW.value:
                    reply_parts.append("车内炫彩彩虹灯安排上啦")
                elif matched_color:
                    reply_parts.append(f"已为你切换成{matched_color}氛围灯")
                elif "调亮" in cleaned or "亮一点" in cleaned:
                    reply_parts.append("氛围灯调亮啦")
                elif "调暗" in cleaned or "暗一点" in cleaned:
                    reply_parts.append("氛围灯调柔和啦")
                else:
                    reply_parts.append("车内氛围灯打开啦")

        # 3. 屏幕拟人视线与动效快反（替代物理云台转头）
        if any(w in cleaned for w in ("看我", "看主驾", "向左看", "往左看", "看左边")):
            actions.append("look_left")
            reply_parts.append("眼睛转向主驾看着你啦")
            emotion = Emotion.CURIOUS.value
        elif any(w in cleaned for w in ("看副驾", "向右看", "往右看", "看右边")):
            actions.append("look_right")
            reply_parts.append("大眼睛瞄向副驾那边喽")
            emotion = Emotion.CURIOUS.value

        if any(w in cleaned for w in ("抬头", "往上看", "向上看")):
            actions.append("look_up")
            reply_parts.append("抬头望望天窗")
            emotion = Emotion.CURIOUS.value
        elif any(w in cleaned for w in ("低头", "往下看", "向下看")):
            actions.append("look_down")
            reply_parts.append("低头瞅瞅中控台")

        if any(w in cleaned for w in ("归中", "回正", "看正前", "看前面", "复位")):
            actions.append("idle")
            reply_parts.append("目光已回正")

        if any(w in cleaned for w in ("点头", "点点头", "点个头")):
            actions.append("nod")
            reply_parts.append("乖巧点头")
        if any(w in cleaned for w in ("摇头", "摇摇头", "摇个头")):
            actions.append("shake_head")
            reply_parts.append("摇摇头")
        if any(w in cleaned for w in ("跳个舞", "扭一扭", "开心一点", "动一动", "卖个萌")):
            actions.append("happy_dance")
            reply_parts.append("给你表演个中控台开心摇摆")

        if (actions or light) and len(cleaned) <= 28:
            reply = "好嘞，" + "，".join(reply_parts) + "！"
            return LLMIntentOutput(
                reply=reply,
                emotion=emotion,
                actions=actions,
                light=light,
                expect_followup=True,
                source="fast_rule:control",
            )

        return None
