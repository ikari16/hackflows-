# ESP32-S3 底层固件工作区（成员3：北辰浅港）

> **重要变更（V2 无云台版）**：无需编写双轴 MG90S 舵机控制与角度校准代码，全力把 **WS2812 灯光 + 车载行车传感** 做到零误触、零掉线！

## 参考固件与协议契约
* 可直接编译烧录的 V2 参考固件：[`ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino`](../ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino)
* 完整 JSON Lines V2 双向通信协议：[`docs/ARCHITECTURE_AND_PROTOCOL.md`](../docs/ARCHITECTURE_AND_PROTOCOL.md)

## 逐项验收清单
- [ ] **UART 115200 串口双向通信**：收到 `{"v":2,"seq":1,...}\n` 稳定回复 `{"v":2,"ack":1,"type":"ack","ok":true}\n`。
- [ ] **WS2812 灯光模式**：支持 `off / solid / breathe / blink / rainbow / alert_brake（急刹红闪）/ alert_hazard（远距路障红黄双色交替爆闪）`。
- [ ] **触摸模块**：按下防抖 `600ms`，上报 `event: "touch"`。
- [ ] **VL53L0X 激光测距**：`<150mm` 上报 `event: "wave"`（挥手盲操确认/拍照/静音）；`150~380mm` 上报 `event: "proximity"`（上车迎宾）。
- [ ] **MPU6050 六轴姿态**：`10Hz` 上报 `telemetry`（`roll, pitch, accel_x, accel_y, accel_z`），驱动松果屏幕大眼睛重力惯性甩动与驾驶认知负荷门控。
- [ ] **（加分项）ACC 点烟器断电检测**：检测到外部 5V 掉电时立即上报 `event: "engine_off"`，触发下车防遗忘物品播报。
