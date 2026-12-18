# 星果 (StarCone) · 经典燃油车 AI 副驾交互系统 (无云台 V2)

面向 **没有智能驾驶的传统燃油车** 的独立中控台 AI 副驾：基于 **松果 CAM（正面触摸屏+麦+扬声器 / 背面固定前视摄像头） + ESP32-S3（WS2812 氛围警示灯 + MPU6050 驾驶 G 值感知 + VL53L0X 上车迎宾与挥手盲操 + 触摸解压） + 可选大模型（松果内置 MiniCPM 优先 / 云端多模型商 API / 远端华硕 GX10 私有超算大脑）** 打造。

---

## 一、 核心亮点（已升级为真车载落地形态）

1. **车上不放超算，独立插电即用**：松果 CAM 单机即可运行完整车端大脑（`scripts/start_car_node.py`），直连车身内 ESP32-S3 串口，通过手机/车载热点调用大模型，油车/老车零改装贴中控台就能用。
2. **以松果内置模型优先 + 可选模型商热切换（`/settings`）**：默认最高优先级调用 **松果内置 OpenBMB MiniCPM（`minicpm-o / minicpm-v`）**，车主也可在手机页登录账号，一键无缝切换 **华硕 GX10 私有超算大脑、通义千问、DeepSeek、豆包、智谱 GLM、自定义 OpenAI 兼容 API** 或 **隧道纯离线兜底模式**，无需重启即时生效。
3. **无云台“重力感应大眼睛”替代物理转头**：放弃易抖动掉电的 MG90S 舵机，通过 **屏幕瞳孔视线动画 + Q 弹表情动效 + `MPU6050` 实时加速度/过弯倾斜驱动眼球惯性甩动**，配合 `WS2812` 氛围与急刹红闪灯，生命感丝滑稳定。
4. **固定后置摄像头“看前路”弥补无智驾痛点**：松果 CAM 正面朝车内交互、背面固定后置镜头天然朝向前挡风玻璃外——语音说*“看看前面是什么 / 红绿灯 / 拍张晚霞”*或对着 `VL53L0X` **挥手盲操**，即可抓拍前方画面交由多模态 VLM 解说并存入行程手账。
5. **华硕 GX10 私有大脑与《今日出行手账》（`/journal`）**：GX10 不放车上，作为家庭/展台私有云推理节点（车内私密对话与行车抓拍零外泄），并汇总本次急刹次数、驾驶平稳度评分与沿途旅拍照片生成图文行程复盘。
6. **四页同源代理 Web UI（手机热点扫码零跨域）**：
   * `/face`：松果触摸屏纯净全屏大眼睛（零调试按钮）
   * `/settings`：车主账号登录与可选模型商 API 热切换中心
   * `/director`：成员5 台下手机无线导演遥控台 & 传感器模拟台
   * `/journal`：今日出行情绪与沿途旅拍手账页

---

## 二、 快速运行与测试（开发机零依赖即开即用）

```bash
cd ai_interaction_system

# 1. 运行全链路自动化测试（9 项单元 + 端到端集成测试）
python3 tests/test_end_to_end.py

# 2. 启动单机全链路仿真联调台
python3 scripts/start_all_local.py
# 打开浏览器访问:
#   纯净副驾屏: http://127.0.0.1:8090/face
#   账号与模型: http://127.0.0.1:8090/settings
#   导演遥控台: http://127.0.0.1:8090/director
#   出行手账页: http://127.0.0.1:8090/journal
```

---

## 三、 真机部署指南

### 模式 A（推荐 · 真车载独立模式）：仅松果 CAM + ESP32-S3 上车
```bash
# 在松果 CAM 上运行（机身内部 UART 串口直连 ESP32-S3，优先调用松果内置模型或云端 API）
python3 scripts/start_car_node.py --esp32 serial --serial-port /dev/ttyUSB0
# 松果 CAM 触摸屏浏览器全屏打开:
chromium --kiosk http://127.0.0.1:8090/face
```
在手机打开 `http://<松果IP>:8090/settings`，可随时切换 **松果内置模型 / 云端模型商 API / 远端华硕 GX10 私有大脑**。

### 模式 B（展台/家庭私有云模式）：松果 CAM 远程接入华硕 GX10 私有超算
1. **在华硕 GX10 超算上**启动 Ollama（`ollama run qwen2.5:14b`、`ollama pull minicpm-v`）及私有大脑网关：
   ```bash
   python3 scripts/start_gx10_server.py --esp32 none
   ```
2. **在松果 CAM 上**有两种接法：
   * 直接运行 `start_car_node.py`，在 `/settings` 中将 `gx10_private` 的 Base URL 填为 `http://<GX10局域网IP>:11434/v1` 并设为优先大脑；
   * 或使用轻客户端模式 `python3 scripts/start_pinecone_node.py --gx10-url http://<GX10局域网IP>:8080 --forward-serial`。

### ESP32-S3 端（对接成员3：北辰浅港）
将 [esp32s3_protocol_demo.ino](./firmware_reference/esp32s3_protocol_demo.ino) 烧录到 ESP32-S3，按实际接线修改 `PIN_WS2812`、`PIN_TOUCH`、`PIN_I2C_SDA/SCL`，并按进度取消 `#define ENABLE_MPU6050` / `#define ENABLE_VL53L0X` 注释即可即插即用。
