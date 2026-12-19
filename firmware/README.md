# 【已归档废弃】ESP32-S3 外接固件目录（`firmware/`）

> **当前仓库真实状态**：🚫 **本路线已在 V3.0 正式废弃，未交付独立 ESP32-S3 固件，当前真机系统零 ESP32 运行。**

## 为什么废弃？
原计划通过外接 ESP32-S3 挂载面包板传感器（`MPU6050`/`MPU6500`、`VL53L0X`、`WS2812`、`KY-037`）再串口回传给松果 CAM，但实际车载环境中杜邦线易松动虚接、增加供电与外壳体积风险。

## 现行替代方案（已实机跑通）
- 现行真机系统直接读取 **松果 CAM 原生内置硬件**：
  - **ST `LSM6DSOW` 六轴 IMU**：10Hz 姿态遥测、重力眼神、急弯高负荷门控、急刹碰撞触发行车记录仪锁存、熄火微振检测；
  - **`cw2015` 电池监控芯片**：实时读取板载电池电压与百分比（实测 `4.17V`），支持拔电/断电提醒；
  - **板载 `maix.light.Light` 警示灯**：路障预警与提示频闪。
- 驱动代码位于：[`ai_interaction_system/robot_ai/hardware/pinecam_sensors.py`](../ai_interaction_system/robot_ai/hardware/pinecam_sensors.py)（启动参数 `--esp32 native`）。

## 历史参考文件说明
- [`ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino`](../ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino) 仅为 `ik76` 早期编写的串口协议参考样例，**并非当前系统部署固件，也非外部已交付固件**，仅保留作历史归档（若未来确有外接灯带扩展需求，仍可切回 `--esp32 serial` 复用协议）。
