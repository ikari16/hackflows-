# HackFlows - 具身桌面机器人 AI 交互系统交付仓库

本仓库包含 **成员4（ik76）** 负责的完整 AI 交互系统交付物，已整理打包于 [`ai_interaction_system/`](./ai_interaction_system/) 文件夹中，面向 **松果 CAM + 华硕 GX10 超算 + ESP32-S3** 三端硬件架构设计，支持 **macOS / Windows / Linux** 跨平台开发联调与现场部署。

## 交付物导航

* **核心交付目录**：[`ai_interaction_system/`](./ai_interaction_system/)
* **使用与部署手册**：[`ai_interaction_system/README.md`](./ai_interaction_system/README.md)
* **系统架构与跨模块通信协议文档**：[`ai_interaction_system/docs/ARCHITECTURE_AND_PROTOCOL.md`](./ai_interaction_system/docs/ARCHITECTURE_AND_PROTOCOL.md)
* **供成员3（北辰浅港）对接的 ESP32-S3 协议参考固件**：[`ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino`](./ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino)

## 快速开始（macOS / Windows / Linux 通用）

```bash
cd ai_interaction_system

# 1. 运行 10 项全链路单元测试与三端集成测试
python3 tests/test_end_to_end.py

# 2. 一键启动三端仿真联调台（GX10 网关 + 虚拟 ESP32 + 松果屏幕动态表情 UI）
python3 scripts/start_all_local.py
# 启动后在浏览器打开 http://127.0.0.1:8090
```
