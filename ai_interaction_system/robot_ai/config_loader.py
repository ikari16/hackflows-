"""统一配置加载模块，支持 JSON 配置文件与环境变量覆盖."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any, Dict

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "config.json"


def load_config(config_path: str | Path | None = None) -> Dict[str, Any]:
    """加载系统配置并应用环境变量覆盖."""
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    with path.open("r", encoding="utf-8") as f:
        cfg: Dict[str, Any] = json.load(f)

    cfg = copy.deepcopy(cfg)

    # 支持常用环境变量快捷覆盖，便于在松果 CAM 与华硕 GX10 上通过启动脚本传参
    if os.getenv("ROBOT_ESP32_TRANSPORT"):
        cfg["hardware"]["esp32_transport"] = os.environ["ROBOT_ESP32_TRANSPORT"]
    if os.getenv("ROBOT_SERIAL_PORT"):
        cfg["hardware"]["serial"]["port"] = os.environ["ROBOT_SERIAL_PORT"]
    if os.getenv("ROBOT_ESP32_TCP_HOST"):
        cfg["hardware"]["tcp"]["host"] = os.environ["ROBOT_ESP32_TCP_HOST"]
    if os.getenv("ROBOT_GX10_URL"):
        cfg["network"]["gx10_url_from_pinecone"] = os.environ["ROBOT_GX10_URL"]
    if os.getenv("ROBOT_LLM_MODE"):
        cfg["ai_backends"]["llm_mode"] = os.environ["ROBOT_LLM_MODE"]
    if os.getenv("ROBOT_CLOUD_BASE_URL"):
        cfg["ai_backends"]["cloud_llm"]["base_url"] = os.environ["ROBOT_CLOUD_BASE_URL"]
    if os.getenv("ROBOT_CLOUD_MODEL"):
        cfg["ai_backends"]["cloud_llm"]["model"] = os.environ["ROBOT_CLOUD_MODEL"]
    if os.getenv("ROBOT_GX10_LOCAL_URL"):
        cfg["ai_backends"]["gx10_local_llm"]["base_url"] = os.environ["ROBOT_GX10_LOCAL_URL"]
    if os.getenv("ROBOT_GX10_LOCAL_MODEL"):
        cfg["ai_backends"]["gx10_local_llm"]["model"] = os.environ["ROBOT_GX10_LOCAL_MODEL"]

    return cfg
