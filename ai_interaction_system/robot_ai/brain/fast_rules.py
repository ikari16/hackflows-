"""L0 毫秒级本地极速规则引擎：针对纯硬件控制与休眠指令实现 <5ms 零网络延迟响应."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from robot_ai.brain.action_compiler import COLOR_MAP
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
    "天气",
    "心情",
    "难过",
    "开心吗",
    "累了",
    "安慰",
    "觉得",
    "如果",
    "帮我想",
    "写一",
    "算一",
)

SLEEP_KEYWORDS = ("退下", "休息吧", "去睡觉", "进入休眠", "不用了谢谢", "拜拜", "再见")


class FastRuleMatcher:
    """L0 快反意图匹配器，支持单指令与“控灯+控云台”复合口令直接解析."""

    def match(
        self,
        text: str,
        current_brightness: int = 70,
    ) -> Optional[LLMIntentOutput]:
        cleaned = text.strip()
        if not cleaned:
            return None

        # 1. 休眠/退下指令
        if any(k in cleaned for k in SLEEP_KEYWORDS) and len(cleaned) <= 12:
            return LLMIntentOutput(
                reply="好嘞，那我先低头休息一会儿，有需要随时叫我哦！",
                emotion=Emotion.SLEEPY.value,
                actions=["sleep_bow"],
                light={"mode": LightMode.OFF.value, "color": "#000000", "brightness": 0},
                expect_followup=False,
                source="fast_rule:sleep",
            )

        # 若带有明显闲聊/情感/问答特征，交给大模型处理
        if any(k in cleaned for k in CHAT_GUARD_KEYWORDS):
            return None

        actions: List[str] = []
        gimbal: Optional[Dict[str, Any]] = None
        light: Optional[Dict[str, Any]] = None
        reply_parts: List[str] = []
        emotion = Emotion.HAPPY.value

        # 2. 解析灯光快反意图
        if any(w in cleaned for w in ("关灯", "关闭灯光", "把灯关", "熄灯", "灭灯")):
            light = {"mode": LightMode.OFF.value, "color": "#000000", "brightness": 0}
            reply_parts.append("灯光已经关掉啦")
        else:
            matched_color: Optional[str] = None
            # 优先匹配较长的颜色词（如“薄荷绿”、“落日橙”）
            for cname in sorted(COLOR_MAP.keys(), key=len, reverse=True):
                if re.fullmatch(r"[a-z]+", cname):
                    continue
                if cname in cleaned and ("灯" in cleaned or "色" in cleaned or "亮" in cleaned or "光" in cleaned):
                    matched_color = cname
                    break

            has_light_word = any(
                w in cleaned
                for w in ("开灯", "打开灯", "把灯打开", "呼吸灯", "闪烁", "彩虹灯", "流光灯", "调亮", "亮一点", "调暗", "暗一点")
            )

            if matched_color or has_light_word:
                mode = LightMode.SOLID.value
                if "彩虹" in cleaned or "流光" in cleaned or "炫彩" in cleaned:
                    mode = LightMode.RAINBOW.value
                elif "呼吸" in cleaned:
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
                    reply_parts.append("炫彩彩虹灯安排上啦")
                elif matched_color:
                    reply_parts.append(f"已为你切换成{matched_color}灯光")
                elif "调亮" in cleaned or "亮一点" in cleaned:
                    reply_parts.append("灯光调亮啦")
                elif "调暗" in cleaned or "暗一点" in cleaned:
                    reply_parts.append("灯光调柔和啦")
                else:
                    reply_parts.append("灯光打开啦")

        # 3. 解析云台精确角度或方向快反意图
        # 支持：“向左转30度”、“向右转25度”、“抬头20度”、“低头15度”、“水平转到120度”
        rel_left = re.search(r"(?:向左|往左)[转看偏]?(\d{1,3})\s*度", cleaned)
        rel_right = re.search(r"(?:向右|往右)[转看偏]?(\d{1,3})\s*度", cleaned)
        rel_up = re.search(r"(?:抬头|向上|往上)[转看仰]?(\d{1,3})\s*度", cleaned)
        rel_down = re.search(r"(?:低头|向下|往下)[转看俯]?(\d{1,3})\s*度", cleaned)
        abs_yaw = re.search(r"(?:水平|云台|转到)(\d{2,3})\s*度", cleaned)

        if rel_left or rel_right or rel_up or rel_down:
            dy = 0
            dp = 0
            if rel_left:
                dy += int(rel_left.group(1))
                reply_parts.append(f"向左转{rel_left.group(1)}度")
            if rel_right:
                dy -= int(rel_right.group(1))
                reply_parts.append(f"向右转{rel_right.group(1)}度")
            if rel_up:
                dp += int(rel_up.group(1))
                reply_parts.append(f"抬头{rel_up.group(1)}度")
            if rel_down:
                dp -= int(rel_down.group(1))
                reply_parts.append(f"低头{rel_down.group(1)}度")
            gimbal = {"delta_yaw": dy, "delta_pitch": dp, "speed": 100}
            emotion = Emotion.CURIOUS.value
        elif abs_yaw:
            target_yaw = int(abs_yaw.group(1))
            gimbal = {"yaw": target_yaw, "pitch": 90, "speed": 100}
            reply_parts.append(f"云台已转到{target_yaw}度位置")
            emotion = Emotion.CURIOUS.value
        else:
            # 语义方向与肢体动作词
            if any(w in cleaned for w in ("向左看", "往左看", "向左转", "往左转", "看左边", "左边看看")):
                actions.append("look_left")
                reply_parts.append("我往左边看喽")
                emotion = Emotion.CURIOUS.value
            elif any(w in cleaned for w in ("向右看", "往右看", "向右转", "往右转", "看右边", "右边看看")):
                actions.append("look_right")
                reply_parts.append("我往右边瞅瞅")
                emotion = Emotion.CURIOUS.value

            if any(w in cleaned for w in ("抬头", "往上看", "向上看", "看上面", "仰头")):
                actions.append("look_up")
                reply_parts.append("抬起头看上面啦")
                emotion = Emotion.CURIOUS.value
            elif any(w in cleaned for w in ("低头", "往下看", "向下看", "看下面")):
                actions.append("look_down")
                reply_parts.append("低下头看看桌面")

            if any(w in cleaned for w in ("归中", "回正", "看正前", "看前面", "看我", "转回来", "复位")):
                actions.append("reset")
                reply_parts.append("已回正看向你啦")

            if any(w in cleaned for w in ("点头", "点点头", "点个头")):
                actions.append("nod")
                reply_parts.append("乖巧点头")
            if any(w in cleaned for w in ("摇头", "摇摇头", "摇个头")):
                actions.append("shake_head")
                reply_parts.append("摇摇头")
            if any(w in cleaned for w in ("跳个舞", "扭一扭", "开心一点", "动一动")):
                actions.append("happy_dance")
                reply_parts.append("给你扭一段开心小舞蹈")
            if any(w in cleaned for w in ("环顾四周", "到处看看", "巡视一下", "四周看看")):
                actions.append("scan_around")
                reply_parts.append("我来环顾四周巡视一圈")
                emotion = Emotion.CURIOUS.value

        # 只有确实提取到了纯控制意图，且原句长度适中（避免误拦截含动作词的长段对话）时才由 L0 直接返回
        if (actions or gimbal or light) and len(cleaned) <= 28:
            reply = "好嘞，" + "，".join(reply_parts) + "！"
            return LLMIntentOutput(
                reply=reply,
                emotion=emotion,
                actions=actions,
                gimbal=gimbal,
                light=light,
                expect_followup=True,
                source="fast_rule:control",
            )

        return None
