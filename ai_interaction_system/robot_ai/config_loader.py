"""统一配置加载与运行时账号/模型商持久化模块（支持松果内置优先 + 多模型商热切换）."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any, Dict

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "config.json"


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def get_runtime_profile_path(cfg: Dict[str, Any]) -> Path:
    rel = cfg.get("system", {}).get("runtime_profile_path", "./config/runtime_profile.json")
    p = Path(rel)
    if p.is_absolute():
        return p
    return (DEFAULT_CONFIG_PATH.parent.parent / p).resolve()


def save_runtime_profile(cfg: Dict[str, Any], profile: Dict[str, Any]) -> Path:
    """持久化用户登录账号与选定的模型商/API 配置，重启不丢失."""
    path = get_runtime_profile_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)
    return path


def load_config(config_path: str | Path | None = None, load_runtime: bool = True) -> Dict[str, Any]:
    """加载系统配置，合并持久化账号配置并应用环境变量覆盖."""
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    with path.open("r", encoding="utf-8") as f:
        cfg: Dict[str, Any] = json.load(f)

    cfg = copy.deepcopy(cfg)

    if load_runtime:
        runtime_path = get_runtime_profile_path(cfg)
        if runtime_path.exists():
            try:
                with runtime_path.open("r", encoding="utf-8") as rf:
                    runtime_override = json.load(rf)
                if isinstance(runtime_override, dict):
                    cfg = _deep_merge(cfg, runtime_override)
            except (OSError, json.JSONDecodeError):
                pass

    # 环境变量覆盖（方便部署脚本和容器一键注入）
    if os.getenv("ROBOT_ESP32_TRANSPORT"):
        cfg["hardware"]["esp32_transport"] = os.environ["ROBOT_ESP32_TRANSPORT"]
    if os.getenv("ROBOT_SERIAL_PORT"):
        cfg["hardware"]["serial"]["port"] = os.environ["ROBOT_SERIAL_PORT"]
    if os.getenv("ROBOT_ESP32_TCP_HOST"):
        cfg["hardware"]["tcp"]["host"] = os.environ["ROBOT_ESP32_TCP_HOST"]
    if os.getenv("ROBOT_GX10_URL"):
        cfg["network"]["gx10_url_from_pinecone"] = os.environ["ROBOT_GX10_URL"]
    if os.getenv("ROBOT_ACTIVE_PROVIDER"):
        cfg["ai_backends"]["active_provider"] = os.environ["ROBOT_ACTIVE_PROVIDER"]
    if os.getenv("PINECONE_MODEL_BASE_URL"):
        cfg["ai_backends"]["providers"]["pinecone_builtin"]["base_url"] = os.environ[
            "PINECONE_MODEL_BASE_URL"
        ]
    if os.getenv("GX10_LOCAL_BASE_URL"):
        cfg["ai_backends"]["providers"]["gx10_private"]["base_url"] = os.environ[
            "GX10_LOCAL_BASE_URL"
        ]

    return cfg
