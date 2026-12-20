# StarCone 星果 · V3.0 诚实进度总清单（已完成 / 已废弃 / 待收口）

> **更新日期**：2026-12-19 23:55 | **维护人**：`ik76`（成员4 · AI 交互系统、产品差异化构想、BOM 与专利布局）
> **仓库最新架构**：**单台松果 CAM 原生一体独立运行（`--esp32 native`）** — 内置 **`LSM6DSOW` 六轴 IMU + `cw2015` 电池计 + 板载警示灯** + **`8.49MB MobileNetV2` 本机离线远距路障识别** + **15.6fps 实时流 & 12fps 循环行车记录仪** + **高德官方 MCP / 实时导航 + 飞书官方企业机器人**。

---

## 一、 已实机完成并验收清单（Done）

| 模块分类 | 已完成内容 | 实机验收证据 |
| :--- | :--- | :--- |
| **1. 产品差异化、BOM 与专利（`ik76`）** | 2025–2026 竞品对标、燃油车 AI 行动副驾定型、¥150~¥220 量产 BOM 与 ¥399~¥499 定价测算、**3 项发明 + 1 项实用新型专利布局** | 已归档于 [PRODUCT_STRATEGY_AND_PATENTS.md](./PRODUCT_STRATEGY_AND_PATENTS.md) |
| **2. 四皮肤表情与动作（`济宁下小雨` & `晴天`）** | 团子 / 紫金灭霸 / 抽象奶蛙 / 永雏塔菲（46 张 `240×320` PNG + `tuanzi_face.html` 350ms 实时同步）+ `OBSTACLE` 最高优先级锁定 + 持久敲木鱼 | 2.4 寸物理屏与 `/tuanzi` 大屏真机同步跑通 |
| **3. 松果桌面图标 & Harness 自动接管** | `/maixapp/apps/starcone_copilot/`（「星果副驾」桌面图标）+ **`O5 Harness → 星果副驾` 自动无缝接管**（零修改 `/maixapp/modelbest/`，`systemd-run -p KillMode=none` + `LD_LIBRARY_PATH` 补全，无头语音切至独立 `o5_headless_config.json`）+ 脱机断网唤醒快速提示 + `/app` 车主手机页 + 4 大一键模式 | 实机验收 4 进程全活：`pineacam_face_display` (`zh=True`) + `kws_ready=True` + 自动化测试 **`15/15 OK`** |
| **4. 2.4 寸物理屏 & NPU 离线唤醒** | `640×480` 思源黑体极简纯黑主屏（2 行 HUD + 右上唯一 `控制` 键）+ 二级哑光控制台；`am_3332_192_int8.mud` 离线唤醒词「团子」（20,888 汉字库热重载）+ ALSA 硬件音量调节 | 实机唤醒词日志得分 `0.16~0.19`，当前 `gate=0.15` 在线待机 |
| **5. 松果原生硬件传感器（零 ESP32）** | [pinecam_sensors.py](../ai_interaction_system/robot_ai/hardware/pinecam_sensors.py)：直接驱动内置 **ST LSM6DSOW 六轴 IMU**（10Hz 姿态/重力眼神/高负荷门控/急刹锁录像/熄火微振检测）+ **cw2015 电池计** + **板载警示灯** | `--esp32 native` 在线：`roll=-4.1°`, `pitch=-1.6°`, `vbat=4.17V` |
| **6. 端侧离线远距路障识别 & 语音警报（MobileNetV2）** | GX10 1,230 张 7 类数据集训练 **`hazard_edge_v1.onnx`（8.49 MB · `256×256`）** + 巡检提速至 **默认 `2s`（最快 `1s`/`0.8s`）** + **暖镜头复用** + **6 类离线中文语音警告 WAV 喇叭播报** + **切类 0 冷却报警 & 连续 2 帧畅通自动解警** + 10 张实测 `84%–99.2%` 实拍图库（`/demo-hazards`） | 7 类 **`88.59%`**（危险召回 `92.96%`），松果实测 `1.5s` 高频巡检稳定，触发即喇叭播报 |
| **6.5 端侧离线 7 类声音情绪实时感知** | 集成团队交付的 **`voice_emotion_edge_v1.onnx`（8.49 MB）+ 18 条团子语音回应 WAV + 7 类真声样本**；实现松果板载麦与 NPU 唤醒词零冲突自动让位/恢复（`pause_kws` → `arecord` → `resume_kws`），并同步进 `/debug`、`/app`、`/settings` 与一键退出原厂桌面按钮 | 真机实测 `angry_stress` **`95.1%`（`227ms`）** 触发敲木鱼并播报回应；板载麦实录 **`171.6ms`** 且 KWS 自动恢复；测试 **`16/16 OK`** |
| **7. 15.6fps 实时流 & 12fps 行车记录仪** | [starcone_cam_streamer.py](../ai_interaction_system/scripts/starcone_cam_streamer.py)（15 帧 AE 预热彻底修复白屏，USB/Wi-Fi 双线直收）+ [dashcam.py](../ai_interaction_system/robot_ai/brain/dashcam.py)（循环录影、急刹/路障自动锁存、在线回放、MP4 下载） | Wi-Fi 实测 **`15.6 fps`**；录影实测 `12.2 fps` + MP4 下载 `HTTP 200` |
| **8. 高德官方 MCP & 实时导航** | 接入 **高德地图官方 MCP**（15 个真实工具在线）并同步高德 Web Key 开启 **`amap_live`** 真实驾车路线 ETA 与沿途加油站 | 实测 `maps_weather` (`896ms`)、`maps_text_search` (`953ms`)、`杭州→西湖 3.5km/12min` |
| **9. 飞书官方企业机器人 & 云端 MCP 中枢** | [mcp_hub.py](../ai_interaction_system/robot_ai/brain/mcp_hub.py)：支持 Streamable HTTP (JSON+SSE) + LLM 智能选工具与结果口语浓缩 + **11 种平台通道**；已在企业组织 `飞书用户6720YK的组织` 发布 `StarCone` 应用机器人（`feishu_app` 自动续期） | 已从松果硬件实机直发消息送达 **`星果副驾测试群`**（`delivered=True`） |
| **10. 免 Key 实时天气 & 后台定时提醒** | [weather.py](../ai_interaction_system/robot_ai/brain/weather.py)（Open-Meteo 实时天气 + 恶劣气象驾驶建议）+ [fsm.py](../ai_interaction_system/robot_ai/brain/fsm.py) 后台倒计时提醒器（到点亮屏 + 推飞书） | 实机天气查询成功，自动化测试 **`14/14 OK`** |
| **11. 三端控制台全量同步** | `/debug`（专业控制台）、`/app`（车主手机伴侣页）、`/settings`（配置与模型切换）、`/director`、`/tuanzi`、`/journal` 全部同步支持端侧 `MobileNetV2` 引擎切换、原生 `LSM6DSOW` 遥测、15fps 流、记录仪与云端 MCP | 全部返回 **`HTTP 200`**，USB `10.33.59.1:8090` 与 Wi-Fi `192.168.43.23:8090` 均通 |

---

## 二、 已明确废弃 / 替代的旧方案（Deprecated）

以下方案已在开发迭代中果断砍掉或被更优方案替代，**不再推进、不再列入待办**：

| 被废弃/替代项 | 废弃原因 | 现行替代方案 |
| :--- | :--- | :--- |
| **双轴 MG90S 舵机云台** | 车载颠簸易抖动扫齿、易拉低供电重启 | 固定视角前后双功无云台紧凑机身 |
| **外接 ESP32-S3 + 面包板杜邦线传感器（MPU6050 / TCRT5000 / KY-037）** | 接线易松动/虚接，增加故障点与体积 | 松果 CAM 原生自带 **`LSM6DSOW` 六轴 IMU + `cw2015` 电池计 + 板载警示灯**（`--esp32 native`） |
| **车端实时依赖 8B 大模型 / GX10 超算** | 无法随车部署，断网即失效且延迟高（~2.6s） | GX10 仅作研发端训练工作站；车端部署 **`8.49MB MobileNetV2`（~302ms 离线运行）** |
| **飞书豆包/个人版空间机器人 & 个人号 `user_access_token`** | 飞书官方策略拦截返回 `code: 21001`，且个人身份发消息权限已下线 | 飞书企业/团队组织 **`feishu_app`** 官方自建应用机器人（永不过期） |
| **USB-ADB 有线直控手机** | 用户明确取消线控方案，优先无线云端与合规体验 | 云端 MCP 生态网关 + 飞书机器人 + `/app` 手机页 `sms:`/高德/美团一键拉起 |
| **个人微信外挂协议** | 封号风险极高 | 可选合规 `Server酱` / `PushPlus` 或 `/app` 一键复制文案 |

---

## 三、 真正尚未完成的赛前最后收口项（Real Todo）

| 优先级 | 待收口任务 | 具体动作 |
| :---: | :--- | :--- |
| **P0** | **真实环境语音唤醒与 5 条核心指令回归** | 实机喊「团子」测试回声防自打断与阈值甜点（当前 `gate=0.15`），依次口测：换灭霸 / 敲木鱼 / 查杭州天气 / 导航去西湖 / 报平安发飞书 |
| **P0** | **多类路障实拍照片端到端报警彩排** | 用手机打开滑坡、倒树、落石、施工、动物穿行、深积水图片对准松果背面镜头，验收 `MobileNetV2` 识别 → 屏幕 `OBSTACLE` 锁定 → 板载警示灯频闪 → 行车记录仪自动锁存 |
| **P1** | **外壳适配（若装壳）与 30 分钟连续烤机** | 目前仓内尚无外壳 CAD/实体装配文件；实机裸板或装壳后做 30 分钟连续满载（录影 + 语音 + 端侧推理）稳定性烤机 |
| **P1** | **PPT 制作、演示彩排与一镜到底保底视频** | 目前仓内尚无 PPT 与演示视频；按 V3.0 实测功能与 `ik76` 的产品/BOM/专利及 `MobileNetV2` 实测数据整理展示材料并录制真机保底视频 |
| **P2（可选）** | **扩展更多外部 MCP 平台账号** | 按需在 `/debug → Muse 手机联动` 一键接入 Notion / Zapier / n8n / Home Assistant 等其他标准 MCP Server |
