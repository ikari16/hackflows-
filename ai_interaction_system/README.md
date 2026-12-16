# 星果 (StarCone) 具身桌面机器人 AI 交互系统

面向 **松果 CAM（前端语音唤醒与屏幕交互） + 华硕 GX10 超算（AI 大脑决策网关） + ESP32-S3（双轴 MG90S 云台、WS2812 灯光与传感器执行器）** 的模块化可部署 AI 交互系统工程。

---

## 一、 核心功能清单（成员4 完整交付物）

1. **离线语音唤醒与 VAD 录音识别**：支持 `sherpa-onnx` 本地中文离线唤醒（默认唤醒词：`你好小果` / `小果小果`）+ 屏幕点击/摸头物理唤醒双保险 + 能量自适应 VAD 自动断句。
2. **混合双擎大模型自然语言对话**：支持 **云端 OpenAI 兼容 API（OpenBMB / DeepSeek / 通义千问 / OpenAI）** 与 **华硕 GX10 本地超算（Ollama / vLLM）** 双活自动故障切换，外加内置离线人格兜底引擎，断网亦不宕机。
3. **语音合成与播报（TTS）**：支持 `Edge-TTS` 高自然度中文女声、云端 TTS API 及离线精灵和弦音兜底。
4. **“星果”机器人性格与具身交互状态机**：包含 8 种交互状态、9 种屏幕动态表情、6 秒多轮免唤醒连续追问窗口，以及消费 **ESP32 触摸（摸头害羞）、VL53L0X（靠近主动打招呼）、MPU6050（摇晃头晕归中保护）** 的具身本能反射。
5. **AI 指令转标准硬件动作编译器**：内置 12 组肢体语义动作宏（点头、摇头、左看、右看、抬头、低头、好奇探头、开心舞蹈、撒娇蹭头、环视巡检等），具备 **MG90S 舵机角度软限位（Yaw `20°~160°`, Pitch `50°~130°`）** 防堵转烧舵机与防电源跌落保护。
6. **L0 毫秒级快反控灯与控云台**：纯控制口令（如“把灯调成薄荷绿并向左看”、“云台向右转30度”）不经大模型等待，`<5ms` 直接编译下发 ESP32。
7. **屏幕动态表情 UI 与比赛现场备用演示台**：内置可直接全屏运行于松果 CAM 触摸屏的动态表情 Web 界面与评委演示一键触发面板。

---

## 二、 快速运行与全链路测试（开发机零依赖即开即用）

### 1. 运行自动化全链路测试套件
```powershell
python tests/test_end_to_end.py
```

### 2. 一键启动三端一体化联调台（GX10 网关 + 虚拟 ESP32 + 松果屏幕表情 UI + 终端交互）
```powershell
python scripts/start_all_local.py
```
启动后：
* 在浏览器打开 **`http://127.0.0.1:8090`** 即可看到“星果”动态表情屏幕、实时字幕、云台角度/灯光遥测及比赛备用演示按钮；
* 在终端可直接输入中文指令，或输入 `/touch`（摸头）、`/near`（靠近）、`/shake`（摇晃）、`/demo intro` 查看生成的标准 ESP32 JSON 指令帧。

---

## 三、 真实硬件三端分步部署指南

### 1. 华硕 GX10 超算端（AI 大脑）
1. 安装增强依赖：`pip install -r requirements-gx10.txt`
2. 配置模型后端（二选一或同时开启互备）：
   * **使用 GX10 本地 Ollama**：先执行 `ollama run qwen2.5:14b`，`config/config.json` 默认已指向 `http://127.0.0.1:11434/v1`。
   * **使用云端大模型 API**：设置环境变量 `ROBOT_CLOUD_API_KEY="你的API_KEY"` 及 `ROBOT_CLOUD_BASE_URL`（如 DeepSeek/Qwen/OpenBMB 地址）。
3. 启动大脑网关：
   * 若 ESP32-S3 通过 USB 串口插在 GX10 上：
     ```bash
     python scripts/start_gx10_server.py --esp32 serial
     ```
   * 若 ESP32-S3 通过局域网 Wi-Fi TCP 连接：
     ```bash
     python scripts/start_gx10_server.py --esp32 tcp
     ```
   * 若 ESP32-S3 接在机身内松果 CAM 串口上：
     ```bash
     python scripts/start_gx10_server.py --esp32 none
     ```

### 2. 松果 CAM 端（语音唤醒 + 触摸屏 UI）
1. 安装音频与离线唤醒依赖：`pip install -r requirements-pinecone.txt`
2. 将 `sherpa-onnx` 中文唤醒模型放入 `models/sherpa-onnx-kws-zipformer-wenetspeech/`，并在 `keywords.txt` 写入唤醒词拼音（如 `n ǐ h ǎo x iǎo g uǒ @你好小果`）。
3. 启动松果节点（假设华硕 GX10 局域网 IP 为 `192.168.1.10`）：
   ```bash
   # 若松果 CAM 同时通过板载串口(/dev/ttyS1 或 /dev/ttyUSB0)直连转发给 ESP32-S3，加上 --forward-serial
   python scripts/start_pinecone_node.py --gx10-url http://192.168.1.10:8080 --forward-serial
   ```
4. 松果 CAM 触摸屏浏览器全屏打开 `http://127.0.0.1:8090`（`chromium --kiosk http://127.0.0.1:8090`）。

### 3. ESP32-S3 端（对接 成员3：北辰浅港）
* 将 `firmware_reference/esp32s3_protocol_demo.ino` 发给成员3，按成员2（晴天）实际接线的舵机引脚（`PIN_SERVO_YAW`, `PIN_SERVO_PITCH`）与 `WS2812` 引脚修改宏定义并合并传感器读取代码即可完成联调。
