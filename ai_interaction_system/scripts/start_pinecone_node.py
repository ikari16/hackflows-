"""【部署于松果 CAM · 连接远端华硕 GX10 私有大脑模式】启动本地四页 UI、防回声语音循环、后置抓拍与串口双向桥接."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.config_loader import load_config
from robot_ai.hardware.transport import create_esp32_transport
from robot_ai.pinecone.camera import RearRoadCamera
from robot_ai.pinecone.client import PineconeVoiceClient
from robot_ai.pinecone.ui_server import PineconeUIServer


def main() -> None:
    parser = argparse.ArgumentParser(description="启动松果 CAM 节点（对接远端 GX10 私有超算大脑）")
    parser.add_argument("--config", type=str, default=None, help="config.json 路径")
    parser.add_argument("--gx10-url", type=str, default=None, help="华硕 GX10 网关地址，如 http://192.168.1.10:8080")
    parser.add_argument(
        "--forward-serial",
        action="store_true",
        help="松果 CAM 本地串口双向转发 ESP32-S3 指令与车载传感器事件",
    )
    parser.add_argument("--no-mic", action="store_true", help="仅启动四页 UI 与音频队列播报，不开启麦克风循环")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    cfg = load_config(args.config)
    if args.gx10_url:
        cfg["network"]["gx10_url_from_pinecone"] = args.gx10_url

    client_holder = []

    def on_local_sensor(msg: dict) -> None:
        if client_holder:
            client_holder[0].forward_sensor_event(msg)

    local_transport = None
    if args.forward_serial:
        cfg["hardware"]["esp32_transport"] = "serial"
        local_transport = create_esp32_transport(cfg, on_sensor_msg=on_local_sensor)

    ui_srv = PineconeUIServer(
        gx10_url=cfg["network"]["gx10_url_from_pinecone"],
        host=cfg["network"]["pinecone_ui_host"],
        port=int(cfg["network"]["pinecone_ui_port"]),
    )
    ui_port = ui_srv.start_background()
    logging.info("松果 CAM 触摸屏请全屏打开: http://127.0.0.1:%d/face", ui_port)

    camera = RearRoadCamera(cfg)
    client = PineconeVoiceClient(
        cfg,
        enable_speaker=True,
        local_esp32_transport=local_transport,
        camera=camera,
    )
    client_holder.append(client)
    client.start_audio_poller()

    try:
        if args.no_mic or not client.audio_io.has_microphone():
            logging.info("当前运行于 UI + 后台音频播报 + 串口桥模式（按 Ctrl+C 退出）...")
            while True:
                time.sleep(1.0)
        else:
            client.run_microphone_loop()
    except KeyboardInterrupt:
        logging.info("正在退出松果 CAM 节点...")
    finally:
        client.stop_audio_poller()
        ui_srv.stop()
        if local_transport:
            local_transport.close()


if __name__ == "__main__":
    main()
