# AGENTS.md — StarCone 星果（给 Codex / Coding Agent 的项目总入口）

> 本文件供 **OpenAI Codex** 及其他 Coding Agent 在打开本仓库时自动读取，快速掌握项目现状、核心约束、真机环境与下一步任务。
> 更详细的交接说明与复制即用提示词见 [`docs/CODEX_HANDOFF.md`](./docs/CODEX_HANDOFF.md)。

---

## 1. 项目一句话定位
**StarCone 星果**：面向**没有智能驾驶的传统燃油车**的独立中控台 AI 行动副驾。
- **硬件**：松果 CAM（MaixCAM2 / AX630C，正面 2.4 寸 `640×480` 触摸屏+双麦+扬声器，背面**固定视角**后置摄像头）+ ESP32-S3（WS2812 灯环、MPU6050/MPU6500 六轴 IMU、VL53L0X 测距、触摸、可选 KY-037）+ 华硕 Ascent GX10 超算（**不在车上**，用于私有云推理与远距路障模型微调）。
- **硬性产品决策**：**已彻底取消双轴 MG90S 舵机云台**，不要重新引入云台/舵机角度控制。
- **模型优先级**：松果内置 / OpenBMB MAP 平台优先（`O5 Harness 1.1.12` / `MiniCPM-o 5` 实时语音 + `MiniCPM-V-4.7-35B-A3B` 视觉），支持热切换 GX10 / 通义 / DeepSeek / 豆包 / 智谱 / 自定义 API / 离线兜底。

---

## 2. 仓库核心目录与关键文件
- `README.md` — 项目总览、真实落地进度表、一键启动命令
- `docs/CODEX_HANDOFF.md` — **Codex 无缝交接手册（含推荐首条 Prompt）**
- `docs/PROJECT_STATUS_AND_ROADMAP.md` — 已完成资产清单、未落地缺口与 P0→P2 路线图
- `docs/API_AND_INTERFACE_SPEC.md` — 全量 24+ HTTP API、8 个 O5 自定义工具、ESP32 V2.2 协议、导航/手机联动规范
- `docs/ARCHITECTURE_AND_PROTOCOL.md` — V2.1 架构拓扑与松果 4 进程外设独占设计
- `docs/TEAM_WORKFLOW_AND_HANDOFF.md` — 五人团队 1 对 1 交接包与 4 分钟路演剧本
- `ai_interaction_system/` — 核心代码工作区：
  - `robot_ai/brain/fsm.py` — 全局状态机（单调时钟 `time.monotonic()`、四皮肤、持久 `moku`、`OBSTACLE` 最高优锁、Muse 负荷门控、`sound_impact`/`knock_clap`/`engine_off`）
  - `robot_ai/brain/server.py` — 零第三方依赖多线程网关（`:8080`），含 ALSA 硬件音量 API 与 `/v1/chat/completions` 代理
  - `robot_ai/brain/hazard_detector.py` — 远距非标路障检测器（ROI 裁剪 + VLM）
  - `robot_ai/brain/muse_agent.py` — 类 Muse 代理 + MPU 驾驶负荷门控 + Webhook 发送
  - `robot_ai/brain/navigation.py` — 高德 Web API 路线 ETA & 加油站 POI（无 Key 内置兜底）
  - `robot_ai/pinecone/wake_words.py` — 自定义中文唤醒词管理 + 20,888 汉字转 NPU 拼音（默认「团子」）
  - `robot_ai/pinecone/harness_bridge.py` — 8 个 O5 Harness 自定义 HTTP 工具
  - `robot_ai/pinecone/debug_hub_html.py` — 哑光工业风集成控制台（`/debug` & `/console`，电脑左侧栏 + 手机底栏 5 标签）
  - `robot_ai/pinecone/ui_server.py` — 6 页同源反代 Web UI（`:8090`）
  - `scripts/pineacam_face_display.py` — 2.4 寸 `640×480` 思源黑体中文极简主屏 + 二级哑光控制台
  - `scripts/starcone_kws_worker.py` — AX630C NPU 离线拼音唤醒词子进程（`am_3332_192_int8.mud`）
  - `scripts/starcone_voice_manager.py` — NPU 唤醒词 ↔ O5 `--headless --mode audio` 麦克风独占调度器
  - `scripts/run_tuanzi_on_board.sh` / `restore_launcher.sh` / `deploy_to_pineacam.sh`
  - `firmware_reference/esp32s3_protocol_demo.ino` — ESP32-S3 V2.2 固件（原生 I2C 兼容 MPU6050/MPU6500、怠速微震动识别熄火、可选 KY-037）
  - `training/GX10_HAZARD_FINETUNE_GUIDE.md` — **华硕 GX10 远距路障微调训练全流程指南**
  - `tests/test_end_to_end.py` — 10 项全链路单元与端到端测试

---

## 3. 必跑验证命令
```bash
cd ai_interaction_system
python3 tests/test_end_to_end.py
```
**当前基线**：`Ran 10 tests ... OK`（约 2 秒）。每次修改后端/协议/UI 后必须保证 10/10 通过。

---

## 4. 松果 CAM 真机环境与防踩坑铁律
- **SSH 信息**：`root@192.168.43.23`（Wi-Fi，同手机热点），密码 `sipeed`（连接时加 `-o PubkeyAuthentication=no -o PreferredAuthentications=password,keyboard-interactive`）。
- **板端路径**：`/root/starcone/`；配置文件 `/root/o5_config.json`；Web 控制台 `http://192.168.43.23:8090/debug`；四皮肤大屏 `http://192.168.43.23:8090/tuanzi`。
- **绝不违反的 4 条硬件铁律**：
  1. **严禁修改 `/maixapp/modelbest/`**（官方 OTA 管理）；用户配置只写 `/root/o5_config.json`。
  2. **显示独占**：启动原生 `display.Display(640, 480)` 前必须 `systemctl stop launcher.service` 且清理 `launcher_daemon`/`launcher`，否则报 `VO init failed (0x80038a80)`。
  3. **麦克风独占**：`starcone_kws_worker.py` 与 `o5-harness-rs` 不能同时打开 `hw:0,0`，必须由 `starcone_voice_manager.py` 互斥调度。
  4. **摄像头 `AX_POOL` 防崩**：单次 MaixPy 抓拍后必须立刻 `cam.close()` 再发模型 API 请求。
- **绝不提交敏感信息**：API Key、Webhook URL、`config/runtime_profile.json`、`config/reminders.json`、`config/wake_words.json` 均已在 `.gitignore` 忽略。
- **状态优先级铁律**：`OBSTACLE` 路障/声振警报处于最高优先级，低优先级 `touch` / `proximity` / `knock_clap` 不得覆盖活跃警报。

---

## 5. 当前最优先的下一步任务（交给 Codex 直接推进）
1. **P0-1 · 远距路障微调训练（GX10 联调）**：按 [`ai_interaction_system/training/GX10_HAZARD_FINETUNE_GUIDE.md`](./ai_interaction_system/training/GX10_HAZARD_FINETUNE_GUIDE.md) 收集并标注滑坡/倒树/落石/深积水图片，连接华硕 GX10 到 Mac，用 `prepare_hazard_dataset.py` 预处理并微调 `MiniCPM-V` LoRA（及可选 AX630C 本地 `YOLO11n` 快筛 `.axmodel`）。
2. **P0-2 · 打通后置镜头真实远距路障巡检触发**：在待机（KWS 不占摄像头）时支持语音/按键/低频定时抓拍前路 → 调用微调后的 VLM 或 MAP `MiniCPM-V-4.7-35B-A3B` → 真图触发红黄爆闪预警。
3. **P0-3 · 打通真高德导航 Key 与真手机 Muse 推送**：在 `/debug` 填入免费高德 Web Key 与 Bark/飞书/MacroDroid Webhook 并实测闭环。
4. **P0-4 · 注册松果开机桌面图标**：在 `/maixapp/apps/starcone_copilot/` 建桌面应用并运行 `gen_app_info.py`，实现开机免 SSH 一键启动。
5. **P1 · 明天 ESP32-S3 到货串口联调**：烧录 `esp32s3_protocol_demo.ino`，启用 `ENABLE_MPU_IMU`（兼容 MPU6050/MPU6500）与 `ENABLE_VL53L0X`，将 `run_tuanzi_on_board.sh` 中 `--esp32 simulator` 改为 `--esp32 serial --serial-port /dev/ttyUSB0`。
