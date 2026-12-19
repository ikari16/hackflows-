# 星果 (StarCone) · AI 交互子系统开发与板端运维手册（V3.0）

> 负责成员：`ik76`（成员4 · AI 交互系统、产品差异化构想、BOM 与专利布局）
> 完整全量 API 契约见 [`../docs/API_AND_INTERFACE_SPEC.md`](../docs/API_AND_INTERFACE_SPEC.md)，V3.0 诚实进度（已完成 / 已废弃 / 待收口）见 [`../docs/PROJECT_STATUS_AND_ROADMAP.md`](../docs/PROJECT_STATUS_AND_ROADMAP.md)。

---

## 一、 代码模块职责速览

| 目录 / 文件 | 核心职责 |
| :--- | :--- |
| `robot_ai/brain/fsm.py` | 核心状态机（单调时钟、四皮肤、持久木鱼、路障高优锁、Muse 门控、定时提醒器、4 大场景模式、下车防遗忘） |
| `robot_ai/brain/server.py` | 零依赖多线程 HTTP 网关（`:8080`，REST API、O5 工具回调、MJPEG 实时流、记录仪回放与 MP4 下载、硬件音量） |
| `robot_ai/brain/hazard_detector.py` | 远距非标路障检测器（默认 **`local_first`** 本机离线 `MobileNetV2 8.49MB` ~302ms，支持双引擎/VLM 切换） |
| `robot_ai/brain/mcp_hub.py` | 通用云端 MCP Streamable HTTP（JSON+SSE）+ LLM 智能选工具/口语摘要 + **飞书官方企业机器人 (`feishu_app`)** 与 11 平台通道 |
| `robot_ai/brain/muse_agent.py` | 类 Muse 安全个人代理（驾驶负荷门控 + 6 类高频车载行动 + 云端 MCP/机器人真分发） |
| `robot_ai/brain/dashcam.py` | 12fps 循环录影行车记录仪（与 15.6fps 实时流共享镜头，急刹/碰撞/路障自动锁存，网页回放 + MP4 导出） |
| `robot_ai/brain/weather.py` | 免 API Key 实时联网行车天气与恶劣气象驾驶建议（Open-Meteo） |
| `robot_ai/brain/navigation.py` | 高德地图 Web API 实时路线 ETA + 沿途加油站/服务区检索（已实测 `amap_live`） |
| `robot_ai/brain/reminders.py` | 下车防遗忘清单（常带项可编辑 + 对话隐式抽词 + 驻车待办） |
| `robot_ai/hardware/pinecam_sensors.py` | **松果原生硬件驱动（零外接 ESP32）**：内置 `LSM6DSOW` 六轴 IMU + `cw2015` 电池计 + 板载警示灯 |
| `robot_ai/pinecone/wake_words.py` | 自定义中文语音唤醒词管理 + 板端 20,888 汉字转 NPU 拼音编译 + 版本热更新 |
| `robot_ai/pinecone/harness_bridge.py` | O5 Harness 8 个自定义 HTTP 工具声明与分发逻辑 + `/v1/chat/completions` 代理 |
| `robot_ai/pinecone/debug_hub_html.py` | 哑光工业风专业控制台（`/debug` & `/console`，含 15fps 双视窗、记录仪、路障引擎切换、原生 IMU 遥测、MCP 管理） |
| `robot_ai/pinecone/mobile_app_html.py` | 车主极简手机伴侣页（`/app`，含一键场景模式、实时 Muse 消息桥、实时流/记录仪、硬件状态行） |
| `robot_ai/pinecone/ui_server.py` | 7 页同源反代 Web UI 服务（`:8090`）+ `济宁下小雨` & `晴天` 四皮肤表情动作资源 `/assets/skins/*` |
| `assets/edge_models/hazard_edge_v1.onnx` | GX10 训练的 **8.49MB 端侧离线 `MobileNetV2 (256×256)`** 路障识别模型（7 类 `88.6%` / 召回 `93.0%`） |
| `scripts/starcone_cam_streamer.py` | 按需 15.6fps MJPEG 后置镜头推流子进程（15 帧 AE 预热，闲置 3s 自动释放 `AX_POOL`） |
| `scripts/install_pineacam_app.sh` | 在松果原厂桌面注册「星果副驾」一键启动图标（`/maixapp/apps/starcone_copilot/`） |
| `scripts/install_edge_hazard_to_pineacam.sh` | 一键刷入端侧离线 `MobileNetV2` 模型到松果本机 |

---

## 二、 常用开发与运维命令

### 1. 本地测试与仿真（Mac / Windows / Linux）
```bash
cd ai_interaction_system
python3 tests/test_end_to_end.py        # 14/14 全链路自动化测试
python3 scripts/start_all_local.py      # 启动本地仿真（访问 http://127.0.0.1:8090/debug）
```

### 2. 松果 CAM 真机部署与启动（USB `10.33.59.1` 或 Wi-Fi `192.168.43.23`，密码 `sipeed`）
```bash
# Mac 端同步代码到板端 /root/starcone
bash scripts/deploy_to_pineacam.sh 10.33.59.1

# 一键刷入端侧离线 MobileNetV2 路障识别模型（8.49MB）
bash scripts/install_edge_hazard_to_pineacam.sh 10.33.59.1

# 板端一键启动单机一体原生模式（默认 --esp32 native，零外接 ESP32！）
ssh root@10.33.59.1 "bash /root/starcone/scripts/run_tuanzi_on_board.sh"

# 板端一键退回松果原厂桌面
ssh root@10.33.59.1 "bash /root/starcone/scripts/restore_launcher.sh"
```

### 3. 板端快速排障命令
```bash
# 查看 4 个核心进程是否全部在线
ps aux | grep -iE "start_car_node|pineacam_face_display|starcone_voice_manager|starcone_kws_worker|o5-harness-rs" | grep -v grep

# 查看 NPU 唤醒词实机识别得分与调度状态
tail -n 40 /tmp/voice_manager.log

# 查看 2.4 寸屏幕与触摸坐标日志
tail -n 30 /tmp/face_display.log

# 查看 O5 实时语音日志（口播回合 / 工具调用）
grep -E "tool_call|口播回合|Ready|ERROR" /maixapp/modelbest/current/apps/map_omni_cam2/o5_harness_rs.log | tail -n 30
```
