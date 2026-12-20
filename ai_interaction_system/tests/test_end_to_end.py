"""全链路单元测试与燃油车 AI 行动副驾端到端集成测试套件（含远距路障预警、Muse 安全门控、下车遗忘清单、导航协作）."""

from __future__ import annotations

import array
import base64
import json
import math
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.action_compiler import ActionCompiler, parse_color_to_rgb
from robot_ai.brain.fast_rules import FastRuleMatcher
from robot_ai.brain.fsm import InteractionOrchestrator
from robot_ai.brain.llm_providers import MultiProviderAIEngine, parse_llm_intent
from robot_ai.brain.server import GX10BrainServer
from robot_ai.config_loader import load_config
from robot_ai.hardware.transport import SimulatedEsp32Transport
from robot_ai.net_utils import urlopen_smart
from robot_ai.pinecone.camera import RearRoadCamera
from robot_ai.pinecone.client import PineconeVoiceClient
from robot_ai.pinecone.ui_server import PineconeUIServer
from robot_ai.pinecone.wake_vad import EnergyVADSegmenter, WakeWordEngine
from robot_ai.protocol.schemas import LLMIntentOutput, RobotState


class TestActionCompilerV2(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config(load_runtime=False)
        self.compiler = ActionCompiler(self.cfg["hardware"])

    def test_virtual_face_motion_and_esp32_v2_frame(self) -> None:
        intent = LLMIntentOutput(
            reply="眼睛转向主驾看着你啦！",
            emotion="curious",
            actions=["look_left"],
            light={"mode": "breathe", "color": "薄荷绿", "brightness": 100},
        )
        motion, frame = self.compiler.compile(intent, target_state="SPEAKING")
        self.assertEqual(motion.motion, "look_left")
        self.assertLess(motion.eye_x, 0.0)
        self.assertEqual(frame.v, 2)
        self.assertEqual(frame.state, "SPEAKING")
        self.assertEqual(frame.emotion, "curious")
        self.assertEqual(frame.light.brightness, 85)

    def test_color_parsing_variants(self) -> None:
        self.assertEqual(parse_color_to_rgb("#00FF80"), (0, 255, 128))
        self.assertEqual(parse_color_to_rgb("落日橙"), (255, 105, 25))
        self.assertEqual(parse_color_to_rgb([300, -5, 120]), (255, 0, 120))


class TestFastRulesAndMultiProviderRouter(unittest.TestCase):
    def test_night_mode_and_look_left_fast_rule(self) -> None:
        matcher = FastRuleMatcher()
        res1 = matcher.match("开启夜间护眼模式")
        self.assertIsNotNone(res1)
        self.assertEqual(res1.light["brightness"], 28)

        res2 = matcher.match("把灯调成紫色并看主驾")
        self.assertIsNotNone(res2)
        self.assertIn("look_left", res2.actions)

    def test_vision_and_emotional_queries_bypass_fast_rule(self) -> None:
        matcher = FastRuleMatcher()
        self.assertIsNone(matcher.match("帮我看看前面绿灯没，顺便拍张照"))
        self.assertIsNone(matcher.match("连续堵车好烦啊，安慰我一下"))

    def test_pinecone_builtin_is_highest_priority_by_default(self) -> None:
        cfg = load_config(load_runtime=False)
        cfg["ai_backends"]["providers"]["pinecone_builtin"]["api_key"] = "map-demo-key"
        engine = MultiProviderAIEngine(cfg)
        self.assertEqual(engine.active_provider, "pinecone_builtin")
        chain = engine._build_candidate_chain(require_vision=True)
        self.assertGreaterEqual(len(chain), 1)
        self.assertEqual(chain[0].provider_id, "pinecone_builtin")

    def test_llm_fenced_json_extraction(self) -> None:
        raw = '```json\n{"reply":"前方路况畅通哦！","emotion":"happy","actions":["snap_focus"],"light":null,"expect_followup":true,"save_snapshot":true}\n```'
        intent = parse_llm_intent(raw, source="llm:pinecone_builtin:minicpm-v")
        self.assertEqual(intent.reply, "前方路况畅通哦！")
        self.assertTrue(intent.save_snapshot)


class TestWakeWordAndVAD(unittest.TestCase):
    def test_wake_word_split(self) -> None:
        cfg = load_config(load_runtime=False)
        kws = WakeWordEngine(cfg)
        woke, rem = kws.match_text_wake("你好小果，看看前面是什么车")
        self.assertTrue(woke)
        self.assertEqual(rem, "看看前面是什么车")

    def test_energy_vad_utterance_segmentation(self) -> None:
        vad = EnergyVADSegmenter(
            sample_rate=16000, frame_duration_ms=30, rms_threshold=400.0, silence_ms=150, max_record_sec=3.0
        )
        frame_len = 480
        silent = array.array("h", [10] * frame_len).tobytes()
        loud = array.array("h", [int(4000 * math.sin(i * 0.2)) for i in range(frame_len)]).tobytes()
        wav_bytes = vad.collect_utterance(iter([silent] * 5 + [loud] * 12 + [silent] * 10))
        self.assertGreater(len(wav_bytes), 44)
        self.assertEqual(wav_bytes[:4], b"RIFF")


class TestGasolineCarEndToEndIntegration(unittest.TestCase):
    """验证无智驾燃油车 AI 行动副驾全闭环."""

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.cfg = load_config(load_runtime=False)
        self.cfg["ai_backends"]["active_provider"] = "offline"
        self.cfg["ai_backends"]["tts"]["provider"] = "offline_chime"
        self.cfg["camera"]["save_dir"] = str(Path(self._tmp_dir.name) / "snaps")
        self.cfg["reminders"]["store_path"] = str(Path(self._tmp_dir.name) / "reminders.json")
        self.cfg["system"]["runtime_profile_path"] = str(
            Path(self._tmp_dir.name) / "runtime_profile.json"
        )

        self.camera = RearRoadCamera(self.cfg)
        self.esp_sim = SimulatedEsp32Transport()
        self.orch = InteractionOrchestrator(
            self.cfg,
            esp32_transport=self.esp_sim,
            camera_capture_fn=lambda: self.camera.capture_jpeg(allow_fallback=True),
            enable_watchdog=True,
        )

        self.brain_srv = GX10BrainServer(self.orch, host="127.0.0.1", port=0)
        self.brain_port = self.brain_srv.start_background()
        self.cfg["network"]["gx10_url_from_pinecone"] = f"http://127.0.0.1:{self.brain_port}"

        self.ui_srv = PineconeUIServer(
            gx10_url=self.cfg["network"]["gx10_url_from_pinecone"],
            host="127.0.0.1",
            port=0,
        )
        self.ui_port = self.ui_srv.start_background()
        self.client = PineconeVoiceClient(self.cfg, enable_speaker=False, camera=self.camera)

    def tearDown(self) -> None:
        self.client.stop_audio_poller()
        self.orch.close()
        self.ui_srv.stop()
        self.brain_srv.stop()
        self.esp_sim.close()
        self._tmp_dir.cleanup()

    def _ui_get_json(self, path: str) -> dict:
        with urlopen_smart(f"http://127.0.0.1:{self.ui_port}{path}", timeout=5.0) as r:
            return json.loads(r.read().decode("utf-8"))

    def _ui_post_json(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.ui_port}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen_smart(req, timeout=5.0) as r:
            return json.loads(r.read().decode("utf-8"))

    def test_distant_hazard_muse_gating_nav_and_parking_reminders(self) -> None:
        # 1. 远距离非标突发路障低延迟预警（路面横倒树木）
        hz = self._ui_post_json(
            "/api/v1/hazard/scan",
            {"simulated_hazard": "fallen_tree", "synthesize_audio": True},
        )
        self.assertTrue(hz["ok"])
        self.assertEqual(hz["hazard_result"]["hazard"], "fallen_tree")
        self.assertEqual(hz["ui_state"]["state"], RobotState.ALERT.value)
        self.assertEqual(self.esp_sim.get_simulator_state()["light_mode"], "alert_hazard")
        self.assertEqual(self.esp_sim.get_simulator_state()["last_buzzer"], "hazard")
        self.assertTrue(hz["snapshot_url"].startswith("/api/v1/snapshots/"))

        # 2. 联网导航协作（规划去杭州 ETA + 查沿途加油站）
        nav_res = self._ui_post_json(
            "/api/v1/interact/text",
            {"text": "导航去杭州", "synthesize_audio": False},
        )
        self.assertEqual(nav_res["navigation"]["kind"], "route")
        self.assertEqual(nav_res["navigation"]["trip"]["destination"], "杭州")
        fuel_res = self._ui_post_json(
            "/api/v1/interact/text",
            {"text": "查一下前面最近的加油站服务区", "synthesize_audio": False},
        )
        self.assertEqual(fuel_res["navigation"]["kind"], "fuel_poi")

        # 3. 驾驶高负荷门控 + 类 Muse 事务暂缓 + 挥手盲操授权执行（核心发明专利 1）
        self._ui_post_json(
            "/api/v1/sensor/event",
            {"type": "telemetry", "data": {"roll": 24.0, "accel_x": 0.0, "accel_y": 0.45, "accel_z": 1.0}},
        )
        muse_defer = self._ui_post_json(
            "/api/v1/interact/text",
            {"text": "帮我给老婆发个消息说前方堵车晚到20分钟", "synthesize_audio": False},
        )
        self.assertEqual(muse_defer["muse_task"]["status"], "deferred_high_load")
        self.assertIn("暂缓打扰", muse_defer["ui_state"]["subtitle_ai"])

        # 恢复平稳状态，随后模拟 VL53L0X 挥手物理确认执行
        self.orch.muse._high_load_until = 0.0
        self.orch.active_hazard = None
        self._ui_post_json(
            "/api/v1/sensor/event",
            {"type": "telemetry", "data": {"roll": 0.0, "accel_x": 0.0, "accel_y": 0.0, "accel_z": 1.0}},
        )
        wave_approve = self._ui_post_json(
            "/api/v1/sensor/event",
            {"type": "event", "event": "wave", "data": {"distance_mm": 90}, "synthesize_audio": True},
        )
        self.assertEqual(wave_approve["muse_task"]["status"], "executed")
        self.assertEqual(wave_approve["muse_task"]["approved_by"], "挥手盲操")

        # 再测试一个订餐厅任务（通过语音“确认”执行 -> 订座码自动并入下车提醒）
        self._ui_post_json(
            "/api/v1/interact/text",
            {"text": "帮我在目的地附近订个湘菜馆两人位", "synthesize_audio": False},
        )
        book_exec = self._ui_post_json(
            "/api/v1/interact/text",
            {"text": "确认", "synthesize_audio": False},
        )
        self.assertEqual(book_exec["muse_task"]["tool"], "book_restaurant")
        self.assertEqual(book_exec["muse_task"]["status"], "executed")

        # 4. 对话隐式抽取下车遗忘物品 + 自由编辑常带清单 + 熄火停稳自动播报（核心发明专利 2）
        ext = self._ui_post_json(
            "/api/v1/interact/text",
            {"text": "我把给客户的合同放后备箱了", "synthesize_audio": False},
        )
        self.assertEqual(ext["extracted_reminder"]["kind"], "temp_item")
        self.assertIn("后备箱", ext["extracted_reminder"]["entry"]["name"])

        self._ui_post_json(
            "/api/v1/reminders",
            {"action": "add_todo", "text": "下车先给客户回电话"},
        )
        park_res = self._ui_post_json(
            "/api/v1/parking/engine_off",
            {"trigger": "acc_drop", "synthesize_audio": True},
        )
        speech = park_res["parking_reminder"]["speech"]
        self.assertIn("后备箱", speech)
        self.assertIn("手机", speech)
        self.assertIn("餐厅订座码", speech)
        self.assertIn("给客户回电话", speech)
        # 一次性临时物品提醒后自动清空
        self.assertEqual(len(self._ui_get_json("/api/v1/reminders")["temp_items"]), 0)

        # 5. 验证四页 Web UI 与设置持久化正常
        updated = self._ui_post_json(
            "/api/v1/settings",
            {
                "active_provider": "dashscope",
                "providers": {"dashscope": {"api_key": "sk-test-123456789"}},
                "navigation": {"origin_city": "上海"},
            },
        )
        self.assertEqual(updated["active_provider"], "dashscope")
        self.assertEqual(updated["navigation"]["origin_city"], "上海")

        for route, marker in (
            ("/face", "燃油车 AI 行动副驾"),
            ("/settings", "下车防遗忘物品清单"),
            ("/director", "远距离非标突发路障"),
            ("/journal", "路障记录与旅拍手账"),
        ):
            with urlopen_smart(f"http://127.0.0.1:{self.ui_port}{route}", timeout=5.0) as r:
                self.assertIn(marker, r.read().decode("utf-8"))


        # Verify MAP Platform official defaults in config.json
        cfg = load_config(load_runtime=False)
        p_cfg = cfg["ai_backends"]["providers"]["pinecone_builtin"]
        self.assertEqual(p_cfg["base_url"], "https://api.modelbest.cn/v1")
        self.assertEqual(p_cfg["vision_model"], "MiniCPM-V-4.7-35B-A3B")

    def test_o5_harness_custom_http_tools_and_dynamic_proxy(self) -> None:
        """验证松果 CAM O5 Harness 9 个自定义 HTTP 工具、四皮肤切换、木鱼/防困、障碍优先级保护及 /tuanzi 实时同步页."""
        tools_meta = self._ui_get_json("/api/v1/harness/tools")
        self.assertEqual(len(tools_meta["http"]), 9)

        # 1. 前台 MiniCPM-o 5 看到滑坡立刻触发 report_distant_hazard -> OBSTACLE 最高优先级锁定
        hz_tool = self._ui_post_json(
            "/api/v1/harness/tool/report_distant_hazard",
            {"hazard": "landslide", "detail": "前方弯道出现山体滑坡，请立刻减速！"},
        )
        self.assertTrue(hz_tool["ok"])
        self.assertEqual(self.esp_sim.get_simulator_state()["light_mode"], "alert_hazard")
        st_hz = self._ui_get_json("/api/v1/state")["ui_state"]
        self.assertEqual(st_hz["tuanzi_state"], "obstacle")
        self.assertEqual(st_hz["esp_face_cmd"], "OBSTACLE")

        # 障碍警报期间低优先级 touch 摸头不得覆盖警报
        blocked = self._ui_post_json(
            "/api/v1/sensor/event",
            {"type": "event", "event": "touch", "data": {"pressed": True}, "synthesize_audio": False},
        )
        self.assertFalse(blocked.get("triggered", True))
        self.orch.active_hazard = None

        # 2. 四皮肤语音/工具切换 + 组合参数(同时换皮肤并敲木鱼) + 持久木鱼态 + 退出木鱼 + 防困醒醒
        skin_res = self._ui_post_json(
            "/api/v1/harness/tool/switch_skin_or_fun_mode", {"skin": "thanos"}
        )
        self.assertTrue(skin_res["ok"])
        self.assertEqual(self._ui_get_json("/api/v1/state")["ui_state"]["active_skin"], "thanos")

        combo_res = self._ui_post_json(
            "/api/v1/harness/tool/switch_skin_or_fun_mode", {"skin": "taffy", "mode": "moku"}
        )
        self.assertTrue(combo_res["ok"])
        self.assertEqual(combo_res["active_skin"], "taffy")
        self.assertEqual(combo_res["tuanzi_state"], "moku")
        self.assertEqual(combo_res["moku_count"], 1)

        # 语音播报结束后仍保持木鱼态，不自动退回 idle
        self._ui_post_json("/api/v1/interact/playback_done", {})
        self.assertEqual(self._ui_get_json("/api/v1/state")["ui_state"]["tuanzi_state"], "moku")

        moku_res = self._ui_post_json("/api/v1/moku", {"synthesize_audio": False})
        self.assertEqual(moku_res["ui_state"]["tuanzi_state"], "moku")
        self.assertEqual(moku_res["ui_state"]["esp_face_cmd"], "MOKU")
        self.assertEqual(moku_res["ui_state"]["moku_count"], 2)

        exit_moku = self._ui_post_json(
            "/api/v1/harness/tool/switch_skin_or_fun_mode", {"mode": "normal"}
        )
        self.assertTrue(exit_moku["ok"])
        self.assertFalse(self.orch.moku_mode_active)

        drowsy_res = self._ui_post_json("/api/v1/drowsy", {"synthesize_audio": False})
        self.assertEqual(drowsy_res["ui_state"]["tuanzi_state"], "drowsy")
        self.assertEqual(drowsy_res["ui_state"]["esp_face_cmd"], "DROWSY")

        # 3. 控灯 + 隐式下车防遗忘 + 熄火提醒
        light_res = self._ui_post_json(
            "/api/v1/harness/tool/control_cabin_light",
            {"mode": "breathe", "color": "落日橙", "brightness": 65},
        )
        self.assertTrue(light_res["ok"])
        self.assertEqual(self.esp_sim.get_simulator_state()["light_rgb"], [255, 105, 25])

        rec_res = self._ui_post_json(
            "/api/v1/harness/tool/record_offcar_item",
            {"item": "伴手礼", "location": "后备箱", "is_todo": False},
        )
        self.assertIn("后备箱的伴手礼", rec_res["spoken_reply"])

        park_res = self._ui_post_json("/api/v1/harness/tool/trigger_engine_off_reminder", {})
        self.assertIn("后备箱的伴手礼", park_res["spoken_reply"])

        # 4. 后台委派动态模型透明代理
        proxy_res = self._ui_post_json(
            "/v1/chat/completions",
            {"model": "starcone-active", "messages": [{"role": "user", "content": "测试"}]},
        )
        self.assertIn("choices", proxy_res)
        self.assertTrue(proxy_res["choices"][0]["message"]["content"])

        # 5. 验证成员5真实四皮肤网页 /tuanzi（已注入实时同步桥）及 240x320 PNG 资产可读
        with urlopen_smart(f"http://127.0.0.1:{self.ui_port}/tuanzi", timeout=5.0) as r:
            html = r.read().decode("utf-8")
            self.assertIn("startStarConeLiveSync", html)
            self.assertIn("applySkin", html)
        with urlopen_smart(
            f"http://127.0.0.1:{self.ui_port}/assets/skins/thanos/obstacle.png", timeout=5.0
        ) as r:
            self.assertEqual(r.read()[:4], b"\x89PNG")

        # 6. 验证默认语音唤醒词「团子」与用户自定义唤醒词增删/热更新/拼音编译
        wk0 = self._ui_get_json("/api/v1/wake_words")
        self.assertTrue(wk0["ok"])
        self.assertIn("团子", wk0["words"])
        self.assertEqual(wk0["compiled"][0]["pinyin"], "tuan2 zi3")
        self.assertEqual(wk0["mode"], "wake_word")

        wk_add = self._ui_post_json("/api/v1/wake_words", {"action": "add", "word": "紫金灭霸,小宝贝"})
        self.assertTrue(wk_add["ok"])
        self.assertIn("紫金灭霸", wk_add["words"])
        self.assertIn("小宝贝", wk_add["words"])
        self.assertGreater(wk_add["version"], wk0["version"])

        wk_del = self._ui_post_json("/api/v1/wake_words", {"action": "remove", "word": "小宝贝"})
        self.assertNotIn("小宝贝", wk_del["words"])

        wk_act = self._ui_post_json("/api/v1/wake_words/action", {"action": "wake"})
        self.assertEqual(wk_act["runtime"]["manual_action"], "wake")

        with urlopen_smart(f"http://127.0.0.1:{self.ui_port}/settings", timeout=5.0) as r:
            self.assertIn("自定义语音唤醒词", r.read().decode("utf-8"))
        with urlopen_smart(f"http://127.0.0.1:{self.ui_port}/debug", timeout=5.0) as r:
            dbg = r.read().decode("utf-8")
            self.assertIn("STARCONE · 车端控制台", dbg)
            self.assertIn("switchMobTab", dbg)
        vol_res = self._ui_post_json("/api/v1/hardware/volume", {"volume": 75})
        self.assertTrue(vol_res["ok"])
        self.assertEqual(vol_res["volume"], 75)

        # 7. 验证 MPU6500 + KY-037 声振双模冲击(高优锁定) & 敲台面敲木鱼
        impact_res = self._ui_post_json(
            "/api/v1/sensor/event",
            {"type": "event", "event": "sound_impact", "data": {"source": "ky037_mpu_fusion"}, "synthesize_audio": False},
        )
        self.assertEqual(impact_res["ui_state"]["state"], RobotState.ALERT.value)
        self.assertEqual(impact_res["ui_state"]["tuanzi_state"], "obstacle")
        self.assertEqual(self.esp_sim.get_simulator_state()["light_mode"], "alert_hazard")

        # 高危声振警报期间 KY-037 敲台面不得覆盖警报
        blocked_clap = self._ui_post_json(
            "/api/v1/sensor/event",
            {"type": "event", "event": "knock_clap", "data": {"source": "ky037"}, "synthesize_audio": False},
        )
        self.assertFalse(blocked_clap.get("triggered", True))

        # 解除警报后，敲台面直接触发敲木鱼功德 +1
        self._ui_post_json("/api/v1/hazard/clear", {})
        clap_moku = self._ui_post_json(
            "/api/v1/sensor/event",
            {"type": "event", "event": "knock_clap", "data": {"source": "ky037"}, "synthesize_audio": False},
        )
        self.assertEqual(clap_moku["ui_state"]["tuanzi_state"], "moku")
        self.assertGreaterEqual(clap_moku["ui_state"]["moku_count"], 3)

    def test_scenario_modes_real_camera_patrol_and_mobile_app(self) -> None:
        """验证 4 大一键驾驶场景模式、后置真镜头巡检开关、实时画面预览及 /app 车主手机伴侣页."""
        modes_meta = self._ui_get_json("/api/v1/modes")
        self.assertTrue(modes_meta["ok"])
        self.assertEqual(len(modes_meta["modes"]), 4)

        # 1. 长途护航 -> 自动开启巡检 + 冰蓝提神灯 + 85% 音量
        hw = self._ui_post_json("/api/v1/mode", {"mode": "highway_guard"})
        self.assertTrue(hw["ok"])
        self.assertEqual(hw["active_mode"], "highway_guard")
        self.assertTrue(hw["patrol"]["enabled"])
        self.assertEqual(hw["volume"], 85)

        # 2. 堵车解压 -> 关闭巡检 + 自动进入敲木鱼 + 暖橙灯
        tr = self._ui_post_json("/api/v1/mode", {"mode": "traffic_relax"})
        self.assertTrue(tr["ok"])
        self.assertEqual(tr["active_mode"], "traffic_relax")
        self.assertFalse(tr["patrol"]["enabled"])
        self.assertEqual(tr["ui_state"]["tuanzi_state"], "moku")

        # 3. 夜间护眼 -> 点按对讲静音待机 + 55% 柔和音量
        nc = self._ui_post_json("/api/v1/mode", {"mode": "night_care"})
        self.assertTrue(nc["ok"])
        self.assertEqual(self._ui_get_json("/api/v1/wake_words")["mode"], "tap_talk")
        self.assertEqual(nc["volume"], 55)

        # 4. 手动开关巡检 + 非模拟实拍扫描 + /api/v1/camera/preview
        pt_off = self._ui_post_json("/api/v1/hazard/patrol", {"enabled": False, "interval_sec": 9})
        self.assertFalse(pt_off["enabled"])
        self.assertEqual(pt_off["interval_sec"], 9.0)

        real_scan = self._ui_post_json("/api/v1/hazard/scan", {"synthesize_audio": False})
        self.assertTrue(real_scan["ok"])
        self.assertIn("hazard_result", real_scan)
        self.assertTrue(real_scan["snapshot_url"].startswith("/api/v1/snapshots/"))

        with urlopen_smart(f"http://127.0.0.1:{self.ui_port}/api/v1/camera/preview", timeout=5.0) as r:
            jpg = r.read()
            self.assertEqual(jpg[:2], b"\xff\xd8")

        # 5. 验证车主手机伴侣页 /app
        with urlopen_smart(f"http://127.0.0.1:{self.ui_port}/app", timeout=5.0) as r:
            app_html = r.read().decode("utf-8")
            self.assertIn("星果车主伴侣", app_html)
            self.assertIn("realCameraScan", app_html)
            self.assertIn("appSmsLink", app_html)

    def test_cloud_mcp_streamable_http_and_multi_platform_robot_hub(self) -> None:
        """真实协议端到端验证：标准 MCP Streamable HTTP (JSON+SSE)、工具动态发现、飞书加签/HA 机器人账号与任意 App 泛化调用."""
        import base64
        import hashlib
        import hmac
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        received_mcp_calls = []
        received_bot_hits = []

        class MockCloudHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b""
                if self.path == "/mcp":
                    body = json.loads(raw.decode("utf-8"))
                    method = body.get("method", "")
                    req_id = body.get("id")
                    if method == "initialize":
                        resp = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "protocolVersion": "2025-03-26",
                                "serverInfo": {"name": "StarCone-Mock-MCP", "version": "1.0"},
                                "capabilities": {"tools": {}},
                            },
                        }
                        out = json.dumps(resp).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Mcp-Session-Id", "sess-starcone-001")
                        self.send_header("Content-Length", str(len(out)))
                        self.end_headers()
                        self.wfile.write(out)
                        return
                    if method == "notifications/initialized":
                        self.send_response(202)
                        self.end_headers()
                        return
                    if method == "tools/list":
                        resp = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "tools": [
                                    {
                                        "name": "create_calendar_todo",
                                        "description": "Create real calendar todo or schedule event",
                                        "inputSchema": {
                                            "type": "object",
                                            "properties": {
                                                "title": {"type": "string"},
                                                "content": {"type": "string"},
                                            },
                                        },
                                    },
                                    {
                                        "name": "control_home_climate",
                                        "description": "Control smart home AC climate device",
                                        "inputSchema": {
                                            "type": "object",
                                            "properties": {
                                                "device": {"type": "string"},
                                                "action": {"type": "string"},
                                            },
                                        },
                                    },
                                    {
                                        "name": "search_github_issues",
                                        "description": "Search GitHub repository issues for any app",
                                        "inputSchema": {
                                            "type": "object",
                                            "properties": {"query": {"type": "string"}},
                                        },
                                    },
                                ]
                            },
                        }
                        out = json.dumps(resp).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(out)))
                        self.end_headers()
                        self.wfile.write(out)
                        return
                    if method == "tools/call":
                        params = body.get("params") or {}
                        received_mcp_calls.append(
                            {
                                "auth": self.headers.get("Authorization", ""),
                                "session": self.headers.get("Mcp-Session-Id", ""),
                                "name": params.get("name"),
                                "arguments": params.get("arguments"),
                            }
                        )
                        # 使用真实 SSE text/event-stream 格式返回，检验 SSE 解析能力
                        rpc_res = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "content": [
                                    {
                                        "type": "text",
                                        "text": f"OK:{params.get('name')}:{json.dumps(params.get('arguments'), ensure_ascii=False)}",
                                    }
                                ]
                            },
                        }
                        sse = f"event: message\ndata: {json.dumps(rpc_res, ensure_ascii=False)}\n\n".encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                        self.send_header("Content-Length", str(len(sse)))
                        self.end_headers()
                        self.wfile.write(sse)
                        return

                # 机器人 Webhook 接收端（飞书 / Home Assistant / 通用）
                received_bot_hits.append(
                    {
                        "path": self.path,
                        "auth": self.headers.get("Authorization", ""),
                        "body": json.loads(raw.decode("utf-8")) if raw else {},
                    }
                )
                out = b'{"code":0,"msg":"ok"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        mock_srv = HTTPServer(("127.0.0.1", 0), MockCloudHandler)
        mock_port = mock_srv.server_address[1]
        mock_thread = threading.Thread(target=mock_srv.serve_forever, daemon=True)
        mock_thread.start()

        try:
            # 1. 接入标准 MCP Server 并自动握手发现 3 个真实工具
            add_mcp = self._ui_post_json(
                "/api/v1/mcp/servers",
                {
                    "name": "云端全能生态 MCP",
                    "url": f"http://127.0.0.1:{mock_port}/mcp",
                    "auth_token": "tok_test_secret_999",
                    "bind_intents": "all",
                    "auto_discover": True,
                },
            )
            self.assertTrue(add_mcp["ok"])
            self.assertTrue(add_mcp["discovery"]["ok"])
            self.assertEqual(add_mcp["discovery"]["tools_count"], 3)
            self.assertNotIn("tok_test_secret_999", json.dumps(add_mcp["server"]))

            # 2. 接入飞书（带 HMAC 加签）与 Home Assistant 车家互联账号，并做实测推送
            feishu_secret = "feishu_hmac_sec_42"
            add_feishu = self._ui_post_json(
                "/api/v1/mcp/channels",
                {
                    "platform": "feishu",
                    "name": "工作与家庭飞书群",
                    "url": f"http://127.0.0.1:{mock_port}/feishu",
                    "secret": feishu_secret,
                    "tags": "work,family",
                },
            )
            self.assertTrue(add_feishu["ok"])
            test_fs = self._ui_post_json(
                "/api/v1/mcp/channels/test",
                {"id": add_feishu["channel"]["id"]},
            )
            self.assertTrue(test_fs["ok"])
            fs_hit = received_bot_hits[-1]
            self.assertEqual(fs_hit["path"], "/feishu")
            # 校验飞书 HMAC-SHA256 签名算法完全合规
            ts = fs_hit["body"]["timestamp"]
            expected_sign = base64.b64encode(
                hmac.new(f"{ts}\n{feishu_secret}".encode("utf-8"), b"", digestmod=hashlib.sha256).digest()
            ).decode("utf-8")
            self.assertEqual(fs_hit["body"]["sign"], expected_sign)

            add_ha = self._ui_post_json(
                "/api/v1/mcp/channels",
                {
                    "platform": "home_assistant",
                    "name": "客厅智能家居",
                    "url": f"http://127.0.0.1:{mock_port}/ha",
                    "secret": "ha_token_abc",
                    "tags": "home",
                },
            )
            self.assertTrue(add_ha["ok"])

            # 3. 车家互联：「快到家了提前打开家里客厅空调」-> 授权后同时触发 MCP SSE 与 HA Webhook
            self._ui_post_json(
                "/api/v1/interact/text",
                {"text": "快到家了帮我提前打开家里客厅空调", "synthesize_audio": False},
            )
            home_exec = self._ui_post_json(
                "/api/v1/muse/approve",
                {"method": "wave_gesture", "synthesize_audio": False},
            )
            self.assertTrue(home_exec["ok"])
            self.assertEqual(received_mcp_calls[-1]["name"], "control_home_climate")
            self.assertEqual(received_mcp_calls[-1]["session"], "sess-starcone-001")
            self.assertEqual(received_mcp_calls[-1]["auth"], "Bearer tok_test_secret_999")
            self.assertEqual(received_bot_hits[-1]["path"], "/ha")
            self.assertEqual(received_bot_hits[-1]["auth"], "Bearer ha_token_abc")

            # 4. 随口写日程待办 -> 授权后真实触发 create_calendar_todo MCP + 飞书群推送
            self._ui_post_json(
                "/api/v1/interact/text",
                {"text": "帮我写个待办：明天上午9点给客户发项目报价", "synthesize_audio": False},
            )
            todo_exec = self._ui_post_json(
                "/api/v1/muse/approve",
                {"method": "screen_tap", "synthesize_audio": False},
            )
            self.assertTrue(todo_exec["ok"])
            self.assertEqual(received_mcp_calls[-1]["name"], "create_calendar_todo")
            self.assertEqual(received_bot_hits[-1]["path"], "/feishu")

            # 5. 万能泛化能力：说出未硬编码的任意外部 MCP 工具名 search_github_issues -> 自动匹配并经门控执行
            self._ui_post_json(
                "/api/v1/interact/text",
                {"text": "帮我用 search_github_issues 查一下最新 issue", "synthesize_audio": False},
            )
            any_exec = self._ui_post_json(
                "/api/v1/muse/approve",
                {"method": "wave_gesture", "synthesize_audio": False},
            )
            self.assertTrue(any_exec["ok"])
            self.assertEqual(received_mcp_calls[-1]["name"], "search_github_issues")

            # 清理测试写入的临时 mcp_channels.json 状态
            self._ui_post_json("/api/v1/mcp/servers/delete", {"id": add_mcp["server"]["id"]})
            self._ui_post_json("/api/v1/mcp/channels/delete", {"id": add_feishu["channel"]["id"]})
            self._ui_post_json("/api/v1/mcp/channels/delete", {"id": add_ha["channel"]["id"]})
        finally:
            mock_srv.shutdown()
            mock_srv.server_close()

    def test_dashcam_loop_recording_and_emergency_lock(self) -> None:
        """验证行车记录仪循环录影、急刹自动锁存、缩略图、回放与录像删除闭环."""
        import time as _t

        # 构造模拟 20fps JPEG 帧源挂到 orch.dashcam
        fake_jpg = b"\xff\xd8\xff\xe0" + (b"\x11" * 600) + b"\xff\xd9"

        def _fake_stream(fps: float):
            for _ in range(40):
                yield fake_jpg
                _t.sleep(0.03)

        self.orch.dashcam.set_stream_fn(_fake_stream)
        st0 = self._ui_post_json("/api/v1/dashcam/start", {"segment_sec": 30, "fps": 12})
        self.assertTrue(st0["ok"])
        self.assertTrue(st0["recording"])
        _t.sleep(0.35)

        # 急刹事件应自动将当前录像片段标记为紧急锁定
        self._ui_post_json(
            "/api/v1/sensor/event",
            {"type": "event", "event": "hard_brake", "data": {"accel_x": -0.9}, "synthesize_audio": False},
        )
        mid = self._ui_get_json("/api/v1/dashcam/state")
        self.assertTrue(mid["current_locked"])

        # 停止录影并验证封存片段与缩略图可读
        stopped = self._ui_post_json("/api/v1/dashcam/stop", {})
        self.assertFalse(stopped["recording"])
        self.assertGreaterEqual(stopped["clips_count"], 1)
        clip = stopped["clips"][0]
        self.assertTrue(clip["locked"])
        with urlopen_smart(f"http://127.0.0.1:{self.ui_port}{clip['thumb_url']}", timeout=5.0) as r:
            self.assertEqual(r.read()[:2], b"\xff\xd8")

        # 清理测试片段
        self._ui_post_json("/api/v1/dashcam/delete", {"clip_id": clip["id"]})

    def test_feishu_personal_account_timer_and_weather_brain(self) -> None:
        """验证飞书个人账号直发协议、后台到点定时提醒与 MCP 返回口语摘要及天气解析."""
        import threading
        import time as _t
        from http.server import BaseHTTPRequestHandler, HTTPServer

        feishu_user_hits = []

        class MockFeishuUserHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b""
                feishu_user_hits.append(
                    {
                        "path": self.path,
                        "auth": self.headers.get("Authorization", ""),
                        "body": json.loads(raw.decode("utf-8")) if raw else {},
                    }
                )
                out = b'{"code":0,"msg":"success"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        srv = HTTPServer(("127.0.0.1", 0), MockFeishuUserHandler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        try:
            # 1. 添加飞书个人账号通道 (feishu_user) 并实测本人身份直发
            add_u = self._ui_post_json(
                "/api/v1/mcp/channels",
                {
                    "platform": "feishu_user",
                    "name": "我的飞书本人账号",
                    "url": "u-personal-token-xyz",
                    "secret": f"http://127.0.0.1:{port}/open-apis/im/v1/messages",
                    "extra": "oc_family_chat_001",
                    "tags": "self,family",
                },
            )
            self.assertTrue(add_u["ok"])
            self.assertNotIn("u-personal-token-xyz", json.dumps(add_u["channel"]))
            test_u = self._ui_post_json("/api/v1/mcp/channels/test", {"id": add_u["channel"]["id"]})
            self.assertTrue(test_u["ok"])
            self.assertIn("receive_id_type=chat_id", feishu_user_hits[-1]["path"])
            self.assertEqual(feishu_user_hits[-1]["auth"], "Bearer u-personal-token-xyz")
            self.assertEqual(feishu_user_hits[-1]["body"]["receive_id"], "oc_family_chat_001")

            # 2. 语音设定 1 秒后定时提醒 -> 后台自动到点触发并推送至个人账号
            tm_res = self._ui_post_json(
                "/api/v1/interact/text",
                {"text": "1秒后提醒我前方进服务区休息", "synthesize_audio": False},
            )
            self.assertTrue(tm_res["ok"])
            self.assertIn("timer", tm_res)
            _t.sleep(1.4)
            self.assertGreaterEqual(len(feishu_user_hits), 2)
            self.assertIn("前方进服务区休息", feishu_user_hits[-1]["body"]["content"])

            # 3. 天气城市抽取 + MCP 返回 JSON 口语浓缩验证
            self.assertEqual(self.orch.weather.extract_city_from_text("查一下北京今天下不下雨"), "北京")
            spoken = self.orch.mcp_hub.summarize_mcp_result_for_voice(
                "查天气", '{"city":"杭州","temp":"18C","advice":"视野良好"}'
            )
            self.assertNotIn("{", spoken)
            self.assertIn("杭州", spoken)

            self._ui_post_json("/api/v1/mcp/channels/delete", {"id": add_u["channel"]["id"]})
        finally:
            srv.shutdown()
            srv.server_close()

    def test_o5_harness_handoff_dual_configs(self) -> None:
        """验证 O5 Harness 双配置生成：桌面配置自动接管进星果副驾，无头语音配置不含 displayFeederPath 零循环冲突."""
        from scripts.setup_pineacam_o5 import generate_o5_config, generate_o5_headless_config

        base = {"foreground": {}, "background": {}, "tools": {}, "audio": {}, "device": {}}
        desktop_cfg = generate_o5_config(base)
        headless_cfg = generate_o5_headless_config(base)

        self.assertEqual(
            desktop_cfg["device"]["displayFeederPath"],
            "/root/starcone/scripts/starcone_display_feeder.py",
        )
        self.assertNotIn("displayFeederPath", headless_cfg.get("device", {}))
        self.assertEqual(headless_cfg["foreground"]["omniMode"], "audio")
        self.assertEqual(len(headless_cfg["tools"]["custom"]["http"]), 9)

    def test_voice_emotion_sensing_and_exit_to_launcher(self) -> None:
        """验证 7 类声音情绪感知 API、配置持久化、表情联动/路障优先级保护、WAV 分析及模拟返回原厂桌面."""
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from robot_ai.brain.voice_emotion_schema import build_reaction_payload

        # 1. GET /api/v1/voice_emotion 以及 /api/v1/state & /api/v1/settings 中的 voice_emotion 契约
        ve0 = self._ui_get_json("/api/v1/voice_emotion")
        self.assertTrue(ve0["ok"])
        self.assertTrue(ve0["enabled"])
        self.assertEqual(ve0["engine"], "edge")
        self.assertTrue(ve0["speak_reply"])
        self.assertTrue(ve0["auto_react"])
        self.assertIsInstance(ve0["edge_ready"], bool)
        self.assertFalse(ve0["busy"])
        self.assertIn("model_file", ve0["model_meta"])
        self.assertIn("size_mb", ve0["model_meta"])
        self.assertIn("arch", ve0["model_meta"])
        self.assertIn("accuracy", ve0["model_meta"])
        self.assertIn("avg_ms", ve0["model_meta"])
        self.assertEqual(len(ve0["demo_samples"]), 7)
        for sample in ve0["demo_samples"]:
            for key in ("emotion", "zh_label", "file", "tuanzi_state"):
                self.assertIn(key, sample)

        st0 = self._ui_get_json("/api/v1/state")
        self.assertIn("voice_emotion", st0)
        self.assertEqual(st0["voice_emotion"]["engine"], "edge")

        set0 = self._ui_get_json("/api/v1/settings")
        self.assertIn("voice_emotion", set0)
        self.assertEqual(set0["voice_emotion"]["engine"], "edge")

        # 2. POST /api/v1/voice_emotion/config 与 POST /api/v1/settings 持久化验证
        ve_cfg1 = self._ui_post_json(
            "/api/v1/voice_emotion/config",
            {
                "enabled": True,
                "engine": "auto",
                "gx10_url": "http://127.0.0.1:18088/v1/voice/emotion",
                "speak_reply": False,
                "auto_react": True,
            },
        )
        self.assertTrue(ve_cfg1["ok"])
        self.assertEqual(ve_cfg1["engine"], "auto")
        self.assertFalse(ve_cfg1["speak_reply"])
        self.assertEqual(ve_cfg1["gx10_url"], "http://127.0.0.1:18088/v1/voice/emotion")

        rt_path = Path(self.cfg["system"]["runtime_profile_path"])
        self.assertTrue(rt_path.exists())
        saved_rt = json.loads(rt_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_rt["voice_emotion"]["engine"], "auto")
        self.assertFalse(saved_rt["voice_emotion"]["speak_reply"])

        set_upd = self._ui_post_json(
            "/api/v1/settings",
            {
                "voice_emotion": {
                    "engine": "edge",
                    "speak_reply": True,
                    "auto_react": True,
                }
            },
        )
        self.assertTrue(set_upd["ok"])
        self.assertEqual(set_upd["voice_emotion"]["engine"], "edge")
        self.assertTrue(set_upd["voice_emotion"]["speak_reply"])
        saved_rt2 = json.loads(rt_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_rt2["voice_emotion"]["engine"], "edge")
        self.assertTrue(saved_rt2["voice_emotion"]["speak_reply"])

        # 3. 本地无 onnxruntime 时 POST /api/v1/voice_emotion/demo 优雅返回 JSON 错误不报 500
        demo_res = self._ui_post_json(
            "/api/v1/voice_emotion/demo",
            {"sample": "angry_stress", "engine": "edge", "speak": False},
        )
        if ve0["edge_ready"]:
            self.assertTrue(demo_res["ok"])
            self.assertIn("result", demo_res)
        else:
            self.assertFalse(demo_res["ok"])
            self.assertEqual(demo_res["error"], "edge_onnx_unavailable_on_host")

        # 4. 通过 Mock GX10 服务验证 POST /api/v1/voice_emotion/analyze (JSON wav_base64 & 原始 audio/wav)
        #    以及 angry_stress -> moku、tired_yawn -> drowsy 和 OBSTACLE 最高优先级守卫
        mock_emotion_queue = ["angry_stress", "tired_yawn", "happy"]

        class MockGX10VoiceHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length) if length > 0 else b""
                emo = mock_emotion_queue.pop(0) if mock_emotion_queue else "happy"
                probs = {
                    "happy": 0.02,
                    "angry_stress": 0.02,
                    "sad": 0.02,
                    "tired_yawn": 0.02,
                    "surprised_alert": 0.02,
                    "confused_question": 0.02,
                    "neutral_ambient": 0.02,
                }
                probs[emo] = 0.88
                payload = build_reaction_payload(probs=probs, rms_db=-18.0, engine="gx10_mock", latency_ms=12.5)
                out = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        gx_srv = HTTPServer(("127.0.0.1", 0), MockGX10VoiceHandler)
        gx_port = gx_srv.server_address[1]
        threading.Thread(target=gx_srv.serve_forever, daemon=True).start()
        try:
            self._ui_post_json(
                "/api/v1/voice_emotion/config",
                {"gx10_url": f"http://127.0.0.1:{gx_port}/v1/voice/emotion", "engine": "gx10"},
            )
            sample_wav = (
                ROOT_DIR / "assets" / "edge_models" / "voice_demo_samples" / "angry_stress.wav"
            ).read_bytes()

            # 4a. JSON wav_base64 -> angry_stress 触发木鱼解压
            an_json = self._ui_post_json(
                "/api/v1/voice_emotion/analyze",
                {
                    "wav_base64": base64.b64encode(sample_wav).decode("ascii"),
                    "engine": "gx10",
                    "speak": False,
                },
            )
            self.assertTrue(an_json["ok"])
            self.assertEqual(an_json["result"]["emotion"], "angry_stress")
            self.assertTrue(self.orch.moku_mode_active)
            self.assertEqual(an_json["ui_state"]["tuanzi_state"], "moku")
            self.assertGreaterEqual(an_json["ui_state"]["moku_count"], 1)

            # 4b. 原始 audio/wav POST -> tired_yawn 触发防困 drowsy
            req_wav = urllib.request.Request(
                f"http://127.0.0.1:{self.brain_port}/api/v1/voice_emotion/analyze?engine=gx10&speak=0",
                data=sample_wav,
                headers={"Content-Type": "audio/wav"},
                method="POST",
            )
            with urlopen_smart(req_wav, timeout=5.0) as r:
                an_raw = json.loads(r.read().decode("utf-8"))
            self.assertTrue(an_raw["ok"])
            self.assertEqual(an_raw["result"]["emotion"], "tired_yawn")
            self.assertEqual(an_raw["ui_state"]["tuanzi_state"], "drowsy")
            self.assertEqual(len(an_raw["voice_emotion"]["history"]), 2)

            # 4c. 路障 OBSTACLE 最高优先级守卫：激活路障后声音情绪不得覆盖 OBSTACLE
            self._ui_post_json(
                "/api/v1/hazard/scan",
                {"simulated_hazard": "fallen_tree", "synthesize_audio": False},
            )
            self.assertEqual(self._ui_get_json("/api/v1/state")["ui_state"]["tuanzi_state"], "obstacle")
            an_blocked = self._ui_post_json(
                "/api/v1/voice_emotion/analyze",
                {
                    "wav_base64": base64.b64encode(sample_wav).decode("ascii"),
                    "engine": "gx10",
                    "speak": False,
                },
            )
            self.assertTrue(an_blocked["ok"])
            self.assertTrue(an_blocked["result"].get("reaction_suppressed_by_hazard"))
            self.assertEqual(an_blocked["ui_state"]["tuanzi_state"], "obstacle")
            self._ui_post_json("/api/v1/hazard/clear", {})
        finally:
            gx_srv.shutdown()
            gx_srv.server_close()

        # 5. POST /api/v1/system/exit_to_launcher (Mac 非板端模拟返回原厂桌面)
        exit_res = self._ui_post_json("/api/v1/system/exit_to_launcher", {})
        self.assertTrue(exit_res["ok"])
        self.assertTrue(exit_res["simulated"])

    def test_travel_photo_media_listing_and_zip_export(self) -> None:
        """验证语音/网页真实旅拍抓拍、统一媒体相册列表、单图下载与一键 ZIP 打包导出闭环."""
        import io
        import time as _t
        import zipfile

        # 先生成一帧 latest_road.jpg 以验证媒体列表会正确排除它
        with urlopen_smart(f"http://127.0.0.1:{self.ui_port}/api/v1/camera/preview", timeout=5.0) as r:
            self.assertEqual(r.read()[:2], b"\xff\xd8")

        # 1. POST /api/v1/journal/photo（Web 端主动旅拍）
        p1 = self._ui_post_json(
            "/api/v1/journal/photo",
            {"caption": "西湖晚霞旅拍", "source": "web"},
        )
        self.assertTrue(p1["ok"])
        photo1 = p1["photo"]
        self.assertTrue(photo1["filename"].startswith("travel_"))
        self.assertTrue(photo1["filename"].endswith(".jpg"))
        self.assertEqual(photo1["category"], "travel")
        self.assertGreater(photo1["bytes"], 0)
        self.assertEqual(photo1["url"], f"/api/v1/snapshots/{photo1['filename']}")
        self.assertEqual(photo1["download_url"], f"/api/v1/media/download/photo/{photo1['filename']}")
        self.assertIn("旅拍照片已保存", p1["ui_state"]["subtitle_ai"])

        # 2. O5 语音工具 take_travel_photo（真实拍照入库）
        _t.sleep(0.05)
        p2 = self._ui_post_json(
            "/api/v1/harness/tool/take_travel_photo",
            {"caption": "语音拍前方霓虹夜景"},
        )
        self.assertTrue(p2["ok"])
        self.assertIn("旅拍相册", p2["spoken_reply"])
        photo2 = p2["photo"]
        self.assertTrue(photo2["filename"].startswith("travel_"))
        self.assertNotEqual(photo2["filename"], photo1["filename"])

        # 3. GET /api/v1/media/photos 列出全部照片与存储路径（排除 latest_road.jpg）
        media = self._ui_get_json("/api/v1/media/photos")
        self.assertTrue(media["ok"])
        self.assertGreaterEqual(media["count"], 2)
        fnames = [x["filename"] for x in media["photos"]]
        self.assertIn(photo1["filename"], fnames)
        self.assertIn(photo2["filename"], fnames)
        self.assertNotIn("latest_road.jpg", fnames)
        self.assertIn("photos", media["storage_dirs"])
        self.assertIn("dashcam", media["storage_dirs"])
        self.assertIsInstance(media["dashcam_clips"], list)

        # 4. GET /api/v1/media/download/photo/<fname> 单张原图下载（校验 attachment 头 + JPEG 数据）
        with urlopen_smart(
            f"http://127.0.0.1:{self.brain_port}/api/v1/media/download/photo/{photo2['filename']}",
            timeout=5.0,
        ) as r:
            cd = r.headers.get("Content-Disposition", "")
            self.assertIn("attachment", cd)
            self.assertIn(photo2["filename"], cd)
            jpg_dl = r.read()
            self.assertEqual(jpg_dl[:2], b"\xff\xd8")

        # 5. GET /api/v1/media/export_zip 一键打包导出（校验 PK\x03\x04 ZIP 头 + 有效压缩包内容）
        with urlopen_smart(
            f"http://127.0.0.1:{self.brain_port}/api/v1/media/export_zip",
            timeout=8.0,
        ) as r:
            cd_zip = r.headers.get("Content-Disposition", "")
            self.assertIn("attachment", cd_zip)
            self.assertIn("starcone_media_export.zip", cd_zip)
            zip_bytes = r.read()
            self.assertEqual(zip_bytes[:4], b"PK\x03\x04")
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                names = zf.namelist()
                self.assertIn("README.txt", names)
                self.assertIn(f"photos/{photo1['filename']}", names)
                self.assertIn(f"photos/{photo2['filename']}", names)
                self.assertNotIn("photos/latest_road.jpg", names)
                readme_txt = zf.read("README.txt").decode("utf-8")
                self.assertIn("StarCone", readme_txt)


class TestLowMemoryGuards(unittest.TestCase):
    def test_voice_emotion_session_is_lazy(self) -> None:
        from robot_ai.brain.voice_emotion import VoiceEmotionDetector

        det = VoiceEmotionDetector()
        self.assertIsNone(det._ort_sess)  # 初始化不创建 onnxruntime 会话
        self.assertIn(det.edge_ready, (True, False))
        det.maybe_unload_idle()  # 无会话时安全 no-op

    def test_journal_prune_keeps_latest_and_caps(self) -> None:
        import os
        from robot_ai.brain.journal import TripJournal

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for i in range(80):
                p = d / f"{1000 + i}_road_{i:04d}.jpg"
                p.write_bytes(b"\xff\xd8x")
                os.utime(p, (1000 + i, 1000 + i))
            for i in range(10):
                p = d / f"travel_2026_{i}.jpg"
                p.write_bytes(b"\xff\xd8x")
                os.utime(p, (5000 + i, 5000 + i))
            (d / "latest_road.jpg").write_bytes(b"\xff\xd8x")
            j = TripJournal(snapshot_dir=d)
            j.save_snapshot_bytes(b"\xff\xd8y", tag="road")
            jpgs = [p for p in d.glob("*.jpg") if p.name != "latest_road.jpg"]
            self.assertTrue((d / "latest_road.jpg").exists())
            self.assertLessEqual(len(jpgs), 60)
            self.assertEqual(len([p for p in jpgs if p.name.startswith("travel_")]), 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
