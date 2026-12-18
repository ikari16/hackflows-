"""【单机全链路联调台】一键启动燃油车 AI 副驾全套服务（大脑网关 + 虚拟 ESP32 + 后置前视模拟 + 四页 Web UI + 终端交互台）."""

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
from robot_ai.pinecone.camera import RearRoadCamera
from robot_ai.pinecone.client import PineconeVoiceClient
from robot_ai.pinecone.ui_server import PineconeUIServer


def print_banner(gx10_port: int, ui_port: int) -> None:
    print("=" * 76)
    print("  星果 (StarCone) 经典燃油车 AI 副驾 - 全链路仿真与联调控制台 (无云台 V2)")
    print("=" * 76)
    print(f"  [1] 副驾纯享表情屏 (/face)      : http://127.0.0.1:{ui_port}/face")
    print(f"  [2] 车主账号与模型切换 (/settings): http://127.0.0.1:{ui_port}/settings")
    print(f"  [3] 台下导演无线遥控 (/director)  : http://127.0.0.1:{ui_port}/director")
    print(f"  [4] 今日出行旅拍手账 (/journal)   : http://127.0.0.1:{ui_port}/journal")
    print(f"  [5] 核心网关健康检查             : http://127.0.0.1:{gx10_port}/health")
    print("-" * 76)
    print("  终端快捷命令:")
    print("    直接输入中文句子         -> 模拟车载对话 / 控灯 / 看前路（如: 看看前面是什么并拍张照）")
    print("    /touch                  -> 模拟摸头解压 (Touch)")
    print("    /near                   -> 模拟上车靠近迎宾 (VL53L0X)")
    print("    /wave                   -> 模拟开车挥手盲操 (静音或后置旅拍)")
    print("    /brake                  -> 模拟急刹车告警 + 自动留证抓拍 (MPU6050)")
    print("    /demo intro|welcome|road_vision|brake_alert|comfort")
    print("    /quit                   -> 退出程序")
    print("=" * 76)


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    cfg = load_config()
    camera = RearRoadCamera(cfg)

    orch_ref = []
    esp_sim = SimulatedEsp32Transport(
        on_sensor_msg=lambda m: orch_ref[0].handle_sensor_message(m, synthesize_audio=False)
        if orch_ref
        else None
    )
    orch = InteractionOrchestrator(
        cfg,
        esp32_transport=esp_sim,
        camera_capture_fn=lambda: camera.capture_jpeg(allow_fallback=True),
    )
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

    client = PineconeVoiceClient(cfg, enable_speaker=False, camera=camera)
    print_banner(gx10_port, ui_port)

    try:
        while True:
            raw = input("\n[车主 / 车载传感器] > ").strip()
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
            elif raw == "/wave":
                res = orch.handle_sensor_message(
                    {"type": "event", "event": "wave", "data": {"distance_mm": 90}},
                    synthesize_audio=False,
                )
            elif raw == "/brake":
                res = orch.handle_sensor_message(
                    {"type": "event", "event": "hard_brake", "data": {"accel_x": -0.85, "roll": 3.0}},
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
            fm = ui.get("face_motion", {})
            print(f"  [星果 ({ui.get('emotion')}) | 引擎: {ui.get('source_engine')}] {ui.get('subtitle_ai')}")
            print(f"  [屏幕动效] motion={fm.get('motion')} eye=({fm.get('eye_x')}, {fm.get('eye_y')})")
            if res.get("esp32_json_line"):
                print(f"  [ESP32 V2 帧] {res.get('esp32_json_line')}")
            if res.get("snapshot_url"):
                print(f"  [后置旅拍存图] http://127.0.0.1:{ui_port}{res.get('snapshot_url')}")
    except (KeyboardInterrupt, EOFError):
        print("\n正在关闭服务...")
    finally:
        orch.close()
        ui_srv.stop()
        gx10_srv.stop()
        esp_sim.close()


if __name__ == "__main__":
    main()
