"""【真正车载独立模式 · 部署于松果 CAM】车上无需超算！松果单机直跑大脑网关 + 四页 UI + 语音唤醒 + 后置前视眼 + 串口直连 ESP32."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.fsm import InteractionOrchestrator
from robot_ai.brain.server import GX10BrainServer
from robot_ai.config_loader import load_config
from robot_ai.hardware.transport import create_esp32_transport
from robot_ai.pinecone.camera import RearRoadCamera
from robot_ai.pinecone.client import PineconeVoiceClient
from robot_ai.pinecone.ui_server import PineconeUIServer


def main() -> None:
    parser = argparse.ArgumentParser(description="启动松果 CAM 燃油车 AI 副驾独立一体机（无需车内放超算）")
    parser.add_argument("--config", type=str, default=None, help="自定义 config.json 路径")
    parser.add_argument(
        "--esp32",
        choices=["serial", "tcp", "simulator"],
        default="serial",
        help="ESP32-S3 连接方式（实车推荐 serial 串口直连）",
    )
    parser.add_argument("--serial-port", type=str, default=None, help="覆盖串口路径，如 /dev/ttyUSB0 或 /dev/ttyS1")
    parser.add_argument("--ui-port", type=int, default=None, help="覆盖四页 Web UI 端口（默认 8090）")
    parser.add_argument("--no-mic", action="store_true", help="仅启动 UI 与 API 服务，不开启麦克风循环")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    cfg = load_config(args.config)
    cfg["hardware"]["esp32_transport"] = args.esp32
    if args.serial_port:
        cfg["hardware"]["serial"]["port"] = args.serial_port
    if args.ui_port:
        cfg["network"]["pinecone_ui_port"] = args.ui_port

    camera = RearRoadCamera(cfg)
    orch_holder = []

    def on_sensor(msg: dict) -> None:
        if orch_holder:
            orch_holder[0].handle_sensor_message(msg, synthesize_audio=True)

    transport = create_esp32_transport(cfg, on_sensor_msg=on_sensor)
    orch = InteractionOrchestrator(
        cfg,
        esp32_transport=transport,
        camera_capture_fn=lambda: camera.capture_jpeg(allow_fallback=True),
    )
    orch_holder.append(orch)

    brain_srv = GX10BrainServer(
        orch,
        host=cfg["network"]["gx10_host"],
        port=int(cfg["network"]["gx10_port"]),
    )
    brain_port = brain_srv.start_background()
    cfg["network"]["gx10_url_from_pinecone"] = f"http://127.0.0.1:{brain_port}"

    ui_srv = PineconeUIServer(
        gx10_url=cfg["network"]["gx10_url_from_pinecone"],
        host=cfg["network"]["pinecone_ui_host"],
        port=int(cfg["network"]["pinecone_ui_port"]),
    )
    ui_port = ui_srv.start_background()

    logging.info("=" * 68)
    logging.info("星果 (StarCone) 燃油车 AI 副驾独立一体机已就绪！")
    logging.info("  • 松果触摸屏纯享萌脸 : http://127.0.0.1:%d/face", ui_port)
    logging.info("  • 手机账号与模型切换 : http://<松果IP>:%d/settings", ui_port)
    logging.info("  • 台下导演无线遥控台 : http://<松果IP>:%d/director", ui_port)
    logging.info("  • 今日出行旅拍手账页 : http://<松果IP>:%d/journal", ui_port)
    logging.info("=" * 68)

    client = PineconeVoiceClient(cfg, enable_speaker=True, camera=camera)
    client.start_audio_poller()

    try:
        if args.no_mic or not client.audio_io.has_microphone():
            logging.info("当前运行于 UI + 传感器 + 后台播报模式（按 Ctrl+C 退出）...")
            while True:
                time.sleep(1.0)
        else:
            client.run_microphone_loop()
    except KeyboardInterrupt:
        logging.info("正在安全关闭车载副驾系统...")
    finally:
        client.stop_audio_poller()
        orch.close()
        ui_srv.stop()
        brain_srv.stop()
        transport.close()


if __name__ == "__main__":
    main()
