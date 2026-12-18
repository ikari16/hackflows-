# StarCone 星果 · 经典燃油车 AI 行动副驾

> **「给没有智能驾驶的传统燃油车，装上一位“看得清前路、替你办杂事、熄火盯你带东西”的副驾搭档。」**

本项目面向黑客松与真实存量燃油车后装市场打造，基于 **松果 CAM（正面触摸屏+麦+扬声器 / 背面固定后置前视摄像头） + ESP32-S3（行车感知与车内氛围警示灯） + 华硕 Ascent GX10 超算（不在车上！作为家庭私有云大脑与长尾路障 LoRA 微调训练工作站）** 协同设计，**取消易抖动掉电的双轴舵机云台**，实现低成本、零改装、不挑车型的车载 AI 进化外挂。

---

## 核心差异化能力（4 大闭环）

1. **远距离非标突发路障低延迟预警**：利用背面固定前视摄像头 + 远景道路视界 ROI 裁剪 + GX10 LoRA 微调轻量视觉大模型（`MiniCPM-V` 专精版），低延迟侦测**未被导航系统收录的山体滑坡、横倒路面树木、塌方落石、深积水**，即刻触发 ESP32 红黄爆闪、蜂鸣与极速短语音强预警。
2. **类 Muse 个人助理 + 驾驶认知负荷门控 + 挥手盲操确认**：在途一句语音委托代发消息（支持飞书/企微/钉钉/Bark Webhook 实推到手机）、联动导航 ETA 订餐厅、预约外卖；结合 `MPU6050` 实时评估驾驶负荷，**急弯/急刹/路障高负荷期自动暂缓打扰**，恢复平稳后语音摘要并支持对着 `VL53L0X` **非接触挥手 / 轻拍机身免视物理授权执行**。
3. **无总线接入的燃油车熄火防遗忘 & 待办系统**：支持在 `/settings` 自由编辑默认下车常带清单，同时支持**对话自动隐式抽词**（如随口说“把合同放后备箱了”即加入本次下车清单）；熄火停稳自动连同订餐/外卖取餐码一并语音播报。
4. **以松果内置模型优先 + 可选模型商热切换 + 联网导航协作**：车上不放超算，松果 CAM 单机即可独立运行；默认最高优先级调用松果内置 OpenBMB `MiniCPM` 模型，车主可在 `/settings` 一键热切换 **华硕 GX10 私有超算大脑、通义千问、DeepSeek、豆包、智谱 GLM 或自定义 API**，并接入高德地图 Web API 查实时 ETA 与沿途加油站/服务区。

---

## 规范化工作区导航（五人团队协同）

```text
hackflows-/
├── README.md                          # 项目总览与快速启动（本文件）
├── docs/                              # 【统一核心文档库】
│   ├── ARCHITECTURE_AND_PROTOCOL.md   # V2 系统架构、ESP32 JSON Lines V2 协议与全量 HTTP API
│   ├── PRODUCT_STRATEGY_AND_PATENTS.md # 竞品对标、产品重塑、低成本 BOM 与 3+1 专利护城河方案
│   └── TEAM_WORKFLOW_AND_HANDOFF.md   # 五人最新分工重排（去云台止损）与分阶段联调验收清单
├── ai_interaction_system/             # 【成员4 ik76】AI 交互核心代码、四页同源 UI、后置视觉与测试
│   ├── config/config.json             # 多模型商预设、传感器阈值与系统参数
│   ├── robot_ai/                      # brain / pinecone / hardware / protocol 模块
│   ├── scripts/                       # start_car_node.py（真车载单机）/ start_all_local.py / start_gx10_server.py
│   ├── firmware_reference/            # ESP32-S3 无云台 V2 参考固件
│   ├── training/                      # 华硕 GX10 远距路障 MiniCPM-V LoRA 微调数据规范与预处理脚本
│   └── tests/test_end_to_end.py       # 9 项全链路单元与端到端自动化测试
├── hardware/                          # 【成员2 晴天】无云台车载外壳、后置镜头开孔与供电稳压规范
├── firmware/                          # 【成员3 北辰浅港】ESP32-S3 传感与灯环开发工作区
└── ui_and_pitch/                      # 【成员5 济宁下小雨】屏幕表情视觉、路演剧本与 PPT 素材工作区
```

---

## 30 秒本地启动与全链路验证（macOS / Windows / Linux 通用）

```bash
cd ai_interaction_system

# 1. 运行 9 项全链路单元与端到端集成测试（零外部依赖，约 1 秒完成）
python3 tests/test_end_to_end.py

# 2. 启动一体化仿真与四页联调控制台
python3 scripts/start_all_local.py
```

启动后在浏览器中打开以下 **4 个同源页面**（支持局域网手机扫码直接访问，零跨域问题）：
* **纯享副驾萌脸屏**：`http://127.0.0.1:8090/face`
* **车主设置（可选模型商 / 下车遗忘清单 / Webhook / 高德 Key）**：`http://127.0.0.1:8090/settings`
* **台下导演无线遥控 & 路障/Muse/传感模拟台**：`http://127.0.0.1:8090/director`
* **今日出行情绪、路障留影与旅拍手账（GX10 复盘）**：`http://127.0.0.1:8090/journal`

### 松果 CAM 真车载独立部署（车上无需超算）
```bash
cd ai_interaction_system
pip install -r requirements-pinecone.txt
python3 scripts/start_car_node.py --esp32 serial --serial-port /dev/ttyUSB0
```

---

## 文档索引

* [系统架构、ESP32 V2 通信协议与 REST API 契约](./docs/ARCHITECTURE_AND_PROTOCOL.md)
* [市场竞品对标、产品定位与 3+1 专利护城河白皮书](./docs/PRODUCT_STRATEGY_AND_PATENTS.md)
* [五人团队分工重排与分阶段联调手册](./docs/TEAM_WORKFLOW_AND_HANDOFF.md)
* [华硕 GX10 远距路障 MiniCPM-V LoRA 微调工程模板](./ai_interaction_system/training/README.md)
