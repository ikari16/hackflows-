"""【部署于 华硕 GX10 超算】启动 AI 决策大脑网关服务."""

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
    parser = argparse.ArgumentParser(description="启动华硕 GX10 AI 决策网关服务")
    parser.add_argument("--config", type=str, default=None, help="自定义 config.json 路径")
    parser.add_argument("--port", type=int, default=None, help="覆盖 HTTP 监听端口")
    parser.add_argument(
        "--esp32",
        choices=["simulator", "serial", "tcp", "none"],
        default=None,
        help="ESP32-S3 连接方式 (若选择 none 则由松果 CAM 侧串口转发)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    cfg = load_config(args.config)
    if args.port:
        cfg["network"]["gx10_port"] = args.port
    if args.esp32 and args.esp32 != "none":
        cfg["hardware"]["esp32_transport"] = args.esp32

    orch_holder = []

    def on_sensor(msg: dict) -> None:
        if orch_holder:
            orch_holder[0].handle_sensor_message(msg, synthesize_audio=False)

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
        logging.info("收到退出信号，正在关闭 GX10 服务...")
    finally:
        server.stop()
        if transport:
            transport.close()


if __name__ == "__main__":
    main()
