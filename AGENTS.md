# AGENTS.md — StarCone 星果项目开发与硬件铁律速查

> 本文件汇总 StarCone 仓库的 V3.0 单机一体架构约束、真机环境、回归测试基线与赛前收口重点，方便项目成员与 AI 编程助手快速对齐。

---

## 1. 项目定位与硬性决策（V3.0 定稿）
- **产品定位**：面向**没有智能驾驶的传统燃油车**的独立中控台 AI 行动副驾（产品差异化、BOM 与 3+1 专利主笔：`ik76`；四皮肤表情与动作：`济宁下小雨` & `晴天`）。
- **现行硬件架构（零外接开发板 · 单机一体）**：单台 **松果 CAM（MaixCAM2 / AX630C）**——正面 2.4 寸 `640×480` 触摸屏 + 双麦 + 扬声器，背面固定视角后置前视摄像头，机身内置 **ST LSM6DSOW 六轴 IMU + cw2015 电池计 + 板载警示灯**（`--esp32 native`）。
- **已废弃方案（请勿重新引入）**：双轴 MG90S 舵机云台、外接 ESP32-S3 + 杜邦线传感器、车端依赖 GX10 8B 大模型推理、飞书个人版 `user_access_token` 发消息、USB-ADB 有线控手机。
- **视觉与对话模型策略**：
  - **远距路障识别**：默认 **`local_first`**（松果本机离线 `assets/edge_models/hazard_edge_v1.onnx`，`MobileNetV2 256×256 · 8.49MB`，纯推理 `~302ms`，断网无超算独立运行）；
  - **实时对话与多模型商**：松果内置 / OpenBMB MAP 平台优先（`O5 Harness 1.1.12` / `MiniCPM-o 5`），支持 `/debug`、`/settings` 热切其他模型商与离线兜底。

---

## 2. 必跑回归测试基线
```bash
cd ai_interaction_system
python3 tests/test_end_to_end.py
# 基线：Ran 14 tests ... OK
```

---

## 3. 松果 CAM 真机环境与 5 条硬件防踩坑铁律
- **真机地址**：USB 直连 `http://10.33.59.1:8090` / Wi-Fi `http://192.168.43.23:8090`（SSH `root@...`，密码 `sipeed`，板端路径 `/root/starcone/`）。
- **硬件铁律**：
  1. **严禁修改 `/maixapp/modelbest/`**（官方 OTA 托管），用户配置仅写 `/root/o5_config.json`。
  2. **显示独占**：启动原生 `display.Display(640, 480)` 前必须 `systemctl stop launcher.service` 且清理 `launcher_daemon`/`launcher`，防止 `VO init failed (0x80038a80)`。
  3. **麦克风独占**：`starcone_kws_worker.py`（NPU 离线唤醒「团子」）与 `o5-harness-rs` 不能同时占用 `hw:0,0`，统一由 `starcone_voice_manager.py` 互斥调度。
  4. **摄像头 `AX_POOL` 防崩与 AE 预热**：单拍至少预热 15 帧防过曝全白且在 `finally` 中立刻 `cam.close()`；15fps 实时流与 12fps 记录仪共享 `starcone_cam_streamer.py` 子进程，无人观看 3 秒后自动释放镜头。
  5. **状态优先级与单调时钟**：`OBSTACLE` 路障预警最高优先级锁定，低优触摸/拍手不得覆盖；所有计时器使用 `time.monotonic()` 防 NTP 跳变误休眠。
- **隐私安全**：绝不提交 API Key、飞书密钥、`runtime_profile.json`、`mcp_channels.json`、`reminders.json`、`wake_words.json`。

---

## 4. 赛前最后收口顺序
1. **真实环境语音唤醒与 5 大指令回归**：喊「团子」（当前 `gate=0.15`）测回声抑制、换肤、天气、高德导航与飞书发消息。
2. **多类路障实拍报警彩排**：手机打开滑坡/倒树/落石/施工/动物/积水图片对准后置镜头验收 `MobileNetV2` → `OBSTACLE` → 警示灯闪 → 记录仪锁存。
3. **装壳供电烤机 + 4 分钟路演联排**：30 分钟稳定烤机 + 一镜到底保底演示视频。
