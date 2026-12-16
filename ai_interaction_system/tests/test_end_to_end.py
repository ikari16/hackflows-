"""全链路单元测试与三端协同端到端集成测试套件."""

from __future__ import annotations

import array
import base64
import json
import math
import sys
import unittest
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.action_compiler import ActionCompiler, parse_color_to_rgb
from robot_ai.brain.fast_rules import FastRuleMatcher
from robot_ai.brain.fsm import InteractionOrchestrator
from robot_ai.brain.llm_providers import parse_llm_intent
from robot_ai.brain.server import GX10BrainServer
from robot_ai.config_loader import load_config
from robot_ai.hardware.transport import SimulatedEsp32Transport
from robot_ai.pinecone.client import PineconeVoiceClient
from robot_ai.pinecone.ui_server import PineconeUIServer
from robot_ai.pinecone.wake_vad import EnergyVADSegmenter, WakeWordEngine
from robot_ai.protocol.schemas import LLMIntentOutput, RobotState


class TestActionCompilerAndSafety(unittest.TestCase):
    """验证 AI 意图转标准动作指令编译器与 MG90S 舵机防堵转安全限幅."""

    def setUp(self) -> None:
        self.cfg = load_config()
        self.compiler = ActionCompiler(self.cfg["hardware"])

    def test_mg90s_angle_and_brightness_clamping(self) -> None:
        """越界舵机角度（如 Yaw=240, Pitch=-20）与超高亮度必须被强制钳位到机械安全区间."""
        unsafe_intent = LLMIntentOutput(
            reply="测试越界限幅",
            gimbal={"yaw": 240, "pitch": -20, "speed": 999},
            light={"mode": "solid", "color": "薄荷绿", "brightness": 100},
        )
        frame = self.compiler.compile(unsafe_intent)
        self.assertIsNotNone(frame.keyframes)
        kf = frame.keyframes[0]
        self.assertEqual(kf.yaw, 160)
        self.assertEqual(kf.pitch, 50)
        self.assertEqual(kf.speed, 180)
        self.assertIsNotNone(frame.light)
        self.assertEqual(frame.light.brightness, 85)
        self.assertEqual(frame.light.rgb, [60, 255, 170])

    def test_semantic_macro_expansion_and_json_line(self) -> None:
        """语义动作宏（如 nod 点头）应正确展开为多帧平滑关键帧并输出单行 JSON Lines."""
        intent = LLMIntentOutput(
            reply="好呀，我点点头！",
            emotion="happy",
            actions=["nod"],
            light={"mode": "breathe", "color": "#FF8800", "brightness": 70},
        )
        frame = self.compiler.compile(intent)
        self.assertEqual(len(frame.keyframes), 4)
        line = frame.to_json_line()
        self.assertTrue(line.endswith("\n"))
        self.assertEqual(line.count("\n"), 1)
        parsed = json.loads(line)
        self.assertEqual(parsed["v"], 1)
        self.assertEqual(parsed["light"]["rgb"], [255, 136, 0])

    def test_color_parsing_variants(self) -> None:
        self.assertEqual(parse_color_to_rgb("#00FF80"), (0, 255, 128))
        self.assertEqual(parse_color_to_rgb("紫色"), (175, 50, 255))
        self.assertEqual(parse_color_to_rgb([300, -5, 120]), (255, 0, 120))


class TestFastRulesAndLLMParser(unittest.TestCase):
    """验证 L0 极速快反规则与大模型 JSON 容错解析."""

    def test_compound_light_and_gimbal_fast_rule(self) -> None:
        matcher = FastRuleMatcher()
        res = matcher.match("把灯调成紫色并向右看")
        self.assertIsNotNone(res)
        self.assertEqual(res.source, "fast_rule:control")
        self.assertIn("look_right", res.actions)
        self.assertEqual(res.light["color"], "紫色")

    def test_relative_degree_fast_rule(self) -> None:
        matcher = FastRuleMatcher()
        res = matcher.match("云台向左转30度，抬头15度")
        self.assertIsNotNone(res)
        self.assertEqual(res.gimbal["delta_yaw"], 30)
        self.assertEqual(res.gimbal["delta_pitch"], 15)

    def test_emotional_chat_bypasses_fast_rule_to_llm(self) -> None:
        """情感倾诉类语句不应被 L0 硬规则截胡，应返回 None 交由大模型处理."""
        matcher = FastRuleMatcher()
        res = matcher.match("我今天心情不好有点难过，调个暖色灯安慰我一下")
        self.assertIsNone(res)

    def test_llm_fenced_json_extraction(self) -> None:
        raw = '好的，以下是JSON：\n```json\n{"reply":"收到啦！","emotion":"proud","actions":["nod"],"gimbal":null,"light":null,"expect_followup":true}\n```'
        intent = parse_llm_intent(raw, source="test")
        self.assertEqual(intent.reply, "收到啦！")
        self.assertEqual(intent.emotion, "proud")
        self.assertEqual(intent.actions, ["nod"])


class TestWakeWordAndVAD(unittest.TestCase):
    """验证松果 CAM 侧唤醒词切分与能量自适应 VAD 录音截断."""

    def test_wake_word_split(self) -> None:
        cfg = load_config()
        kws = WakeWordEngine(cfg)
        woke, rem = kws.match_text_wake("你好小果，帮我打开彩虹灯")
        self.assertTrue(woke)
        self.assertEqual(rem, "帮我打开彩虹灯")

    def test_energy_vad_utterance_segmentation(self) -> None:
        vad = EnergyVADSegmenter(
            sample_rate=16000,
            frame_duration_ms=30,
            rms_threshold=400.0,
            silence_ms=150,
            max_record_sec=3.0,
        )
        frame_len = 480  # 30ms @ 16kHz
        silent_frame = array.array("h", [10] * frame_len).tobytes()
        loud_frame = array.array(
            "h", [int(4000 * math.sin(i * 0.2)) for i in range(frame_len)]
        ).tobytes()

        # 构造: 5帧静音 -> 12帧人声 -> 10帧静音(触发句尾截断)
        stream = [silent_frame] * 5 + [loud_frame] * 12 + [silent_frame] * 10
        wav_bytes = vad.collect_utterance(iter(stream))
        self.assertGreater(len(wav_bytes), 44)
        self.assertEqual(wav_bytes[:4], b"RIFF")


class TestThreeTierEndToEndIntegration(unittest.TestCase):
    """启动真实 HTTP 服务验证 [松果 CAM 客户端 + UI] <-> [华硕 GX10 大脑] <-> [ESP32-S3 仿真器] 全链路闭环."""

    def setUp(self) -> None:
        self.cfg = load_config()
        # 强制使用内置离线模型与提示音合成器，保证测试快速确定、不依赖外网
        self.cfg["ai_backends"]["llm_mode"] = "offline"
        self.cfg["ai_backends"]["tts"]["provider"] = "offline_chime"

        self.esp_sim = SimulatedEsp32Transport()
        self.orch = InteractionOrchestrator(self.cfg, esp32_transport=self.esp_sim)

        self.gx10_srv = GX10BrainServer(self.orch, host="127.0.0.1", port=0)
        self.gx10_port = self.gx10_srv.start_background()
        self.cfg["network"]["gx10_url_from_pinecone"] = f"http://127.0.0.1:{self.gx10_port}"

        self.ui_srv = PineconeUIServer(
            gx10_url=self.cfg["network"]["gx10_url_from_pinecone"],
            host="127.0.0.1",
            port=0,
        )
        self.ui_port = self.ui_srv.start_background()
        self.client = PineconeVoiceClient(self.cfg, enable_speaker=False)

    def tearDown(self) -> None:
        self.ui_srv.stop()
        self.gx10_srv.stop()
        self.esp_sim.close()

    def test_full_voice_wake_control_chat_and_sensor_reflex(self) -> None:
        # 1. 未唤醒时且开启 require_wake_word 应忽略无关杂音
        ignored = self.client.process_text_utterance("今天天气真好", require_wake_word=True)
        self.assertIsNone(ignored)

        # 2. 说出唤醒词“你好小果” -> 进入唤醒倾听状态 + 抬头 + 青灯
        wake_res = self.client.process_text_utterance(
            "你好小果", require_wake_word=True, synthesize_audio=True
        )
        self.assertIsNotNone(wake_res)
        self.assertTrue(wake_res["ok"])
        self.assertEqual(wake_res["ui_state"]["state"], RobotState.LISTENING.value)
        self.assertGreater(len(base64.b64decode(wake_res["audio_base64"])), 44)
        self.assertEqual(self.esp_sim.get_simulator_state()["pitch_servo"], 120)

        # 3. 在免唤醒追问窗口内直接下达复合语音控制（无需再喊唤醒词）
        ctrl_res = self.client.process_text_utterance(
            "把灯调成蓝色呼吸灯并向左看", require_wake_word=True, synthesize_audio=False
        )
        self.assertIsNotNone(ctrl_res)
        sim = self.esp_sim.get_simulator_state()
        self.assertEqual(sim["yaw_servo"], 135)
        self.assertEqual(sim["light_mode"], "breathe")
        self.assertEqual(sim["light_rgb"], [0, 140, 255])

        # 4. 情感自然语言对话路由至人格大模型 -> 触发落日橙呼吸灯 + 撒娇蹭头宏
        chat_res = self.client.process_text_utterance(
            "我今天准备比赛有点累了，安慰我一下吧",
            require_wake_word=False,
            synthesize_audio=False,
        )
        self.assertIsNotNone(chat_res)
        self.assertEqual(chat_res["ui_state"]["emotion"], "shy")
        self.assertEqual(self.esp_sim.get_simulator_state()["light_rgb"], [255, 136, 34])

        # 5. ESP32-S3 上报 MPU6050 剧烈摇晃告警 -> 触发防摇晃归中保护与橙红闪烁灯
        imu_res = self.orch.handle_sensor_message(
            {"type": "event", "event": "imu_alert", "data": {"roll": 50.0, "shake": True}},
            synthesize_audio=False,
        )
        self.assertIsNotNone(imu_res)
        self.assertEqual(imu_res["ui_state"]["emotion"], "dizzy")
        self.assertEqual(self.esp_sim.get_simulator_state()["yaw_servo"], 90)
        self.assertEqual(self.esp_sim.get_simulator_state()["pitch_servo"], 90)
        self.assertEqual(self.esp_sim.get_simulator_state()["light_mode"], "blink")

        # 6. 验证松果 CAM 屏幕表情 Web UI 服务正常响应 HTML 与实时状态代理
        with urllib.request.urlopen(f"http://127.0.0.1:{self.ui_port}/") as html_resp:
            html_body = html_resp.read().decode("utf-8")
            self.assertIn("星果 StarCone", html_body)

        with urllib.request.urlopen(f"http://127.0.0.1:{self.ui_port}/api/ui_state") as st_resp:
            st_data = json.loads(st_resp.read().decode("utf-8"))
            self.assertTrue(st_data["ok"])
            self.assertEqual(st_data["ui_state"]["emotion"], "dizzy")


if __name__ == "__main__":
    unittest.main(verbosity=2)
