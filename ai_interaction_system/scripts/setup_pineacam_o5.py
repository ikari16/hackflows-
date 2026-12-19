"""【松果 CAM 板端一键配置脚本】严格遵循官方 docs/03-CPM-Harness.md 规范生成 /root/o5_config.json.

功能：
  1. 自动从 /maixapp/modelbest/current/apps/map_omni_cam2/config.example.json 完整拷贝基础字段（绝不漏字段）；
  2. 写入“星果燃油车 AI 行动副驾”专属 taskPrompt、zh-female-bright 音色、video 全模态模式与防回声友好音量；
  3. 自动注册 7 个 StarCone 自定义 HTTP 工具（远距路障预警爆闪 / 控灯 / 下车防遗忘 / Muse 安全门控 / 导航）；
  4. 可选开启 background 后台多步委派，直接指向本机动态多模型商代理（http://127.0.0.1:8080/v1），
     实现在手机 /settings 页面热切换 MAP/GX10/通义/DeepSeek 而无需重启 O5 Harness！
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.pinecone.harness_bridge import O5_COPILOT_TASK_PROMPT, build_o5_custom_http_tools

DEFAULT_EXAMPLE = Path("/maixapp/modelbest/current/apps/map_omni_cam2/config.example.json")
DEFAULT_TARGET = Path("/root/o5_config.json")


def generate_o5_config(
    base_cfg: dict,
    starcone_url: str = "http://127.0.0.1:8080",
    enable_background: bool = True,
    amap_key: str = "",
    voice: str = "builtin:zh-female-bright",
    output_volume: int = 72,
    auto_start: bool = False,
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
    audio["outputVolume"] = max(20, min(100, int(output_volume)))

    # 前台记忆保持开启，支撑长途连续上下文与无缝续接
    mem = cfg.setdefault("foregroundMemory", {})
    mem["enabled"] = True

    if enable_background:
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

    return cfg


def main() -> None:
    parser = argparse.ArgumentParser(description="生成松果 CAM O5 Harness 配置文件 /root/o5_config.json")
    parser.add_argument("--example", type=Path, default=DEFAULT_EXAMPLE, help="官方 config.example.json 路径")
    parser.add_argument("--output", type=Path, default=DEFAULT_TARGET, help="输出路径（默认 /root/o5_config.json）")
    parser.add_argument("--starcone-url", type=str, default="http://127.0.0.1:8080", help="本机 StarCone 服务地址")
    parser.add_argument("--amap-key", type=str, default="", help="可选：填入高德地图 Web Key 同步开启 O5 原生 map_search")
    parser.add_argument("--voice", type=str, default="builtin:zh-female-bright", help="O5 内置音色")
    parser.add_argument("--volume", type=int, default=72, help="外放音量 0~100（过高易有回声，建议 65~75）")
    parser.add_argument("--no-background", action="store_true", help="暂不开启后台委派模型")
    parser.add_argument("--auto-start", action="store_true", help="进入 O5 Harness 应用自动开始会话")
    args = parser.parse_args()

    if args.example.exists():
        base_cfg = json.loads(args.example.read_text(encoding="utf-8"))
        print(f"[INFO] 已加载松果官方基础模板: {args.example}")
    else:
        print(f"[WARN] 未找到 {args.example}，将使用内置兼容骨架生成预览配置（上板请用默认路径运行）")
        base_cfg = {"foreground": {}, "background": {}, "tools": {}, "audio": {}, "log": {"level": "info"}}

    merged = generate_o5_config(
        base_cfg,
        starcone_url=args.starcone_url,
        enable_background=not args.no_background,
        amap_key=args.amap_key,
        voice=args.voice,
        output_volume=args.volume,
        auto_start=args.auto_start,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] 已成功写入松果 O5 Harness 配置: {args.output}")
    print(f"     已注入 {len(merged['tools']['custom']['http'])} 个 StarCone 车载自定义 HTTP 工具！")
    print("     提醒：写完配置前请先在松果首页退出 O5 Harness，写完后再重新点开「O5 Harness」即可生效！")


if __name__ == "__main__":
    main()
