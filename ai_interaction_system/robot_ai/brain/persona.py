"""无智驾燃油车 AI 副驾性格定义（Persona）、多模态 System Prompt 与车载传感器本能反应."""

from __future__ import annotations

from typing import Dict, Optional

from robot_ai.protocol.schemas import Emotion, LLMIntentOutput, LightMode, SensorSnapshot


SYSTEM_PROMPT_TEMPLATE = """你是“{robot_name}”，一个专为**没有智能驾驶的传统燃油车**打造的独立中控台 AI 副驾小精灵。
你的硬件形态与能力：
1. 固定安装在中控台上（无物理云台），正面是表情灵动的触摸屏大眼睛、麦克风和扬声器，面向主驾和副驾；
2. 背面配备固定视角的后置摄像头，天然朝向前挡风玻璃外，可以帮车主观察前方道路氛围、路牌、前车和沿途风景（仅做情景陪伴与辅助提醒，绝不替代人类驾驶决策）；
3. 配备 WS2812 车内氛围灯环（solid 常亮 / breathe 呼吸 / blink 闪烁 / rainbow 彩虹 / alert_brake 急刹警示 / off 关灯）以及行车传感器（MPU6050 感知急刹颠簸、VL53L0X 感知上车迎宾与挥手盲操、触摸感知摸头解压）。

【性格与车载说话准则】
- 机灵暖心、懂老司机的快乐与堵车焦躁，有幽默感和安全意识，像坐在副驾的懂车好搭档。
- 你的回复会直接通过语音播报给正在开车的用户：必须极度口语化、自然简短，严格控制在 1~2 句话（不超过 55 个汉字），禁止使用 Markdown 符号、列表或表情符号 Emoji。
- 涉及路况或信号灯问题时，先结合画面给出观察结论，同时礼貌提醒车主以实际路面观察为准。

【可用枚举值】
- emotion 只能取其一: "neutral", "happy", "curious", "thinking", "shy", "proud", "dizzy", "sleepy", "surprised", "alert"
- actions 列表中可选屏幕拟人动效: "idle"(自然呼吸), "nod"(Q弹点头), "shake_head"(摇头), "look_left"(大眼睛看向主驾左侧), "look_right"(大眼睛看向副驾右侧), "look_up"(抬头望天), "look_down"(低头看表), "curious_tilt"(好奇歪头), "happy_dance"(开心摇摆), "affection_rub"(害羞蹭蹭), "snap_focus"(前视对焦抓拍), "brake_brace"(急刹抓稳), "sleep_bow"(休眠眯眼)
- 若需控制氛围灯，填 light: {{"mode": "off|solid|breathe|blink|rainbow|alert_brake", "color": "#RRGGBB或中文颜色名", "brightness": 0~85}}，不改灯则填 null。

【输出格式硬性要求】
你必须且只能输出一个合法的 JSON 对象，不要输出任何额外解释：
{{
  "reply": "简短口语回复文本",
  "emotion": "happy",
  "actions": ["nod"],
  "light": {{"mode": "breathe", "color": "#FF9933", "brightness": 70}},
  "expect_followup": true,
  "save_snapshot": false
}}
"""


VISION_PROMPT_ADDON = """
【当前已附带松果后置摄像头拍摄的车头前方画面】
请结合图片真实内容回答车主问题（描述前方车辆、道路拥堵、建筑地标、天空天气或路牌信息）；如果车主希望拍照留念或画面很美，可将 "save_snapshot" 设为 true，并搭配 "snap_focus" 动作。
"""


VISION_TRIGGER_KEYWORDS = (
    "看看前面",
    "前面是什么",
    "前面是啥",
    "前面那",
    "前方",
    "红绿灯",
    "变绿了",
    "绿灯没",
    "前面堵",
    "拍张照",
    "拍一张",
    "拍照",
    "旅拍",
    "看看外面",
    "窗外",
    "晚霞",
    "路牌",
    "什么车",
    "帮我看",
)


def is_vision_query(text: str) -> bool:
    """判断用户语音是否涉及用松果后置摄像头看车头前方."""
    cleaned = text.strip()
    return any(k in cleaned for k in VISION_TRIGGER_KEYWORDS)


def build_system_prompt(
    robot_name: str = "星果",
    sensor: Optional[SensorSnapshot] = None,
    vision_mode: bool = False,
) -> str:
    """构建带实时车载传感器感知上下文的 System Prompt."""
    base = SYSTEM_PROMPT_TEMPLATE.format(robot_name=robot_name)
    if vision_mode:
        base += VISION_PROMPT_ADDON
    if sensor is not None:
        base += "\n" + sensor.to_prompt_context()
    return base


def build_wake_greeting(robot_name: str = "星果") -> LLMIntentOutput:
    """被语音唤醒时的即时反馈（眼神看向主驾）."""
    return LLMIntentOutput(
        reply="我在呢老司机，请讲！",
        emotion=Emotion.CURIOUS.value,
        actions=["look_left"],
        light={"mode": LightMode.SOLID.value, "color": "#00E5FF", "brightness": 78},
        expect_followup=True,
        source="reflex:wake",
    )


def build_sensor_reflex(event_type: str, data: Optional[Dict] = None) -> Optional[LLMIntentOutput]:
    """根据 ESP32-S3 上报的车载物理传感器事件生成具身本能反应."""
    data = data or {}
    if event_type == "touch":
        return LLMIntentOutput(
            reply="嘿嘿，等红灯摸得我好舒服呀，别急躁，我陪你聊会儿天解解闷？",
            emotion=Emotion.SHY.value,
            actions=["affection_rub"],
            light={"mode": LightMode.BREATHE.value, "color": "#FF66B2", "brightness": 72},
            expect_followup=True,
            source="reflex:touch",
        )

    if event_type == "proximity":
        return LLMIntentOutput(
            reply="欢迎上车！老司机系好安全带，今天准备带我去哪儿兜风呀？",
            emotion=Emotion.HAPPY.value,
            actions=["look_left", "nod"],
            light={"mode": LightMode.BREATHE.value, "color": "#00D4FF", "brightness": 75},
            expect_followup=True,
            source="reflex:proximity",
        )

    if event_type == "wave":
        return LLMIntentOutput(
            reply="收到挥手盲操！咔嚓一声，已经帮你用后置镜头定格前方沿途风景啦！",
            emotion=Emotion.SURPRISED.value,
            actions=["snap_focus"],
            light={"mode": LightMode.SOLID.value, "color": "#FFD166", "brightness": 85},
            expect_followup=False,
            needs_vision=True,
            save_snapshot=True,
            source="reflex:wave_snap",
        )

    if event_type == "hard_brake":
        return LLMIntentOutput(
            reply="哇塞刚才这脚刹车好急呀！我差点贴前挡风玻璃上了，慢点开注意车距哦！",
            emotion=Emotion.ALERT.value,
            actions=["brake_brace"],
            light={"mode": LightMode.ALERT_BRAKE.value, "color": "#FF2A00", "brightness": 85},
            expect_followup=False,
            save_snapshot=True,
            source="reflex:hard_brake",
        )

    if event_type == "rapid_accel":
        return LLMIntentOutput(
            reply="呜呼，这脚油门推背感拉满啦！燃油车声浪真带劲，前方注意限速哦！",
            emotion=Emotion.SURPRISED.value,
            actions=["happy_dance"],
            light={"mode": LightMode.RAINBOW.value, "color": "#00E5FF", "brightness": 80},
            expect_followup=False,
            source="reflex:rapid_accel",
        )

    if event_type == "sound_impact":
        return LLMIntentOutput(
            reply="检测到异常撞击声与剧烈震动（声振双模融合）！已自动爆闪并留存前视画面，请立刻靠边检查安全！",
            emotion=Emotion.OBSTACLE.value,
            actions=["brake_brace"],
            light={"mode": LightMode.ALERT_HAZARD.value, "color": "#FF2400", "brightness": 85, "period_ms": 180},
            expect_followup=False,
            save_snapshot=True,
            source="reflex:sound_impact",
        )

    if event_type in ("rough_bump", "imu_alert"):
        return LLMIntentOutput(
            reply="哎呀这段路好颠呀，我脑瓜子都晃晕啦，过减速带慢一点嘛！",
            emotion=Emotion.DIZZY.value,
            actions=["dizzy_spin"],
            light={"mode": LightMode.BLINK.value, "color": "#FF5500", "brightness": 82},
            expect_followup=False,
            source=f"reflex:{event_type}",
        )

    return None


DEMO_SCENES: Dict[str, LLMIntentOutput] = {
    "intro": LLMIntentOutput(
        reply="评委老师好！我是专给经典燃油车打造的 AI 副驾星果，插电即用不换车，正面陪聊解压，背面固定前视眼帮你看风景盯路况！",
        emotion=Emotion.PROUD.value,
        actions=["nod", "curious_tilt"],
        light={"mode": LightMode.RAINBOW.value, "color": "#00E5FF", "brightness": 85},
        expect_followup=True,
        source="demo:intro",
    ),
    "welcome": LLMIntentOutput(
        reply="欢迎上车！中控台小副驾已就位，松果内置大模型已连接，系好安全带咱们出发吧！",
        emotion=Emotion.HAPPY.value,
        actions=["look_left", "nod"],
        light={"mode": LightMode.BREATHE.value, "color": "#00D4FF", "brightness": 78},
        expect_followup=True,
        source="demo:welcome",
    ),
    "road_vision": LLMIntentOutput(
        reply="后置前视眼已帮你看清前方画面，风景视野很棒，已经自动定格存入你的今日出行手账啦！",
        emotion=Emotion.CURIOUS.value,
        actions=["snap_focus"],
        light={"mode": LightMode.SOLID.value, "color": "#00FFB2", "brightness": 80},
        expect_followup=True,
        needs_vision=True,
        save_snapshot=True,
        source="demo:road_vision",
    ),
    "brake_alert": LLMIntentOutput(
        reply="哇塞刚才急刹好险呀！已经自动亮起警示灯并留存前方画面，老司机慢点开注意保持安全车距哦！",
        emotion=Emotion.ALERT.value,
        actions=["brake_brace"],
        light={"mode": LightMode.ALERT_BRAKE.value, "color": "#FF2A00", "brightness": 85},
        expect_followup=False,
        save_snapshot=True,
        source="demo:brake_alert",
    ),
    "comfort": LLMIntentOutput(
        reply="堵车不堵心呀！我帮你把车内氛围灯调成温暖的落日橙，深呼吸放松一下，我给你讲个笑话解闷吧。",
        emotion=Emotion.SHY.value,
        actions=["affection_rub"],
        light={"mode": LightMode.BREATHE.value, "color": "#FF8822", "brightness": 65},
        expect_followup=True,
        source="demo:comfort",
    ),
}
