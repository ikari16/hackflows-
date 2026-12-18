"""【部署于华硕 GX10 私有超算】启动家庭/展台私有云 AI 网关服务（车上不放超算，由车端远程按需接入）."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.fsm import InteractionOrchestrator
from robot_ai.brain.server import GX10BrainServer
from robot_ai.config_loader import load_config
from robot_ai.hardware.transport import create_esp32_transport


def main() -> None:
    parser = argparse.ArgumentParser(description="启动华硕 GX10 私有云 AI 大脑网关")
    parser.add_argument("--config", type=str, default=None, help="自定义 config.json 路径")
    parser.add_argument("--port", type=int, default=None, help="覆盖 HTTP 监听端口")
    parser.add_argument(
        "--esp32",
        choices=["simulator", "serial", "tcp", "none"],
        default="none",
        help="ESP32-S3 连接方式（真车载架构下 ESP32 接松果，此处默认 none）",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    cfg = load_config(args.config)
    if args.port:
        cfg["network"]["gx10_port"] = args.port
    if args.esp32 != "none":
        cfg["hardware"]["esp32_transport"] = args.esp32

    orch_holder = []

    def on_sensor(msg: dict) -> None:
        if orch_holder:
            orch_holder[0].handle_sensor_message(msg, synthesize_audio=True)

    transport = (
        None if args.esp32 == "none" else create_esp32_transport(cfg, on_sensor_msg=on_sensor)
    )
    orch = InteractionOrchestrator(cfg, esp32_transport=transport)
    orch_holder.append(orch)

    server = GX10BrainServer(
        orch,
        host=cfg["network"]["gx10_host"],
        port=int(cfg["network"]["gx10_port"]),
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logging.info("收到退出信号，正在关闭 GX10 私有大脑网关...")
    finally:
        orch.close()
        server.stop()
        if transport:
            transport.close()


if __name__ == "__main__":
    main()
