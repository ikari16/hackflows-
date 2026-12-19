# StarCone 星果 · 经典燃油车 AI 行动副驾

> **「给没有智能驾驶的传统燃油车，装上一位“看得清前路、叫得应、替你办杂事、熄火盯你带东西”的副驾搭档。」**

本项目基于 **松果 CAM（MaixCAM2 / AX630C，正面 2.4 寸触摸屏+麦+扬声器 / 背面固定后置前视摄像头）+ ESP32-S3（行车感知与车内氛围警示灯）+ 华硕 Ascent GX10 超算（可选家庭私有云与长尾路障微调工作站，不放车上）** 打造。**已彻底取消易抖动掉电的双轴舵机云台**，做到低成本、零改装、不挑车型的燃油车 AI 进化外挂。

---

## 一、 当前项目真实落地状态总览（诚实进度表）

| 核心模块 | 当前状态 | 真实落地详情 | 剩余收口项 |
| :--- | :---: | :--- | :--- |
| **松果 2.4 寸物理屏 UI** | ✅ 已真机跑通 | `640×480` 思源黑体中文极简主屏（纯黑背景 + 中央大表情 + 底部两行数据 + 右上单一 `控制` 入口）+ 二级哑光控制台 | 现场按实测微调字号与交互细节 |
| **板端 NPU 离线语音唤醒词** | ✅ 已真机跑通 | 基于 `am_3332_192_int8.mud`（7.2MB）+ 20,888 汉字拼音库；**默认唤醒词「团子」**，支持任意中文词 0.5 秒热重载，旁人闲聊 0 误触发 | 现场人声实测微调阈值（`0.20~0.45`） |
| **O5 Harness 语音对话 + 8 工具** | ✅ 已真机跑通 | 松果 1.1.12 官方 `o5-harness-rs`（MiniCPM-o 5）与 StarCone 8 个自定义 HTTP 工具打通，换肤/木鱼/控灯/记物品闭环已验证 | 优化连续多轮口语工具命中率 |
| **四皮肤表情与动作联动（济宁下小雨 & 晴天）** | ✅ 已真机跑通 | 团子 / 紫金灭霸 / 抽象奶蛙 / 永雏塔菲（46 张 PNG + `/tuanzi` 动态网页 + 2.4 寸屏实时同步），`OBSTACLE` 最高优先级锁定 + 持久木鱼态 | 与济宁下小雨、晴天联调最终展示节奏 |
| **松果原生硬件传感器（零 ESP32）** | ✅ 已真机跑通 | 已弃用外接 ESP32 + 杜邦线，直接驱动松果内置 **ST LSM6DSOW 六轴 IMU**（重力眼神/负荷门控/急刹锁录像/熄火微振检测）+ **cw2015 电池计**（`4.17V` 实时监控+拔电提醒）+ **板载警示灯** | — |
| **端侧离线远距路障识别（MobileNetV2）** | ✅ 已真机跑通 | GX10 1,230 张 7 类数据集训练的 **`MobileNetV2 (256×256 · 8.49MB)`** 已刷入松果本机；纯推理 **`~302ms`**、7 类 **`88.6%`**（同基准 `90.1%`）、危险召回 **`93.0%`**、误报仅 **`4.8%`**，彻底脱超算/断网独立预警 | 现场手机实拍多类路障复测演示 |
| **15.6fps 实时流 & 循环行车记录仪** | ✅ 已真机跑通 | Wi-Fi & USB `10.33.59.1` 双通道 **15.6fps MJPEG 实时流**（15 帧 AE 预热曝光清晰）+ **12fps 循环录影行车记录仪**（急刹/碰撞/路障自动锁存 + 在线回放 + MP4 下载） | — |
| **云端 MCP + 高德真实导航** | ✅ 已真机跑通 | **高德官方 MCP**（15 个真实工具在线，实测天气/加油站 <1s）+ **`amap_live` 真实路线/ETA/沿途加油站** + LLM 智能选工具与结果口语摘要 | — |
| **飞书官方企业机器人** | ✅ 已真机跑通 | **`feishu_app`**（`StarCone` → `星果副驾测试群`，自动换取 `tenant_access_token` 永不过期），已从松果硬件直发消息送达 | — |
| **免 Key 实时天气 & 后台定时提醒** | ✅ 已真机跑通 | Open-Meteo 实时天气与恶劣气象驾驶建议 + 后台到点倒计时提醒器（播报 + 推飞书） | — |
| **手机/电脑集成控制台 `/debug`、`/app`、`/settings`** | ✅ 已真机跑通 | 均已同步更新：**端侧 `MobileNetV2` 引擎切换**、**原生 `LSM6DSOW` 姿态与电量遥测**、15fps 双视窗、行车记录仪、云端 MCP 与 10 平台机器人账号管理 | — |
| **松果原厂桌面一键启动图标** | ✅ 已真机跑通 | `/maixapp/apps/starcone_copilot/`（「星果副驾」图标已注册进桌面，脱离电脑 SSH 一键点开，支持 `--autostart`） | — |
| **真实环境语音唤醒与回声联调** | 🟡 实机阈值已调优 | 板端 NPU「团子」唤醒词已实测得分 `0.16~0.19` 并调至 `gate=0.15`，待现场多轮嘈杂环境与 5 条核心指令回归 | 赛前 10 分钟真声彩排 |

> 完整模块清单、差距分析与按小时拆分的下一步行动计划请看：**[项目现状审计与下一步落地路线图](./docs/PROJECT_STATUS_AND_ROADMAP.md)**。

---

## 二、 规范化仓库目录结构

```text
hackflows-/
├── README.md                                  # 项目总览、真实进度表与快速启动（本文件）
├── docs/                                      # 【统一核心技术与交接文档库】
│   ├── PROJECT_STATUS_AND_ROADMAP.md          # 现状全盘梳理、ik76 交付清单、未落地痛点与下一步行动计划
│   ├── ARCHITECTURE_AND_PROTOCOL.md           # V2.1 系统整体架构、外设独占规范与 ESP32 JSON Lines V2 协议
│   ├── API_AND_INTERFACE_SPEC.md              # 全量 HTTP REST API、8 个 O5 工具、唤醒词/音量/导航/手机联动接口文档
│   ├── TEAM_WORKFLOW_AND_HANDOFF.md           # 五人分工与 1 对 1 交接包（含各自验收命令与路演剧本）
│   └── PRODUCT_STRATEGY_AND_PATENTS.md        # 【成员4 ik76】产品差异化构想、¥399 BOM 成本账本与 3+1 专利护城河方案
├── ai_interaction_system/                     # 【成员4 ik76】车端 AI 交互核心代码、板端脚本与测试
│   ├── README.md                              # AI 子系统开发与板端运维手册
│   ├── config/config.json                     # 多模型商预设（松果 MAP 优先）、传感器阈值与系统参数
│   ├── assets/                                # 济宁下小雨 & 晴天 四皮肤表情动作资产（46 张 240x320 PNG + 实时同步版 tuanzi_face.html）
│   ├── robot_ai/
│   │   ├── brain/                             # fsm / server / llm_providers / hazard_detector / muse_agent / navigation / reminders / journal
│   │   ├── pinecone/                          # wake_words(20888字转拼音) / harness_bridge(8工具) / debug_hub_html / ui_server / camera / board_env
│   │   ├── hardware/                          # transport (Serial/TCP/Simulator) / esp32_simulator
│   │   └── protocol/                          # schemas (V2 无云台协议 + 17态/7态表情映射)
│   ├── scripts/
│   │   ├── run_tuanzi_on_board.sh             # 【板端一键启动】2.4寸极简屏 + NPU「团子」唤醒 + StarCone 伴侣
│   │   ├── restore_launcher.sh                # 【板端一键退出】恢复松果 CAM 原厂桌面
│   │   ├── deploy_to_pineacam.sh              # Mac 一键打包上传代码到松果 CAM
│   │   ├── pineacam_face_display.py           # 松果 2.4寸 640x480 原生中文主屏 + 二级控制台
│   │   ├── starcone_voice_manager.py          # 唤醒词 <-> O5 实时语音单进程独占调度器
│   │   ├── starcone_kws_worker.py             # AX630C NPU 离线中文拼音唤醒词子进程
│   │   ├── setup_pineacam_o5.py               # 生成 /root/o5_config.json（8工具 + 防回声参数）
│   │   ├── start_car_node.py                  # 车端服务主入口（--harness-companion / --esp32 serial|simulator）
│   │   └── start_all_local.py                 # 电脑本地零硬件仿真联调入口
│   ├── firmware_reference/esp32s3_protocol_demo.ino  # 给成员3的 ESP32-S3 V2 无云台可直接烧录参考固件
│   ├── training/                              # 华硕 GX10 远距路障 MiniCPM-V LoRA 微调数据脚本与样例
│   └── tests/test_end_to_end.py               # 10 项全链路单元与端到端自动化测试
├── hardware/README.md                         # 【成员2 晴天】无云台车载外壳、供电规范 & 表情动作联合制作
├── firmware/README.md                         # 【成员3 北辰浅港】ESP32-S3 传感与灯环交接验收清单
└── ui_and_pitch/                              # 【济宁下小雨 & 晴天】团子四皮肤表情动作交付包、路演剧本与 PPT 视觉素材指引
```

---

## 三、 30 秒快速启动指南

### 1. 电脑本地仿真与自动化测试（无需松果 / ESP32 硬件）
```bash
cd ai_interaction_system

# 运行 10 项全链路单元与端到端测试（约 2 秒完成）
python3 tests/test_end_to_end.py

# 启动本地一体化仿真服务（端口 8080 网关 + 8090 网页 UI）
python3 scripts/start_all_local.py
```

### 2. 松果 CAM 真机一键部署与启动（当前已验证环境：MaixCAM2 + O5 Harness 1.1.12）
```bash
# 1. 在 Mac 上同步代码到松果（USB 10.33.59.1 或 Wi-Fi 192.168.43.23）
cd ai_interaction_system
bash scripts/deploy_to_pineacam.sh 10.33.59.1

# 2. 启动单机一体原生模式（默认 --esp32 native，零外接 ESP32！）
ssh root@10.33.59.1 "bash /root/starcone/scripts/run_tuanzi_on_board.sh"

# 3. 刷入端侧离线 MobileNetV2 路障识别模型（8.49MB）
bash scripts/install_edge_hazard_to_pineacam.sh 10.33.59.1
```

### 3. 手机 / 电脑浏览器访问入口（同源反代 `/api/*`，局域网零跨域）
- **车主极简手机伴侣页（日常与演示首选）**：`http://<松果IP>:8090/app`
- **专业一体化调试台（手机/电脑自适应）**：`http://<松果IP>:8090/debug`（别名 `/console`）
- **四皮肤动态大屏（济宁下小雨 & 晴天表情动作包实时同步）**：`http://<松果IP>:8090/tuanzi`
- **完整配置与唤醒词/下车清单管理**：`http://<松果IP>:8090/settings`
- **纯享副驾大眼睛屏**：`http://<松果IP>:8090/face`
- **导演遥控台**：`http://<松果IP>:8090/director`
- **今日出行与路障旅拍手账**：`http://<松果IP>:8090/journal`

---

## 四、 核心文档导航（给队友与开发者）

| 文档 | 面向读者 | 核心内容 |
| :--- | :--- | :--- |
| **[项目现状审计与下一步落地路线图](./docs/PROJECT_STATUS_AND_ROADMAP.md)** | `ik76` / `stefan` | 已完成工作全清单、未落地差距分析、P0→P2 清晰推进顺序 |
| **[GX10 远距路障微调训练全流程](./ai_interaction_system/training/GX10_HAZARD_FINETUNE_GUIDE.md)** | `ik76` / 训练开发 | GX10 连 Mac、6 类路障采集标注、LoRA 微调、部署回 `hazard_detector.py` |
| **[开发速查与硬件防踩坑铁律 (AGENTS.md)](./AGENTS.md)** | 全体开发者 | 硬件独占铁律、真机环境与回归测试基线 |
| **[全量 API、工具与外部联动接口规范](./docs/API_AND_INTERFACE_SPEC.md)** | 全体研发 / 手机联调 | 24 个 HTTP 接口、8 个 O5 工具、唤醒词/音量/导航/Muse 手机桥接入规范 |
| **[系统架构与 ESP32 V2 通信协议](./docs/ARCHITECTURE_AND_PROTOCOL.md)** | `stefan` / `北辰浅港` / `晴天` | 端云手机拓扑、松果外设独占约束、ESP32 JSON Lines V2 完整帧定义 |
| **[五人团队分工与 1 对 1 交接手册](./docs/TEAM_WORKFLOW_AND_HANDOFF.md)** | 全体 5 名成员 | 给每位队友的明确输入/输出交接清单、联调验收命令与路演 4 幕剧本 |
| **[产品差异化、BOM 与 3+1 专利白皮书](./docs/PRODUCT_STRATEGY_AND_PATENTS.md)** | 主笔：`ik76`（供全员及 PPT 视觉排版参考） | 竞品对比、产品差异化构想、低成本 BOM 账本、3 项发明 + 1 项实用新型专利布局 |
| **[AI 交互子系统开发与运维手册](./ai_interaction_system/README.md)** | `ik76` / 后续接手开发者 | 本地测试、板端排查命令、常见问题与恢复方案 |
