"""【单机全链路联调台】一键启动 GX10 大脑网关 + 虚拟 ESP32-S3 + 松果 CAM 屏幕表情 Web 界面 + 终端交互台."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.fsm import InteractionOrchestrator
from robot_ai.brain.server import GX10BrainServer
from robot_ai.config_loader import load_config
from robot_ai.hardware.transport import SimulatedEsp32Transport
from robot_ai.pinecone.client import PineconeVoiceClient
from robot_ai.pinecone.ui_server import PineconeUIServer


def print_banner(gx10_port: int, ui_port: int) -> None:
    print("=" * 74)
    print("  星果 (StarCone) 具身 AI 交互系统 - 三端一体化仿真与联调控制台")
    print("=" * 74)
    print(f"  [1] 华硕 GX10 AI 网关 API : http://127.0.0.1:{gx10_port}/health")
    print(f"  [2] 松果 CAM 屏幕表情 UI  : http://127.0.0.1:{ui_port}")
    print("  [3] 虚拟 ESP32-S3 执行器  : 已在线 (实时打印 MG90S 舵机与 WS2812 帧)")
    print("-" * 74)
    print("  终端快捷命令:")
    print("    直接输入中文句子       -> 模拟语音对话/控制 (如: 把灯调成紫色并向右看)")
    print("    /touch                 -> 模拟 ESP32 触摸传感器(摸头)")
    print("    /near                  -> 模拟 VL53L0X 激光测距有人靠近(260mm)")
    print("    /shake                 -> 模拟 MPU6050 剧烈摇晃告警")
    print("    /demo intro|patrol|dance -> 触发比赛现场备用演示剧本")
    print("    /quit                  -> 退出程序")
    print("=" * 74)


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    cfg = load_config()

    orch_ref = []
    esp_sim = SimulatedEsp32Transport(
        on_sensor_msg=lambda m: orch_ref[0].handle_sensor_message(m, synthesize_audio=False)
        if orch_ref
        else None
    )
    orch = InteractionOrchestrator(cfg, esp32_transport=esp_sim)
    orch_ref.append(orch)

    gx10_srv = GX10BrainServer(orch, host="127.0.0.1", port=int(cfg["network"]["gx10_port"]))
    gx10_port = gx10_srv.start_background()
    cfg["network"]["gx10_url_from_pinecone"] = f"http://127.0.0.1:{gx10_port}"

    ui_srv = PineconeUIServer(
        gx10_url=cfg["network"]["gx10_url_from_pinecone"],
        host="127.0.0.1",
        port=int(cfg["network"]["pinecone_ui_port"]),
    )
    ui_port = ui_srv.start_background()

    client = PineconeVoiceClient(cfg, enable_speaker=False)
    print_banner(gx10_port, ui_port)

    try:
        while True:
            raw = input("\n[你 / 传感器] > ").strip()
            if not raw:
                continue
            if raw in ("/quit", "/exit", "exit", "quit"):
                break

            if raw == "/touch":
                res = orch.handle_sensor_message(
                    {"type": "event", "event": "touch", "data": {"pressed": True}},
                    synthesize_audio=False,
                )
            elif raw == "/near":
                orch.state = orch.state.__class__("IDLE")
                res = orch.handle_sensor_message(
                    {"type": "event", "event": "proximity", "data": {"distance_mm": 260}},
                    synthesize_audio=False,
                )
            elif raw == "/shake":
                res = orch.handle_sensor_message(
                    {"type": "event", "event": "imu_alert", "data": {"roll": 48.0, "shake": True}},
                    synthesize_audio=False,
                )
            elif raw.startswith("/demo"):
                parts = raw.split()
                scene = parts[1] if len(parts) > 1 else "intro"
                res = orch.trigger_demo_scene(scene, synthesize_audio=False)
            else:
                res = client.process_text_utterance(
                    raw, require_wake_word=False, synthesize_audio=False
                )

            if not res:
                print("  (冷却中或未触发)")
                continue

            ui = res.get("ui_state", {})
            print(f"  [星果 ({ui.get('emotion')}) | 引擎: {ui.get('source_engine')}] {ui.get('subtitle_ai')}")
            print(f"  [ESP32 JSON 帧] {res.get('esp32_json_line')}")
            sim_state = esp_sim.get_simulator_state()
            print(
                f"  [虚拟硬件状态] MG90S(Yaw={sim_state['yaw_servo']}°, Pitch={sim_state['pitch_servo']}°) | "
                f"WS2812({sim_state['light_mode']}, RGB={sim_state['light_rgb']}, 亮度={sim_state['light_brightness']}%)"
            )
    except (KeyboardInterrupt, EOFError):
        print("\n正在关闭服务...")
    finally:
        ui_srv.stop()
        gx10_srv.stop()
        esp_sim.close()


if __name__ == "__main__":
    main()
