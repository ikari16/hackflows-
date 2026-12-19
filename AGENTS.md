# AGENTS.md — StarCone 星果项目开发与硬件铁律速查

> 本文件汇总 StarCone 仓库的核心架构约束、真机环境、测试基线与下一步重点任务，方便项目成员与 AI 编程助手快速对齐。

---

## 1. 项目定位与硬性决策
- **产品定位**：面向**没有智能驾驶的传统燃油车**的独立中控台 AI 行动副驾。
- **硬件架构**：松果 CAM（MaixCAM2 / AX630C，正面 2.4 寸 `640×480` 触摸屏+双麦+扬声器，背面**固定视角**后置前视摄像头）+ ESP32-S3（WS2812、MPU6050/MPU6500 六轴 IMU、VL53L0X、触摸、可选 KY-037）+ 华硕 Ascent GX10 超算（**不在车上**，用于私有云推理与远距路障微调训练）。
- **已取消舵机云台**：不要重新引入 MG90S 双轴舵机云台或云台角度控制字段。
- **模型策略**：松果内置 / OpenBMB MAP 平台优先（`O5 Harness 1.1.12` / `MiniCPM-o 5` 实时语音 + `MiniCPM-V-4.7-35B-A3B` 视觉），支持在 `/debug` 和 `/settings` 热切换 GX10 / 通义 / DeepSeek / 豆包 / 智谱 / 自定义 API / 离线兜底。

---

## 2. 必跑回归测试基线
```bash
cd ai_interaction_system
python3 tests/test_end_to_end.py
# 基线：Ran 10 tests ... OK（约 2 秒）
```

---

## 3. 松果 CAM 真机环境与 5 条硬件防踩坑铁律
- **真机 Wi-Fi**：`root@192.168.43.23`（密码 `sipeed`），板端路径 `/root/starcone/`，Web 控制台 `http://192.168.43.23:8090/debug`，四皮肤大屏 `http://192.168.43.23:8090/tuanzi`。
- **硬件铁律**：
  1. **严禁修改 `/maixapp/modelbest/`**（官方 OTA 托管），用户配置仅写 `/root/o5_config.json`。
  2. **显示独占**：启动原生 `display.Display(640, 480)` 前必须 `systemctl stop launcher.service` 且清理 `launcher_daemon`/`launcher`，防止 `VO init failed (0x80038a80)`。
  3. **麦克风独占**：`starcone_kws_worker.py`（NPU 离线唤醒「团子」）与 `o5-harness-rs` 不能同时占用 `hw:0,0`，统一由 `starcone_voice_manager.py` 互斥调度。
  4. **摄像头 `AX_POOL` 防崩**：单次 MaixPy 抓拍后必须在 `finally` 中立刻 `cam.close()` 再发模型 API 请求。
  5. **状态优先级与单调时钟**：`OBSTACLE` 路障/声振警报最高优先级锁定，低优触摸/拍手不得覆盖；所有计时器使用 `time.monotonic()` 防 NTP 跳变误休眠。
- **隐私安全**：绝不提交 API Key、Webhook URL、`runtime_profile.json`、`reminders.json`、`wake_words.json`。

---

## 4. 下一步重点推进顺序
1. **华硕 GX10 远距路障微调训练**：见 [`ai_interaction_system/training/GX10_HAZARD_FINETUNE_GUIDE.md`](./ai_interaction_system/training/GX10_HAZARD_FINETUNE_GUIDE.md)（GX10 连 Mac → 6 类路障数据采集与标注 → ROI 预处理 → `MiniCPM-V` LoRA 微调 → 部署回 `hazard_detector.py`）。
2. **松果后置镜头真实远距路障巡检触发**：接通真实抓拍（语音/按键/低频定时）→ 微调 VLM / MAP 识图 → 实拍照片验证红黄爆闪预警。
3. **高德真实导航 Key + 手机 Muse 真机联动**：填入免费高德 Web Key 与 Bark/飞书/MacroDroid Webhook 实测闭环。
4. **明天 ESP32-S3 到货串口首联**：烧录 [`esp32s3_protocol_demo.ino`](./ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino)，启用 `ENABLE_MPU_IMU`（兼容 MPU6050/MPU6500 + 怠速微震动熄火检测）与 `ENABLE_VL53L0X`，将 `--esp32 simulator` 改为 `--esp32 serial`。
