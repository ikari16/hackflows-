# 具身桌面机器人 AI 交互系统架构与协议设计方案

> 本方案专为 **成员4（ik76，AI 交互系统负责人）** 定制，基于 **松果 CAM（感知与屏显声学前端） + 华硕 GX10 超算（AI 决策中枢） + ESP32-S3（底层机电与传感执行器）** 三端协同硬件拓扑设计，明确定义了与五人团队其余成员的软硬件耦合边界与标准协议。

---

## 1. 团队协同与职责接口矩阵

| 对接成员 | 核心交付物 | AI 交互系统（成员4）提供的对接契约 |
| :--- | :--- | :--- |
| **成员1（总架构/集成）** | 架构统一、联调与整机验收 | 提供统一的 `config/config.json`、心跳健康检查接口（`/health`）、串口/局域网双模解耦传输层与离线降级容灾开关 |
| **成员2（晴天 - 机械与供电）** | 双轴 MG90S 云台、电池升压供电、麦/扬声器/屏幕安装 | 在动作编译器中内置 **MG90S 角度软限位** 与 **平滑角速度限制**，防止舵机堵转过流拉低升压模块电压引发掉电重启 |
| **成员3（北辰浅港 - ESP32-S3）** | 双轴舵机校准、MPU6050、VL53L0X、WS2812、触摸通信 | 制定基于 **JSON Lines（串口 115200 / 局域网 TCP 双模同构）** 的标准双向协议：下行标准舵机/灯光原子指令，上行传感器事件帧 |
| **成员5（济宁下小雨 - UI 与演示）** | 屏幕表情系统、人格反馈、开机/待机动画、比赛备用演示 | 在松果 CAM 端提供 **屏幕表情状态接口**（推送 8 种状态、9 种表情枚举、实时字幕）及 **现场备用演示一键触发控制台（Demo Deck）** |

---

## 2. 三端分布式硬件与软件架构

```mermaid
flowchart LR
    subgraph PineCone["松果 CAM (前端感知与交互端)"]
        MIC["板载麦克风"] --> KWS["离线语音唤醒 & VAD"]
        TOUCH_UI["触摸屏 UI / 表情引擎 (成员5)"] <--> EDGE_CLIENT["松果语音交互客户端"]
        SPK["板载扬声器"] <-- PLAYER["流式音频播放器"]
        KWS --> EDGE_CLIENT
        EDGE_CLIENT --> PLAYER
    end

    subgraph GX10["华硕 GX10 超算 (AI 决策大脑)"]
        GATEWAY["AI 交互主控网关 (HTTP :8080)"]
        FAST_RULE["L0 极速本地规则引擎 (<50ms)"]
        ASR_SVC["ASR 语音识别适配层 (云端 API / 本地 Whisper)"]
        LLM_SVC["LLM 人格对话与意图引擎 (云端 API / GX10 本地 Ollama/vLLM)"]
        TTS_SVC["TTS 语音合成适配层 (Edge-TTS / 云端 / 离线音效)"]
        COMPILER["动作指令编译器 & MG90S 安全限幅器"]
        FSM["具身交互状态机 & 多轮记忆"]

        GATEWAY --> ASR_SVC --> FAST_RULE
        FAST_RULE -- "复杂对话" --> LLM_SVC
        FAST_RULE -- "高频控灯/云台直通" --> COMPILER
        LLM_SVC --> COMPILER
        LLM_SVC --> TTS_SVC
        FSM <--> LLM_SVC
    end

    subgraph ESP32["ESP32-S3 (底层执行与传感端 - 成员3)"]
        PROTO["JSON Lines 指令解析器 (UART / Wi-Fi)"]
        SERVO["双轴 MG90S 云台驱动 (Yaw / Pitch)"]
        LED["WS2812 灯光状态机"]
        SENSORS["VL53L0X 测距 / MPU6050 姿态 / 触摸模块"]
        PROTO --> SERVO
        PROTO --> LED
        SENSORS --> PROTO
    end

    EDGE_CLIENT <== "Wi-Fi 局域网 (HTTP JSON)" ==> GATEWAY
    COMPILER == "USB串口 115200 或 局域网 TCP" ==> PROTO
    PROTO -. "传感器事件上报 (靠近/摸头/摇晃)" .-> FSM
```

---

## 3. 混合语音全链路与三级响应机制

### 3.1 语音唤醒（KWS）与抗噪双保险
1. **本地离线语音唤醒**：在松果 CAM 本地运行 `sherpa-onnx` 中文关键词识别（默认唤醒词：`你好小果` / `小果小果`）。
2. **触摸/屏幕点击物理唤醒（保底通道）**：ESP32 `touch` 摸头事件或点击松果屏幕头像，直接强制切入 `WAKE -> LISTENING`，确保嘈杂赛场 100% 可唤醒。
3. **动态 VAD 断句**：16kHz 16-bit 单声道 PCM，句尾静音 `700ms` 自动截断送检，支持 6 秒免唤醒连续追问窗口。

### 3.2 三级推理路由（L0 + L1 + L2）
| 级别 | 触发条件 | 处理引擎 | 端到端延迟 | 典型示例 |
| :--- | :--- | :--- | :--- | :--- |
| **L0 快反直通** | 匹配高频确定性控制词典 | 本地 `FastRuleMatcher` | **< 50 ms** | “开灯”、“关灯”、“换成蓝色呼吸灯”、“向左看”、“抬头”、“云台向右转30度” |
| **L1 超算本地** | 常规自然语言对话 & 复合任务 | 华硕 GX10 本地 `Ollama / vLLM` | **250 ~ 600 ms** | “我今天有点累，给我调个温暖的灯光并点点头安慰我一下” |
| **L2 云端混合** | 云端主用或超算未启动时热切换 | 云端 OpenAI 兼容 API + `Edge-TTS` | **400 ~ 900 ms** | 开放百科问答、多轮情感闲聊（与 GX10 本地互为主备自动降级） |

---

## 4. 机器人性格（星果 StarCone）与具身交互状态机

```mermaid
stateDiagram-v2
    [*] --> BOOTING: 上电初始化 / 自检归中
    BOOTING --> IDLE: 云台归中 + 蓝青色呼吸灯 + 待机眨眼动画
    IDLE --> WAKE: 语音唤醒词 / 摸头触发 / 屏幕点击
    IDLE --> PROACTIVE: VL53L0X检测到人靠近 / MPU6050检测摇晃
    PROACTIVE --> SPEAKING: 触发具身本能反应
    WAKE --> LISTENING: 播放提示音("我在!") + 抬头注视 + 青灯常亮
    LISTENING --> THINKING: VAD检测说话结束 -> 上传音频识别
    LISTENING --> IDLE: 静音超时
    THINKING --> SPEAKING: L0快反命中 或 LLM返回结构化回复与动作
    SPEAKING --> LISTENING: 多轮连续对话窗口(6秒内免唤醒追问)
    SPEAKING --> IDLE: 对话结束 / 用户说"退下/休息吧"
    IDLE --> SLEEP: 长时间无交互(5分钟) -> 低头熄灯休眠
    SLEEP --> WAKE: 语音唤醒 / 摸头唤醒
```

### 传感器具身本能反馈（联动成员3）
* **摸头（`touch`，CD `3s`）**：`shy` 害羞表情 + 暖粉呼吸灯 `#FF66B2` + `affection_rub` 蹭头 + “嘿嘿，摸得我好舒服呀！”
* **靠近（`VL53L0X < 350mm`，CD `25s`）**：仅待机触发，`curious` 好奇表情 + 天蓝呼吸灯 `#00D4FF` + `curious_tilt` 探头 + 主动问候。
* **摇晃/倾斜（`MPU6050 > 38°` 或摇晃，CD `5s`）**：最高优先级抢占，`dizzy` 晕眩表情 + 橙红闪烁 `#FF3B00` + 舵机安全归中 + 语音求饶。

---

## 5. AI 指令转标准动作编译器与 MG90S 安全限幅

### 5.1 标准语义动作宏展开表 `(yaw, pitch, speed_deg_s, hold_ms)`
| 动作宏 ID | 中文含义 | 展开关键帧序列 |
| :--- | :--- | :--- |
| `reset` | 云台归中 | `(90, 90, 95, 0)` |
| `nod` | 点头确认 | `(90, 108, 140, 170) -> (90, 74, 150, 190) -> (90, 104, 140, 150) -> (90, 92, 120, 0)` |
| `shake_head` | 摇头拒绝 | `(114, 90, 150, 170) -> (66, 90, 150, 170) -> (108, 90, 140, 150) -> (90, 90, 120, 0)` |
| `look_left` / `look_right` | 左看 / 右看 | `(135, 95, 100, 0)` / `(45, 95, 100, 0)` |
| `look_up` / `look_down` | 抬头 / 低头 | `(90, 120, 95, 0)` / `(90, 62, 85, 0)` |
| `curious_tilt` | 好奇探头 | `(106, 110, 105, 320) -> (96, 104, 85, 0)` |
| `happy_dance` | 开心律动 | `(120, 110, 155, 210) -> (60, 110, 155, 210) -> (115, 96, 145, 190) -> (65, 96, 145, 190) -> (90, 96, 120, 0)` |
| `affection_rub` | 撒娇蹭头 | `(105, 106, 95, 240) -> (75, 106, 95, 240) -> (90, 100, 85, 0)` |
| `scan_around` | 环顾四周 | `(140, 98, 90, 450) -> (40, 98, 90, 450) -> (90, 112, 95, 300) -> (90, 92, 90, 0)` |
| `sleep_bow` | 休眠低头 | `(90, 55, 55, 0)` |

### 5.2 安全保护边界
* **角度软限位**：`Yaw ∈ [20°, 160°]`，`Pitch ∈ [50°, 130°]`（均可在 `config/config.json` 微调，支持 `invert_yaw` / `invert_pitch` 方向校准）。
* **角速度限幅**：`speed ∈ [30, 180] °/s`，配合 ESP32 端 `15ms` 非阻塞插值平滑运动。
* **亮度限幅**：默认上限 `85%`，降低 WS2812 电池峰值电流。

---

## 6. 跨模块标准通信协议（JSON Lines）

### 6.1 AI -> ESP32-S3 控制帧（UART `115200 8N1` / TCP `:9000`）
```json
{"v":1,"seq":104,"type":"cmd","gimbal":{"keyframes":[{"yaw":135,"pitch":95,"speed":100,"hold_ms":0}]},"light":{"mode":"breathe","rgb":[255,136,0],"brightness":80,"period_ms":1800}}
```
急停/归中帧：
```json
{"v":1,"seq":105,"type":"stop","reset_gimbal":true}
```

### 6.2 ESP32-S3 -> AI 确认与事件帧
```json
{"v":1,"ack":104,"type":"ack","ok":true}
{"v":1,"type":"event","event":"touch","data":{"pressed":true}}
{"v":1,"type":"event","event":"proximity","data":{"distance_mm":280}}
{"v":1,"type":"event","event":"imu_alert","data":{"roll":46.2,"shake":true}}
{"v":1,"type":"telemetry","data":{"distance_mm":620,"roll":1.2,"pitch":0.8,"yaw_servo":90,"pitch_servo":95,"vbat":4.05}}
```

---

## 7. 配套代码模块索引

* [全局配置文件](../config/config.json)
* [跨端协议数据模型](../robot_ai/protocol/schemas.py)
* [星果性格与传感器反射](../robot_ai/brain/persona.py)
* [L0 极速快反规则引擎](../robot_ai/brain/fast_rules.py)
* [动作指令编译器与安全限幅](../robot_ai/brain/action_compiler.py)
* [混合大模型引擎](../robot_ai/brain/llm_providers.py)
* [ASR/TTS 语音适配层](../robot_ai/brain/speech_providers.py)
* [交互状态机与 GX10 网关服务](../robot_ai/brain/fsm.py) / [server.py](../robot_ai/brain/server.py)
* [松果 CAM 离线唤醒、VAD 与音频 IO](../robot_ai/pinecone/wake_vad.py) / [audio_io.py](../robot_ai/pinecone/audio_io.py)
* [松果 CAM 屏幕表情 UI 与备用演示台](../robot_ai/pinecone/ui_server.py)
* [ESP32-S3 传输层、虚拟仿真器与参考固件](../robot_ai/hardware/transport.py) / [esp32s3_protocol_demo.ino](../firmware_reference/esp32s3_protocol_demo.ino)
* [一键联调启动脚本](../scripts/start_all_local.py) / [全链路自动化测试](../tests/test_end_to_end.py)
