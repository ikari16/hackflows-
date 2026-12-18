# 星果 StarCone · 经典燃油车 AI 行动副驾系统架构与接口协议规范 (V2 无云台版)

> 本文档为五人团队（`stefan`、`晴天`、`北辰浅港`、`ik76`、`济宁下小雨`）共同遵守的唯一系统架构与跨模块通信契约（Protocol `v=2`）。

---

## 1. 系统整体拓扑（车上不放超算，固定视角前后双功）

```mermaid
flowchart LR
    subgraph CAR["车内独立本体 (松果 CAM + ESP32-S3，零改装插点烟器 Type-C 即用)"]
        direction TB
        subgraph PC["松果 CAM (车端边缘主机 · 正面交互 + 背面固定前视眼)"]
            FRONT["正面: 触摸屏(/face) + 麦(离线唤醒/VAD) + 扬声器(防回声锁)"]
            REAR["背面: 固定后置摄像头 (朝前挡风玻璃)"]
            EDGE["车端核心引擎: L0快反 / FSM / 远距路障ROI / 下车清单 / Muse门控 / 导航协作"]
            FRONT <--> EDGE
            REAR --> EDGE
        end
        subgraph ESP["ESP32-S3 (车身小脑与行车传感 · 成员3 北辰浅港)"]
            PROTO["JSON Lines V2 协议解析 (UART 115200)"]
            LED["WS2812 氛围与警示灯环 (含 alert_brake / alert_hazard)"]
            SENS["MPU6050(急刹/倾角/颠簸) + VL53L0X(迎宾/挥手盲操) + 触摸 + ACC熄火"]
            PROTO --> LED
            SENS --> PROTO
        end
        EDGE <== "机身内部 UART 串口 115200 8N1" ==> PROTO
    end

    subgraph AI["多模型商端云算力路由 (/settings 热切换)"]
        M0["第一优先: 松果内置模型 (OpenBMB MiniCPM-o / MiniCPM-V)"]
        M1["可选云端 API: 通义千问 / DeepSeek / 豆包 / 智谱 / 自定义"]
        M2["华硕 GX10 私有超算 (不在车上!): 家庭私有大脑 + 行程手账 + LoRA 路障微调"]
    end

    subgraph EXT["外部协作服务"]
        NAV["高德地图 Web API (ETA / 沿途服务区与加油站)"]
        HOOK["Muse 真发消息 Webhook (飞书 / 企业微信 / 钉钉 / Bark)"]
    end

    EDGE --> M0
    EDGE --> M1
    EDGE --> M2
    EDGE --> NAV
    EDGE --> HOOK
```

---

## 2. 跨模块通信协议：AI 引擎 <-> ESP32-S3（JSON Lines `v=2`）

传输层默认采用 **松果 CAM 与 ESP32-S3 机身内部 UART 串口（`115200, 8N1`）**，同时兼容局域网 Wi-Fi TCP（`:9000`），每帧单行紧凑 JSON + `\n` 结尾。

### 2.1 下行控制帧（松果 -> ESP32-S3）
已移除旧版 `gimbal` 舵机字段，新增 `state`、`emotion` 与 `buzzer` 同步字段（若 ESP32 接副屏或蜂鸣器可直接消费）：
```json
{"v":2,"seq":12,"type":"cmd","state":"ALERT","emotion":"alert","light":{"mode":"alert_hazard","rgb":[255,30,0],"brightness":85,"period_ms":220},"buzzer":"hazard"}
```
* **`light.mode` 枚举**：`off`（熄灭）、`solid`（常亮）、`breathe`（呼吸）、`blink`（慢闪）、`rainbow`（流光彩虹）、`speaking`（说话律动）、`alert_brake`（急刹红灯爆闪）、`alert_hazard`（远距山体滑坡/倒树红黄双色交替爆闪）。
* **`buzzer` 枚举**：`null` | `"wake"` | `"snap"` | `"remind"` | `"alert"` | `"hazard"`。
* **亮度硬件保护上限**：编译器强制限幅 `brightness <= 85`，避免 WS2812 峰值拉低 5V 供电。

### 2.2 上行确认、遥测与车载事件帧（ESP32-S3 -> 松果）
```json
{"v":2,"ack":12,"type":"ack","ok":true}
{"v":2,"type":"telemetry","data":{"distance_mm":650,"roll":18.5,"pitch":1.2,"accel_x":-0.12,"accel_y":0.38,"accel_z":1.02,"vbat":5.0,"acc_power":true}}
{"v":2,"type":"event","event":"touch","data":{"pressed":true}}
{"v":2,"type":"event","event":"proximity","data":{"distance_mm":260}}
{"v":2,"type":"event","event":"wave","data":{"distance_mm":95}}
{"v":2,"type":"event","event":"hard_brake","data":{"accel_x":-0.85,"roll":2.1}}
{"v":2,"type":"event","event":"rough_bump","data":{"roll":38.0,"shake":true}}
{"v":2,"type":"event","event":"engine_off","data":{"reason":"acc_power_drop"}}
```
* **物理传感器事件优先级规则**：
  1. `wave`（`<150mm` 挥手）或 `touch`：若当前存在待授权的 **Muse 个人助理任务** -> **直接完成免视物理授权并执行**；否则 `wave` 在说话时静音打断、空闲时触发后置镜头盲拍前方风景，`touch` 触发摸头解压。
  2. `telemetry`（建议 `10Hz`）：实时驱动松果 `/face` 屏幕大眼睛重力惯性甩动，并实时计算 **驾驶认知负荷（`low` / `high`）** 门控 Muse 交互时机。
  3. `engine_off`（或遥测中 `acc_power: false`）：立刻触发下车防遗忘清单播报（常带固定项 + 本次对话提取临时项 + 驻车待办 + 订餐/外卖取餐码）。

---

## 3. 核心 HTTP REST API 列表（网关 `:8080`，UI 端口 `:8090` 全量同源反代）

| 路径 | 方法 | 说明 |
| :--- | :--- | :--- |
| `/health`、`/api/v1/state` | `GET` | 获取全局状态快照（UI 表情、驾驶负荷、导航 ETA、待授权 Muse、活跃路障与传感器数据） |
| `/api/v1/interact/wake` | `POST` | 语音/触屏物理唤醒 |
| `/api/v1/interact/text` | `POST` | 统一文本交互（自动串联 Muse 确认 -> 路障指令 -> 熄火 -> 隐式遗忘抽取 -> Muse 草拟 -> 导航 -> 视觉 -> L0 -> 多模型商） |
| `/api/v1/interact/voice` | `POST` | 上传 16kHz WAV Base64 音频执行 ASR + 交互 |
| `/api/v1/interact/vision` | `POST` | 后置摄像头抓拍前方道路/风景并走多模态 VLM 问答 |
| `/api/v1/interact/playback_done` | `POST` | 播报完成通知，触发状态机 `SPEAKING -> LISTENING/IDLE` 精准回落 |
| `/api/v1/hazard/scan` | `POST` | 远距离非标突发路障低延迟扫描（支持真实 VLM 推理或 `simulated_hazard` 展台演练） |
| `/api/v1/muse` | `GET` | 查询当前驾驶负荷与 Muse 待办/已完成任务队列 |
| `/api/v1/muse/approve` / `cancel` | `POST` | 授权执行或取消待确认 Muse 任务 |
| `/api/v1/reminders` | `GET/POST` | 查询与自由编辑默认下车常带清单、提醒风格、临时遗忘物与待办事项 |
| `/api/v1/parking/engine_off` | `POST` | 触发燃油车熄火下车遗忘物语音播报并自动清空一次性临时项 |
| `/api/v1/nav/route` | `POST` | 规划路线（高德 Web API 实连或内置高速路网兜底） |
| `/api/v1/settings` / `settings/test` | `GET/POST` | 车主账号登录、可选模型商热切换、Webhook/高德 Key 配置与一键连通性测试 |
| `/api/v1/journal` / `journal/summarize` | `GET/POST` | 查询行车事件与后置旅拍照片，调用华硕 GX10 私有大脑生成行程复盘手账 |
| `/api/v1/audio/latest` | `GET` | 松果端后台播报线程轮询由传感器或 `/director` 触发的最新语音 |
| `/api/v1/snapshots/<filename>` | `GET` | 访问后置镜头抓拍落盘的 JPEG 路况/风景照 |
