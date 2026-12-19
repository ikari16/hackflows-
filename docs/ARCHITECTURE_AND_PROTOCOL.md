# 星果 StarCone · 系统架构与硬件通信协议规范 (V3.0 单机一体原生版)

> **V3.0 重大演进**：现已支持 **「单台松果 CAM 原生硬件一体独立运行（`--esp32 native`）」**——直接接管松果机身自带的 **ST LSM6DSOW 六轴 IMU**、**cw2015 电池计** 与 **板载警示灯**，并内嵌 **`8.49MB MobileNetV2` 离线远距路障识别模型**（`~302ms/帧`，彻底不依赖外接 ESP32、不依赖 GX10 超算、断网也能预警）。历史 ESP32-S3 JSON Lines V2 协议仍完整保留供可选扩展。

---

## 1. 系统整体拓扑（V3.0 单机一体真机落地形态）

```mermaid
flowchart LR
    subgraph CAR["车内独立本体 (单台松果 CAM，零外接开发板 / 零改装插电即用)"]
        direction TB
        subgraph PC["松果 CAM (MaixCAM2 / AX630C)"]
            UI24["2.4寸原生触摸屏 (pineacam_face_display.py)\n极简主屏 + 二级哑光控制台"]
            KWS["NPU 离线唤醒 (starcone_kws_worker.py)\nam_3332_192_int8.mud · 默认「团子」"]
            O5["O5 Harness 1.1.12 (MiniCPM-o 5 + 8工具)"]
            EDGE["端侧离线路障模型 (MobileNetV2 · 8.49MB)\n~302ms · 7类 88.6% · 危险召回 93.0%"]
            SEN["松果原生硬件驱动 (pinecam_sensors.py)\nLSM6DSOW 六轴IMU + cw2015 电量 + 板载警示灯"]
            CAM["后置摄像头 (starcone_cam_streamer.py)\n15.6fps MJPEG 实时流 + 12fps 循环录影记录仪"]
            GW["StarCone 核心网关 (:8080) + 7页同源 Web UI (:8090)\nFSM / MCP智能大脑 / 高德导航 / 飞书机器人 / 天气 / 定时器"]
            KWS <--> O5
            O5 -- "8 Custom HTTP Tools" --> GW
            UI24 <--> GW
            SEN -- "10Hz 遥测/急刹/熄火" --> GW
            CAM --> EDGE --> GW
        end
    end

    subgraph PHONE["手机 / 电脑伴侣端 (USB 10.33.59.1 / Wi-Fi 192.168.43.23 零跨域)"]
        WEB["专业控制台 /debug · 车主页 /app · 设置页 /settings · 四皮肤大屏 /tuanzi"]
    end

    subgraph CLOUD["真实云端生态 (已实测打通)"]
        AMAP["高德官方 MCP (15工具) + 高德 Web 实时导航 (amap_live)"]
        FS["飞书官方企业应用机器人 (feishu_app · 自动续期) + 10平台通道"]
        WX["Open-Meteo 免 Key 实时天气 + 可选多模型商 API"]
        GX10["华硕 GX10 超算 (仅作研发端离线训练工作站，不上车)"]
    end

    GW <--> WEB
    GW <--> AMAP
    GW <--> FS
    GW <--> WX
    GX10 -. "蒸馏/训练产出 hazard_edge_v1.onnx" .-> EDGE
```
    end

    WEB <--> GW
    GW --> BRIDGE
    GW --> M0
    GW --> M1
    GW --> M2
    GW --> NAV
```

---

## 2. 松果 CAM 板端进程与硬件资源独占设计

松果 CAM（AX630C）的屏幕 `VO`、摄像头 `VI`、声卡 `hw:0,0` 均为单进程独占外设。为确保演示全程零报错、零冲突、零自打断，板端严格运行 **4 个协作进程**（总可用内存富余约 `270 MB`）：

| 进程 | 内存 | 独占硬件 / 端口 | 职责 |
| :--- | :---: | :--- | :--- |
| `start_car_node.py --harness-companion` | ~34 MB | TCP `:8080`, `:8090`, ESP32 串口 | 核心业务网关、24+ API、8 个 O5 工具、6 页 Web UI、硬件音量控制 |
| `pineacam_face_display.py` | ~56 MB | `display.Display(640,480)` + `TouchScreen` | 2.4 寸 OLED 极简主屏（两行数据 + 单一控制入口）与二级哑光控制台 |
| `starcone_voice_manager.py` | ~22 MB | 协调 `hw:0,0` 交接 + `aplay` 提示音 | 监听 `/api/v1/wake_words` 热更新，按需拉起/关闭 KWS 与 O5，零设备冲突 |
| `starcone_kws_worker.py` ↔ `o5-harness-rs` | ~38 MB / ~16 MB | 互斥独占 `hw:0,0` 麦克风 | 待机跑 7.2MB NPU 离线中文唤醒词（默认「团子」）；命中后释放麦交棒 O5 实时语音 |

> **关键防坑铁律**：
> 1. 启动 `pineacam_face_display.py` 前必须 `systemctl stop launcher.service` 并清理 `launcher_daemon`/`launcher`，否则 `VO init failed (0x80038a80)`。
> 2. 切勿修改 `/maixapp/modelbest/`（OTA 托管）；仅写 `/root/o5_config.json`。
> 3. 单次后置摄像头抓拍后必须立即 `cam.close()` 再发网络请求，避免 `AX_POOL` 崩溃。

---

## 3. ESP32-S3 双向通信协议（JSON Lines `v=2`）

传输层：松果 CAM ↔ ESP32-S3 **UART 串口 `115200 8N1`**（兼容局域网 TCP `:9000` 与软件模拟器 `--esp32 simulator`），单行紧凑 JSON + `\n`。

### 3.1 下行控制帧（松果 → ESP32-S3）
已移除旧版 `gimbal` 舵机字段，新增 `济宁下小雨` 与 `晴天` 设计的 7 态 `face_cmd`、`skin` 与 `buzzer`：
```json
{"v":2,"seq":12,"type":"cmd","state":"ALERT","emotion":"alert","face_cmd":"OBSTACLE","skin":"thanos","light":{"mode":"alert_hazard","rgb":[255,30,0],"brightness":85,"period_ms":220},"buzzer":"hazard"}
```
* **`face_cmd`（7 态）**：`IDLE` / `THINK` / `HAPPY` / `TOUCHED` / `MOKU` / `OBSTACLE` / `DROWSY`
* **`light.mode`**：`off` / `solid` / `breathe` / `blink` / `rainbow` / `speaking` / `alert_brake` / `alert_hazard`（红黄交替爆闪）
* **`buzzer`**：`null` | `"wake"` | `"snap"` | `"remind"` | `"alert"` | `"hazard"` | `"moku"`
* **供电安全限幅**：编译器强制 `brightness <= 85`，防止灯环峰值拉低 5V 电源。

### 3.2 上行确认、遥测与车载事件帧（ESP32-S3 → 松果）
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

### 3.3 交互与安全优先级规则
1. **`OBSTACLE` 路障预警最高优先级锁定**：活跃路障警报期间，低优先级 `touch` / `proximity` 不得覆盖警报画面与爆闪，直到超时或手动解除。
2. **驾驶认知负荷门控（发明专利 1）**：`telemetry` 检测到 `|roll| >= 16°`、急刹、颠簸或活跃路障时切入 `high` 负荷，新起草的 Muse 任务自动挂起暂缓打扰；恢复平稳后自动提示，并对着 `VL53L0X` **挥手（`<150mm`）或轻拍触摸** 完成免视授权执行。
3. **持久木鱼态**：进入 `moku` 后语音播报结束不会重置回 `idle`，持续保持木鱼画面并支持点屏/语音高频累加功德，直到主动退出或触发高优安全预警。
