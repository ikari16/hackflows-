"""【松果 CAM 真车载部署入口】支持两种运行模式：
  1. --harness-companion (推荐!): 配合松果官方 O5 Harness 同机共存——O5 独占麦克风/喇叭/后置镜头跑实时全模态
     MiniCPM-o 5，本进程仅占 ~25MB 内存，专职提供 7 个 O5 HTTP 自定义工具、串口控 ESP32-S3、手机四页控制台
     与 /v1/chat/completions 动态多模型商代理（彻底避免硬件设备冲突！）
  2. 独立全权模式 (默认不带 --harness-companion): 本进程接管抓拍、语音播报与四页 Web UI，无需启动 O5 Harness。
"""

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
from robot_ai.pinecone.board_env import PineacamBusyGuard
from robot_ai.pinecone.camera import RearRoadCamera
from robot_ai.pinecone.client import PineconeVoiceClient
from robot_ai.pinecone.ui_server import PineconeUIServer


def main() -> None:
    parser = argparse.ArgumentParser(description="启动松果 CAM 燃油车 AI 副驾服务")
    parser.add_argument("--config", type=str, default=None, help="自定义 config.json 路径")
    parser.add_argument(
        "--esp32",
        choices=["native", "serial", "tcp", "simulator"],
        default="simulator",
        help="硬件传感器模式（native=松果板载LSM6DSOW IMU单机一体，serial=外接ESP32串口，simulator=仿真）",
    )
    parser.add_argument("--serial-port", type=str, default=None, help="覆盖串口路径，如 /dev/ttyUSB0 或 /dev/ttyS1")
    parser.add_argument("--ui-port", type=int, default=None, help="覆盖四页 Web UI 端口（默认 8090）")
    parser.add_argument(
        "--harness-companion",
        action="store_true",
        help="松果 O5 Harness 共存伴侣模式（不抢占麦克风/扬声器，支持安全单次后置拍照路障巡检 + HTTP 工具 + 串口 + 网页）",
    )
    parser.add_argument(
        "--disable-camera",
        action="store_true",
        help="禁用本进程后置摄像头单次抓拍（仅当 O5 Harness 运行在 video 模式占用镜头时使用）",
    )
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
            # O5 Harness 共存模式下不抢占扬声器，仅更新状态/灯光并按需合成
            orch_holder[0].handle_sensor_message(msg, synthesize_audio=(not args.harness_companion))

    transport = create_esp32_transport(cfg, on_sensor_msg=on_sensor)
    capture_fn = (
        None
        if args.disable_camera
        else (lambda: camera.capture_jpeg(allow_fallback=True))
    )
    orch = InteractionOrchestrator(
        cfg,
        esp32_transport=transport,
        camera_capture_fn=capture_fn,
        camera_stream_fn=(None if args.disable_camera else camera.iter_mjpeg_frames),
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

    mode_label = "O5 Harness 共存伴侣模式（零外设冲突）" if args.harness_companion else "独立全权模式"
    logging.info("=" * 70)
    logging.info("星果 (StarCone) 燃油车 AI 副驾已就绪 —— [%s]", mode_label)
    logging.info("  • O5 Harness HTTP 工具前缀 : http://127.0.0.1:%d/api/v1/harness/tool/", brain_port)
    logging.info("  • O5 后台动态模型代理      : http://127.0.0.1:%d/v1", brain_port)
    logging.info("  • 车主手机伴侣主控页       : http://<松果IP>:%d/app", ui_port)
    logging.info("  • 专业一体化调试台         : http://<松果IP>:%d/debug", ui_port)
    logging.info("  • 手机/电脑纯享四皮肤屏    : http://<松果IP>:%d/tuanzi", ui_port)
    logging.info("  • 手机设置与下车清单       : http://<松果IP>:%d/settings", ui_port)
    logging.info("  • 今日出行旅拍手账         : http://<松果IP>:%d/journal", ui_port)
    logging.info("=" * 70)

    busy_guard = PineacamBusyGuard()
    if not args.harness_companion:
        busy_guard.acquire()

    client = None
    if not args.harness_companion:
        client = PineconeVoiceClient(cfg, enable_speaker=True, camera=camera)
        client.start_audio_poller()

    try:
        if args.harness_companion or args.no_mic or (client and not client.audio_io.has_microphone()):
            logging.info("服务常驻运行中（按 Ctrl+C 安全退出）...")
            while True:
                time.sleep(1.0)
        elif client is not None:
            client.run_microphone_loop()
    except KeyboardInterrupt:
        logging.info("正在安全关闭车载副驾系统...")
    finally:
        if client is not None:
            client.stop_audio_poller()
        busy_guard.release()
        camera.close()
        orch.close()
        ui_srv.stop()
        brain_srv.stop()
        transport.close()


if __name__ == "__main__":
    main()
