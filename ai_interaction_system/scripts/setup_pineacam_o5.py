"""【松果 CAM 板端一键配置脚本】严格遵循官方 1.1.12 config.example.json 生成 /root/o5_config.json.

特性：
  1. 完整继承 /maixapp/modelbest/current/apps/map_omni_cam2/config.example.json 全部字段（保留原厂 AEC 消回声校准音量 outputVolume=14）；
  2. 写入“星果燃油车 AI 行动副驾”专属 taskPrompt、builtin:zh-female-bright.wav 音色、video 实时全模态模式；
  3. 自动注入 8 个 StarCone 车载自定义 HTTP 工具（远距滑坡/倒树爆闪、氛围灯、下车防遗忘、类 Muse 安全门控、导航 ETA、四皮肤切换与敲木鱼/防困）；
  4. 可选 --enable-background 开启后台委派并直指本机动态多模型商代理（http://127.0.0.1:8080/v1），默认关闭以保证扫码免 Key 零报错首跑。
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.pinecone.harness_bridge import O5_COPILOT_TASK_PROMPT, build_o5_custom_http_tools

DEFAULT_EXAMPLE = Path("/maixapp/modelbest/current/apps/map_omni_cam2/config.example.json")
DEFAULT_TARGET = Path("/root/o5_config.json")
DEFAULT_HEADLESS_TARGET = Path("/root/o5_headless_config.json")


def generate_o5_config(
    base_cfg: dict,
    starcone_url: str = "http://127.0.0.1:8080",
    enable_background: bool = False,
    amap_key: str = "",
    voice: str = "builtin:zh-female-bright.wav",
    output_volume: Optional[int] = 92,
    input_volume: Optional[int] = 62,
    auto_start: bool = True,
    display_feeder_path: str = "/root/starcone/scripts/starcone_display_feeder.py",
    anti_self_interrupt: bool = True,
) -> dict:
    cfg = copy.deepcopy(base_cfg)

    fg = cfg.setdefault("foreground", {})
    fg["mode"] = "omni"
    fg["omniMode"] = "video"
    fg["protocolVersion"] = "5"
    fg["voice"] = voice
    fg["taskPrompt"] = O5_COPILOT_TASK_PROMPT
    fg["autoStartSession"] = bool(auto_start)

    audio = cfg.setdefault("audio", {})
    if output_volume is not None:
        audio["outputVolume"] = max(5, min(100, int(output_volume)))
    if input_volume is not None:
        audio["inputVolume"] = max(10, min(100, int(input_volume)))
    # 关闭远场自动增益(nearAgc)，避免展厅/车厢把远处闲聊声放大触发误唤醒
    audio["nearAgc"] = False
    if anti_self_interrupt:
        # 彻底杜绝播报尾音被自身回声触发 [打断] 吞掉最后几个字：
        # swref 硬件播放管道固有延迟约 641ms + ALSA 缓冲 ~250ms + 室内混响，gateTailMs=1800ms 且播放期彻底静音
        audio["micGateWhilePlaying"] = True
        audio["residualEchoGuard"] = True
        audio["gateTailMs"] = 1800
        audio["micDuckWhilePlaying"] = 0.0

    if enable_background:
        mem = cfg.setdefault("foregroundMemory", {})
        mem["enabled"] = True
        bg = cfg.setdefault("background", {})
        bg["enabled"] = True
        bg["endpoint"] = f"{starcone_url.rstrip('/')}/v1"
        bg["apiKey"] = "starcone-dynamic-router"
        bg["model"] = "starcone-active"
        bg["timeoutSeconds"] = 45
        bg["maxConcurrent"] = 1
        bg["systemPrompt"] = "你是星果燃油车副驾的后台深度执行代理，请调用工具并返回一句适合直接语音口播的简短中文结论。"

    tools = cfg.setdefault("tools", {})
    if amap_key:
        tools["amapApiKey"] = amap_key
    custom = tools.setdefault("custom", {})
    custom["http"] = build_o5_custom_http_tools(starcone_url)

    if display_feeder_path:
        dev = cfg.setdefault("device", {})
        dev["displayFeederPath"] = display_feeder_path
    else:
        dev = cfg.get("device")
        if isinstance(dev, dict):
            dev.pop("displayFeederPath", None)

    return cfg


def generate_o5_headless_config(
    base_cfg: dict,
    starcone_url: str = "http://127.0.0.1:8080",
    enable_background: bool = False,
    amap_key: str = "",
    voice: str = "builtin:zh-female-bright.wav",
    output_volume: Optional[int] = 92,
    input_volume: Optional[int] = 62,
    auto_start: bool = True,
    anti_self_interrupt: bool = True,
) -> dict:
    """生成给 starcone_voice_manager.py 使用的无头音频配置（不含 displayFeederPath，避免循环接管）."""
    cfg = generate_o5_config(
        base_cfg,
        starcone_url=starcone_url,
        enable_background=enable_background,
        amap_key=amap_key,
        voice=voice,
        output_volume=output_volume,
        input_volume=input_volume,
        auto_start=auto_start,
        display_feeder_path="",
        anti_self_interrupt=anti_self_interrupt,
    )
    cfg.setdefault("foreground", {})["omniMode"] = "audio"
    return cfg


def main() -> None:
    parser = argparse.ArgumentParser(description="生成松果 CAM O5 Harness 配置文件 /root/o5_config.json")
    parser.add_argument("--example", type=Path, default=DEFAULT_EXAMPLE, help="官方 config.example.json 路径")
    parser.add_argument("--output", type=Path, default=DEFAULT_TARGET, help="桌面 O5 Harness 输出路径（默认 /root/o5_config.json，含自动接管进入星果副驾）")
    parser.add_argument("--headless-output", type=Path, default=None, help="星果语音调度器无头音频配置路径（默认同目录 o5_headless_config.json）")
    parser.add_argument("--starcone-url", type=str, default="http://127.0.0.1:8080", help="本机 StarCone 服务地址")
    parser.add_argument("--amap-key", type=str, default="", help="可选：高德地图 Web Key")
    parser.add_argument("--voice", type=str, default="builtin:zh-female-bright.wav", help="O5 内置音色")
    parser.add_argument("--volume", type=int, default=92, help="扬声器软件音量 0-100 (默认 92，配合触屏硬件音量实时微调)")
    parser.add_argument("--input-volume", type=int, default=62, help="麦克风输入增益 10-100 (默认 62，近场防旁边闲聊误触)")
    parser.add_argument("--enable-background", action="store_true", help="开启后台多步委派（需在 /settings 配好支持 FC 的模型商或 GX10）")
    parser.add_argument("--no-auto-start", action="store_true", help="关闭进入 O5 自动开始会话")
    parser.add_argument("--default-ui", action="store_true", help="使用 O5 原厂拍摄预览界面（或无头模式）")
    parser.add_argument("--allow-barge-in", action="store_true", help="关闭播放时麦克风门控（允许随时插话打断，但嘈杂环境下可能自打断）")
    args = parser.parse_args()

    if args.example.exists():
        base_cfg = json.loads(args.example.read_text(encoding="utf-8"))
        print(f"[INFO] 已加载松果官方 1.1.12 基础模板: {args.example}")
    else:
        print(f"[WARN] 未找到 {args.example}，将使用内置兼容骨架生成预览配置")
        base_cfg = {"foreground": {}, "background": {}, "tools": {}, "audio": {}, "log": {"level": "info"}}

    merged = generate_o5_config(
        base_cfg,
        starcone_url=args.starcone_url,
        enable_background=args.enable_background,
        amap_key=args.amap_key,
        voice=args.voice,
        output_volume=args.volume,
        input_volume=args.input_volume,
        auto_start=not args.no_auto_start,
        display_feeder_path="" if args.default_ui else "/root/starcone/scripts/starcone_display_feeder.py",
        anti_self_interrupt=not args.allow_barge_in,
    )

    headless_cfg = generate_o5_headless_config(
        base_cfg,
        starcone_url=args.starcone_url,
        enable_background=args.enable_background,
        amap_key=args.amap_key,
        voice=args.voice,
        output_volume=args.volume,
        input_volume=args.input_volume,
        auto_start=not args.no_auto_start,
        anti_self_interrupt=not args.allow_barge_in,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")

    headless_out = args.headless_output or (args.output.parent / "o5_headless_config.json")
    headless_out.parent.mkdir(parents=True, exist_ok=True)
    headless_out.write_text(json.dumps(headless_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[OK] 已成功写入桌面 O5 Harness 配置: {args.output}（点桌面 O5 Harness 将自动进入星果副驾）")
    print(f"[OK] 已成功写入无头语音专用配置: {headless_out}（无 displayFeederPath，零冲突）")
    print(
        f"     音色: {merged['foreground']['voice']} | 播报音量: {merged.get('audio', {}).get('outputVolume')} "
        f"| 近场麦增益: {merged.get('audio', {}).get('inputVolume')} | nearAgc: {merged.get('audio', {}).get('nearAgc')} "
        f"| 防自打断: {merged.get('audio', {}).get('micGateWhilePlaying')}"
    )
    print(f"     已注入 {len(merged['tools']['custom']['http'])} 个 StarCone 车载与四皮肤自定义 HTTP 工具！")


if __name__ == "__main__":
    main()
