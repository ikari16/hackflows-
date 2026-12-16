"""【部署于 松果 CAM】启动本地屏幕表情 UI 服务与离线唤醒语音客户端."""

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
from robot_ai.pinecone.client import PineconeVoiceClient
from robot_ai.pinecone.ui_server import PineconeUIServer


def main() -> None:
    parser = argparse.ArgumentParser(description="启动松果 CAM 语音唤醒与屏幕表情节点")
    parser.add_argument("--config", type=str, default=None, help="config.json 路径")
    parser.add_argument("--gx10-url", type=str, default=None, help="华硕 GX10 网关地址，如 http://192.168.1.10:8080")
    parser.add_argument(
        "--forward-serial",
        action="store_true",
        help="由松果 CAM 本地串口转发 ESP32-S3 指令（机身内直连串口拓扑时开启）",
    )
    parser.add_argument("--no-mic", action="store_true", help="仅启动屏幕表情 UI 服务，不开启麦克风采集")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    cfg = load_config(args.config)
    if args.gx10_url:
        cfg["network"]["gx10_url_from_pinecone"] = args.gx10_url

    local_transport = None
    if args.forward_serial:
        cfg["hardware"]["esp32_transport"] = "serial"
        local_transport = create_esp32_transport(cfg)

    ui_srv = PineconeUIServer(
        gx10_url=cfg["network"]["gx10_url_from_pinecone"],
        host=cfg["network"]["pinecone_ui_host"],
        port=int(cfg["network"]["pinecone_ui_port"]),
    )
    ui_port = ui_srv.start_background()
    logging.info("可在松果 CAM 触摸屏浏览器全屏打开: http://127.0.0.1:%d", ui_port)

    client = PineconeVoiceClient(
        cfg,
        enable_speaker=True,
        local_esp32_transport=local_transport,
    )

    try:
        if args.no_mic or not client.audio_io.has_microphone():
            logging.info("当前运行于 UI 控制台监听模式（按 Ctrl+C 退出）...")
            while True:
                time.sleep(1.0)
        else:
            client.run_microphone_loop()
    except KeyboardInterrupt:
        logging.info("正在退出松果 CAM 节点...")
    finally:
        ui_srv.stop()
        if local_transport:
            local_transport.close()


if __name__ == "__main__":
    main()
