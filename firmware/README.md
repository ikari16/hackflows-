# ESP32-S3 底层固件工作区（成员3：北辰浅港）

> **V2.2 硬件整合更新**：已取消双轴 MG90S 舵机云台，参考固件已升级支持 **MPU6050 / MPU6500 (MPU6560) 原生 I2C 通用驱动**（无需担心老库 `WHO_AM_I=0x70` 报错）+ **发动机怠速微震动归零自动识别熄火** + 可选 **KY-037 声振双模融合 & 敲台面敲木鱼**！

## 可直接烧录的参考固件与协议契约
- V2.2 通用参考固件：[`ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino`](../ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino)
- 完整 JSON Lines V2 双向通信协议：[`docs/API_AND_INTERFACE_SPEC.md`](../docs/API_AND_INTERFACE_SPEC.md)

## 硬件接线优先级与逐项验收清单
- [ ] **P0 · UART 115200 串口双向通信**：收到 `{"v":2,"seq":1,...}\n` 稳定回复 `{"v":2,"ack":1,"type":"ack","ok":true}\n`。
- [ ] **P0 · WS2812 氛围警示灯环**（默认 GPIO 6）：支持 `off / solid / breathe / blink / rainbow / alert_brake（急刹红闪）/ alert_hazard（远距路障红黄交替爆闪）`，亮度上限 `<=85`。
- [ ] **P0 · 触摸模块**（默认 GPIO 7）：按下防抖 `600ms`，上报 `event: "touch"`（摸头解压 / Muse 轻拍授权）。
- [ ] **P0 · MPU6050 / MPU6500 (MPU6560) 六轴 IMU**（默认 I2C SDA=8 / SCL=9）：取消 `#define ENABLE_MPU_IMU` 注释即启用；自动识别 `0x68`/`0x70`，10Hz 上报 `telemetry`，并自动在发动机怠速微震动归零 5 秒后上报 `event: "engine_off"`（零破线识别燃油车熄火！）。
- [ ] **P0 · VL53L0X 激光测距**（共用 I2C 8/9）：取消 `#define ENABLE_VL53L0X` 注释；`<150mm` 上报 `event: "wave"`（挥手盲操授权），`150~380mm` 上报 `event: "proximity"`（上车迎宾）。
- [ ] **P2 选配 · KY-037 声音阈值模块**（默认 DO=GPIO 10）：取消 `#define ENABLE_KY037` 注释并将蓝色电位器拧至**高阈值**（不响应日常说话）；与 IMU 同震上报 `event: "sound_impact"`（声振双模碰撞预警），单独敲台面/拍手上报 `event: "knock_clap"`（免触屏敲木鱼）。若展厅太吵频繁误触，直接注释掉即可，绝不影响主流程。
