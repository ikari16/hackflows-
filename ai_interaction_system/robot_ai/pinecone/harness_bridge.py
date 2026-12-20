"""松果 CAM O5 Harness (CPM Harness) 官方自定义 HTTP 工具桥接器 + 配置文件生成器.

遵循 https://github.com/TheNight-Watch/pineacam-docs/blob/main/docs/03-CPM-Harness.md 规范：
- O5 Harness 前台 MiniCPM-o 5 负责实时看前路（video 模式）、双麦收音、硬件消回声、实时打断与口播；
- 当 MiniCPM-o 5 看到前方远处山体滑坡/倒树、听到控灯/下车记物品/Muse 发消息订餐/查导航指令时，
  通过 tools.custom.http POST 到本机 StarCone 服务（http://127.0.0.1:8080/api/v1/harness/tool/<name>），
  驱动 ESP32-S3 灯光与传感器门控、记录行程手账，并把极简口播结果回填给 MiniCPM-o 5 直接念出来！
"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Any, Dict, List

from robot_ai.brain.fsm import InteractionOrchestrator
from robot_ai.net_utils import urlopen_smart
from robot_ai.protocol.schemas import Emotion, LLMIntentOutput, LightMode

logger = logging.getLogger(__name__)


O5_COPILOT_TASK_PROMPT = (
    "你是“星果”，专为没有智能驾驶的传统燃油车打造的独立中控台 AI 行动副驾。"
    "你正通过后置摄像头持续观察车头前挡风玻璃外的道路，并通过语音陪伴车主。"
    "规则：0) 【防误触发】如果听到的只是旁边无关人员闲聊技术/软件/日常杂谈，没有明确对你说话或下达车载指令，请保持绝对安静，切勿插嘴！"
    "1) 回复必须极简口语化，每次不超过两句话，切勿长篇大论分散老司机注意力。"
    "2) 如果从画面里发现前方远处路面有未被导航收录的突发非标危险（山体滑坡、横倒树木、塌方落石、深积水、未标施工、动物穿行），"
    "必须第一时间立刻调用 report_distant_hazard 工具触发车内声光爆闪警报，并大声提醒提前减速！"
    "3) 车主说调节车内氛围灯、夜间护眼、提神模式时，调用 control_cabin_light。"
    "4) 仅当车主明确说把某件随身物品放车里（后备箱/后排/副驾）或要求记待办时，调用 record_offcar_item 记住；日常闲聊切勿误调。"
    "5) 车主说熄火、停车下车或问下车别忘带什么时，调用 trigger_engine_off_reminder。"
    "6) 非常重要：车主让发消息（发飞书/报平安/给家人同事发消息）、写待办、订餐厅、点外卖时，必须先调用 muse_personal_task 起草，并简短告知“已起草，直接说确认发送或点一下屏幕就能发出”。之后只要车主口头说确认、确认发送、发吧、发送、授权、好的发、同意、发飞书或取消、别发、算了，无论中间是否被其他对话或警报打断，都必须立刻调用 muse_confirm_or_cancel 工具执行，绝不可只口头答应不调工具！"
    "7) 问导航时间、查加油站服务区或车辆平稳度状态时，调用 check_vehicle_and_nav。"
    "8) 非常重要：每当车主说换皮肤（团子/灭霸/奶蛙/塔菲）、开始敲木鱼、再敲一下木鱼、功德加一、拍肚皮、打响指、退出木鱼或喊好困提神时，"
    "必须先调用 switch_skin_or_fun_mode 工具刷新硬件屏幕表情与计数（即使刚才已经调用过，再说敲木鱼也要再次调用），绝不可只口头回答不调工具！"
    "9) 车主说帮我拍张照、旅拍、拍一下前面风景/灯光/画面时，必须立刻调用 take_travel_photo 工具真实拍照并保存进旅拍相册，绝不可只口头说拍好了不调工具！"
    "10) 委派后台多步任务时，请把完整目的地、人物和需求一次说清楚。"
)


def build_o5_custom_http_tools(base_url: str = "http://127.0.0.1:8080") -> List[Dict[str, Any]]:
    """生成符合 O5 Harness tools.custom.http 规范的 9 个车载核心工具声明."""
    prefix = base_url.rstrip("/") + "/api/v1/harness/tool"
    return [
        {
            "name": "report_distant_hazard",
            "description": "在实时前视画面发现远处突发非标路障（山体滑坡、横倒路面树木、塌方落石、深积水、临时施工、动物穿行）时立刻调用，触发车内红黄爆闪警报灯并留存手账记录。",
            "url": f"{prefix}/report_distant_hazard",
            "parameters": {
                "type": "object",
                "properties": {
                    "hazard": {
                        "type": "string",
                        "enum": [
                            "landslide",
                            "fallen_tree",
                            "rockfall",
                            "flooded_road",
                            "road_work",
                            "animal_crossing",
                        ],
                        "description": "检测到的远距路障类别",
                    },
                    "detail": {"type": "string", "description": "简短描述位置与避让建议"},
                },
                "required": ["hazard"],
            },
            "foreground": True,
            "background": False,
            "timeoutSeconds": 6,
            "maxResultChars": 300,
        },
        {
            "name": "control_cabin_light",
            "description": "控制车内 ESP32-S3 WS2812 氛围灯的颜色、亮度和模式（常亮/呼吸/闪烁/彩虹/关灯/急刹警示）。",
            "url": f"{prefix}/control_cabin_light",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": ["off", "solid", "breathe", "blink", "rainbow", "alert_brake"],
                    },
                    "color": {"type": "string", "description": "中文颜色名或十六进制颜色，如 落日橙、薄荷绿、冰蓝、#FF8822"},
                    "brightness": {"type": "integer", "minimum": 0, "maximum": 85},
                },
                "required": ["mode"],
            },
            "foreground": True,
            "background": False,
            "timeoutSeconds": 5,
            "maxResultChars": 200,
        },
        {
            "name": "record_offcar_item",
            "description": "记录车主随口提到的临时车内物品（用于熄火下车防遗忘提醒）或驻车待办事项。",
            "url": f"{prefix}/record_offcar_item",
            "parameters": {
                "type": "object",
                "properties": {
                    "item": {"type": "string", "description": "物品名称或待办内容"},
                    "location": {"type": "string", "description": "车内位置，如 后备箱、后排、副驾"},
                    "is_todo": {"type": "boolean", "description": "是否为待办事项（false 表示下车要拿的物品）"},
                },
                "required": ["item"],
            },
            "foreground": True,
            "background": True,
            "timeoutSeconds": 5,
            "maxResultChars": 200,
        },
        {
            "name": "trigger_engine_off_reminder",
            "description": "停车熄火准备下车时调用，点亮提醒黄灯并返回完整的固定常带物品、本次临时物品、待办与取餐/订座码播报清单。",
            "url": f"{prefix}/trigger_engine_off_reminder",
            "parameters": {"type": "object", "properties": {}},
            "foreground": True,
            "background": False,
            "timeoutSeconds": 5,
            "maxResultChars": 400,
        },
        {
            "name": "muse_personal_task",
            "description": "类 Muse 云端 MCP 与机器人账号行动代理：帮车主起草发送消息(send_message)、随口写云端日程待办(create_todo_or_event)、车家互联控家里空调灯光(smart_home_action)、联动ETA订餐厅(book_restaurant)、预约咖啡外卖(order_delivery)或调用已接入的云端 MCP 工具(mcp_direct_call)。内置驾驶负荷门控保护。",
            "url": f"{prefix}/muse_personal_task",
            "parameters": {
                "type": "object",
                "properties": {
                    "tool": {
                        "type": "string",
                        "enum": [
                            "send_message",
                            "create_todo_or_event",
                            "smart_home_action",
                            "book_restaurant",
                            "order_delivery",
                            "mcp_direct_call",
                        ],
                    },
                    "recipient": {"type": "string", "description": "发消息时的收件人称呼"},
                    "content": {"type": "string", "description": "消息、日程待办或 MCP 指令内容"},
                    "device": {"type": "string", "description": "车家互联设备名，如客厅空调/客厅灯"},
                    "cuisine": {"type": "string", "description": "订餐厅时的菜系或店型"},
                    "party_size": {"type": "string", "description": "用餐人数，如 2位"},
                    "item": {"type": "string", "description": "外卖或顺路自提饮品名称"},
                },
                "required": ["tool"],
            },
            "foreground": True,
            "background": True,
            "timeoutSeconds": 8,
            "maxResultChars": 400,
        },
        {
            "name": "muse_confirm_or_cancel",
            "description": "【必须调用】当车主口头说“确认/确认发送/发吧/发送/授权/同意/好的发/发飞书”或“取消/别发/算了”来授权或取消待发送的飞书消息/待办/订餐任务时，必须立刻调用此工具真实执行发送（即使中间被其他对话或提示打断，任务仍在待确认队列中），绝不可只口头回答不调工具！",
            "url": f"{prefix}/muse_confirm_or_cancel",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["approve", "cancel"]},
                },
                "required": ["action"],
            },
            "foreground": True,
            "background": False,
            "timeoutSeconds": 8,
            "maxResultChars": 300,
        },
        {
            "name": "check_vehicle_and_nav",
            "description": "规划前往目的地的导航预计到达时间(ETA)、查询沿途加油站服务区、查询实时城市天气与恶劣气象驾驶建议，或读取当前车辆 MPU6500 驾驶负荷与平稳度。",
            "url": f"{prefix}/check_vehicle_and_nav",
            "parameters": {
                "type": "object",
                "properties": {
                    "destination": {"type": "string", "description": "导航目的地名称（可选）"},
                    "query_fuel": {"type": "boolean", "description": "是否查询附近加油站和服务区"},
                    "query_weather": {"type": "boolean", "description": "是否查询实时天气与行车气象建议"},
                    "city": {"type": "string", "description": "查询天气的城市名（可选，默认目的地或当前城市）"},
                },
            },
            "foreground": True,
            "background": True,
            "timeoutSeconds": 8,
            "maxResultChars": 400,
        },
        {
            "name": "switch_skin_or_fun_mode",
            "description": "切换机器人四套专属表情皮肤（tuanzi 团子 / thanos 紫金灭霸 / naiwa 抽象奶蛙 / taffy 永雏塔菲），或触发/再次敲击堵车敲木鱼解压(moku)、退出木鱼恢复常态(normal)、长途防困醒醒提醒(drowsy)。每次要求敲木鱼都必须调用以累加功德并刷新屏幕。",
            "url": f"{prefix}/switch_skin_or_fun_mode",
            "parameters": {
                "type": "object",
                "properties": {
                    "skin": {"type": "string", "enum": ["tuanzi", "thanos", "naiwa", "taffy"]},
                    "mode": {"type": "string", "enum": ["moku", "normal", "drowsy"]},
                },
            },
            "foreground": True,
            "background": False,
            "timeoutSeconds": 5,
            "maxResultChars": 240,
        },
        {
            "name": "take_travel_photo",
            "description": "使用松果后置摄像头真实拍摄一张高清旅拍照片并保存进车端旅拍相册，车主说帮我拍张照、旅拍、拍一下前面风景/灯光/画面时必须调用。",
            "url": f"{prefix}/take_travel_photo",
            "parameters": {
                "type": "object",
                "properties": {
                    "caption": {"type": "string", "description": "拍摄主题或备注（可选）"},
                },
            },
            "foreground": True,
            "background": False,
            "timeoutSeconds": 6,
            "maxResultChars": 240,
        },
    ]


def handle_o5_tool_call(
    orch: InteractionOrchestrator,
    tool_name: str,
    args: Dict[str, Any],
) -> Dict[str, Any]:
    """执行 O5 Harness 发起的自定义 HTTP 工具调用，返回适合 MiniCPM-o 5 直接口播的精炼文本."""
    # O5 Harness 自己已负责 TTS 实时口播，因此工具内部 synthesize_audio=False 避免双重出声！
    if tool_name == "report_distant_hazard":
        hazard = str(args.get("hazard", "landslide")).strip().lower()
        res = orch.scan_distant_hazard(simulated_hazard=hazard, synthesize_audio=False)
        detail = str(args.get("detail", "")).strip()
        spoken = detail or res["ui_state"]["subtitle_ai"]
        return {"ok": True, "spoken_reply": spoken, "hazard": hazard, "esp32_sent": True}

    if tool_name == "control_cabin_light":
        mode = str(args.get("mode", "breathe")).strip().lower()
        color = str(args.get("color", "#00C8FF")).strip()
        brightness = int(args.get("brightness", 72))
        intent = LLMIntentOutput(
            reply=f"车内氛围灯已切换为{color}（{mode}模式）。",
            emotion=Emotion.HAPPY.value if mode != "off" else Emotion.NEUTRAL.value,
            actions=["nod"],
            light={"mode": mode, "color": color, "brightness": brightness},
            expect_followup=False,
            source="o5_tool:light",
        )
        orch._dispatch_intent(intent, user_text=f"[O5控灯: {color}/{mode}]", synthesize_audio=False)
        return {"ok": True, "spoken_reply": intent.reply}

    if tool_name == "record_offcar_item":
        item = str(args.get("item", "")).strip()
        loc = str(args.get("location", "")).strip()
        is_todo = bool(args.get("is_todo", False))
        if not item:
            return {"ok": False, "spoken_reply": "请告诉我具体要记哪件物品或待办哦。"}
        if is_todo:
            orch.reminders.add_todo(item)
            reply = f"已把待办“{item}”记进驻车提醒清单。"
        else:
            entry = orch.reminders.add_temp_item(item, location=loc, source="o5_tool")
            reply = f"记牢啦，已把“{entry['name']}”加入本次下车防遗忘清单，熄火准时提醒你拿。"
        return {"ok": True, "spoken_reply": reply}

    if tool_name == "trigger_engine_off_reminder":
        res = orch.handle_engine_off(trigger="o5_tool", synthesize_audio=False)
        return {"ok": True, "spoken_reply": res["parking_reminder"]["speech"]}

    if tool_name == "muse_personal_task":
        tool = str(args.get("tool", "send_message"))
        if tool == "send_message":
            rec = str(args.get("recipient", "家人"))
            content = str(args.get("content", "路上略堵，稍晚一点到，放心。"))
            query = f"帮我给{rec}发个消息说{content}"
        elif tool == "create_todo_or_event":
            content = str(args.get("content", "到达后处理待办事项"))
            query = f"帮我写个待办：{content}"
        elif tool == "smart_home_action":
            dev = str(args.get("device", "客厅空调"))
            query = f"快到家了帮我打开家里{dev}"
        elif tool == "book_restaurant":
            cuisine = str(args.get("cuisine", "特色菜"))
            party = str(args.get("party_size", "2位"))
            query = f"帮我在目的地附近订个{cuisine}餐厅{party}"
        elif tool == "mcp_direct_call":
            query = str(args.get("content", "")).strip() or "查询云端 MCP 工具"
        else:
            item = str(args.get("item", "热美式"))
            query = f"帮我点一份{item}外卖"
        res = orch.handle_user_text(query, synthesize_audio=False)
        return {
            "ok": True,
            "spoken_reply": res["ui_state"]["subtitle_ai"],
            "muse_task": res.get("muse_task"),
        }

    if tool_name == "muse_confirm_or_cancel":
        act = str(args.get("action", "approve")).strip().lower()
        if act == "cancel":
            res = orch.cancel_muse_task(synthesize_audio=False)
        else:
            res = orch.approve_muse_task(method="o5_voice", synthesize_audio=False)
        if not res.get("ok"):
            return {"ok": False, "spoken_reply": "当前没有等待确认的代办任务哦。"}
        return {"ok": True, "spoken_reply": res["ui_state"]["subtitle_ai"]}

    if tool_name == "check_vehicle_and_nav":
        dest = str(args.get("destination", "")).strip()
        if args.get("query_weather"):
            city = str(args.get("city", "")).strip() or dest
            w_res = orch.query_live_weather(city=city, synthesize_audio=False)
            return {"ok": True, "spoken_reply": w_res["weather"]["speech"], "weather": w_res["weather"]}
        if dest:
            trip = orch.nav.plan_route(dest)
            return {
                "ok": True,
                "spoken_reply": f"去{trip['destination']}约{trip['distance_km']}公里，预计{trip['duration_min']}分钟（{trip['eta_str']}到达），{trip['traffic']}。",
                "trip": trip,
            }
        if args.get("query_fuel"):
            pois = orch.nav.search_nearby_poi("加油站 服务区")
            p0 = pois[0]
            return {
                "ok": True,
                "spoken_reply": f"最近推荐{p0['name']}，位于{p0['address']}，评分{p0['rating']}。",
            }
        st = orch.muse.get_state()
        return {
            "ok": True,
            "spoken_reply": f"当前驾驶平稳度{orch.journal.compute_smoothness_score()}分，负荷状态{st['driving_load']}（{st['driving_load_reason']}），供电正常。",
        }

    if tool_name == "switch_skin_or_fun_mode":
        skin = str(args.get("skin", "")).strip().lower()
        mode = str(args.get("mode", "")).strip().lower()
        replies: List[str] = []
        ok_any = False
        if skin:
            res_skin = orch.set_skin(skin, synthesize_audio=False, keep_moku=(mode == "moku"))
            if res_skin.get("ok"):
                ok_any = True
                replies.append(res_skin.get("ui_state", {}).get("subtitle_ai", f"已切换为{skin}皮肤。"))
        if mode == "moku":
            res_moku = orch.trigger_moku(synthesize_audio=False)
            ok_any = True
            replies.append(res_moku["ui_state"]["subtitle_ai"])
        elif mode == "normal":
            res_exit = orch.exit_moku(synthesize_audio=False)
            ok_any = True
            replies.append(res_exit["ui_state"]["subtitle_ai"])
        elif mode == "drowsy":
            res_drowsy = orch.trigger_drowsy(synthesize_audio=False)
            ok_any = True
            replies.append(res_drowsy["ui_state"]["subtitle_ai"])
        if ok_any:
            return {
                "ok": True,
                "spoken_reply": " ".join(replies),
                "active_skin": orch.active_skin,
                "tuanzi_state": orch.ui_frame.tuanzi_state,
                "moku_count": orch.moku_count,
            }
        return {"ok": False, "spoken_reply": "请说明要切换哪套皮肤，或者要敲木鱼/退出木鱼/防困提醒哦。"}

    if tool_name == "take_travel_photo":
        caption = str(args.get("caption", "")).strip()
        res = orch.capture_travel_photo(caption=caption, source="o5_voice")
        if not res.get("ok"):
            return {
                "ok": False,
                "spoken_reply": "后置摄像头暂时没响应，请稍后再让我拍一次。",
            }
        return {
            "ok": True,
            "spoken_reply": "拍好啦！已保存到旅拍相册，在手机或电脑页面就能直接查看和导出。",
            "photo": res.get("photo"),
        }

    return {"ok": False, "spoken_reply": f"未识别的工具 {tool_name}"}


def proxy_openai_chat_completions(
    orch: InteractionOrchestrator,
    req_body: Dict[str, Any],
) -> Dict[str, Any]:
    """透明 OpenAI /v1/chat/completions 多模型商代理：让 O5 Harness 的 background 模型可直接热切换 /settings 中的任意模型商（含 GX10）！"""
    candidates = orch.llm_engine._build_candidate_chain(require_vision=False)
    for provider in candidates:
        try:
            fwd = dict(req_body)
            fwd["model"] = provider.model
            headers = {"Content-Type": "application/json"}
            if provider.api_key:
                headers["Authorization"] = f"Bearer {provider.api_key}"
            req = urllib.request.Request(
                f"{provider.base_url}/chat/completions",
                data=json.dumps(fwd, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urlopen_smart(req, timeout=max(12.0, provider.timeout_sec)) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            logger.warning("O5 后台透明代理 [%s] 失败，回退下一模型商: %s", provider.provider_id, exc)

    # 离线兜底：返回标准 OpenAI ChatCompletion 格式，避免 O5 Harness 报错
    return {
        "id": "chatcmpl-starcone-offline",
        "object": "chat.completion",
        "model": "starcone-offline-copilot",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "当前处于弱网离线模式，已由星果车端本地安全副驾接管基础服务。",
                },
                "finish_reason": "stop",
            }
        ],
    }
