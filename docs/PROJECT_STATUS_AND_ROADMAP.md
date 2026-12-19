# StarCone 星果 · 项目现状全盘梳理与下一步落地路线图

> **更新日期**：2026-12-19 | **维护人**：`ik76`（成员4 · AI 交互系统、产品差异化构想、BOM 与专利布局）
> **文档目标**：把到目前为止做过的所有代码、实机验证结果、尚未真正落地的差距、以及接下来按优先级一步步怎么推进，彻底理清楚，告别开发节奏混乱。

---

## 一、 截至目前 `ik76` 已完成的所有核心产出清单

### 1. 车端 AI 大脑与多模块业务引擎（`ai_interaction_system/robot_ai/brain/`）
- [fsm.py](../ai_interaction_system/robot_ai/brain/fsm.py)：全局状态机与单调时钟（`time.monotonic()` 防板端 NTP 跳变误休眠），完整串联四皮肤、持久敲木鱼、长途防困、路障最高优先级锁定、隐式下车物品抽词、Muse 驾驶负荷门控、导航与手账。
- [server.py](../ai_interaction_system/robot_ai/brain/server.py)：零第三方依赖多线程 HTTP 网关（`:8080`），提供 24+ 个 REST 接口、8 个 O5 自定义工具回调、`/v1/chat/completions` 多模型商透明代理及松果 ALSA 硬件音量实时接口。
- [llm_providers.py](../ai_interaction_system/robot_ai/brain/llm_providers.py)：多模型商热切换路由（默认松果 MAP `https://api.modelbest.cn/v1` + `MiniCPM5-2B` / `MiniCPM-V-4.7-35B-A3B` 优先，支持华硕 GX10、通义千问、DeepSeek、豆包、智谱、自定义 OpenAI API 及纯离线兜底）。
- [hazard_detector.py](../ai_interaction_system/robot_ai/brain/hazard_detector.py)：远距非标路障检测器（道路远景 ROI 裁剪 + VLM 提示词 + 滑坡/倒树/落石/深积水/施工/动物 6 类预警）。
- [muse_agent.py](../ai_interaction_system/robot_ai/brain/muse_agent.py)：类 Muse 个人助理（发消息 / 订餐厅 / 点外卖）+ `MPU6050` 驾驶负荷实时门控（高负荷自动暂缓，平稳后提示挥手授权）+ 飞书/企微/钉钉/Bark Webhook 发送器。
- [navigation.py](../ai_interaction_system/robot_ai/brain/navigation.py)：高德地图 Web API 驾车路线 ETA + 沿途加油站/服务区 POI 检索（无 Key 时自动降级内置路网估算）。
- [reminders.py](../ai_interaction_system/robot_ai/brain/reminders.py)：下车防遗忘物品清单（固定常带项可编辑 + 对话隐式抽词自动记录后备箱/后排临时物品 + 驻车待办 + 订餐取餐码，熄火一次性播报并清临时项）。
- [journal.py](../ai_interaction_system/robot_ai/brain/journal.py)：行车事件流水、驾驶平稳度评分、后置抓拍留档与 GX10 复盘摘要。

### 2. 松果 CAM 真机运行链路（已实测稳定运行于 `192.168.43.23`）
- **OTA 升级与 MAP 绑定**：松果 `modelbest-suite` 已升级至 `1.1.12`（官方 `o5-harness-rs`）并完成扫码绑定。
- **板端 NPU 离线自定义唤醒词（核心突破）**：
  - [wake_words.py](../ai_interaction_system/robot_ai/pinecone/wake_words.py)：自动加载板端 `/root/models/melotts/melotts-lexicon.txt`（20,888 个汉字），把任意用户自定义中文词实时编译成 `nn.Speech` 拼音串，默认 **「团子 / 小团子 / 你好团子」**。
  - [starcone_kws_worker.py](../ai_interaction_system/scripts/starcone_kws_worker.py)：使用 7.2MB 轻量 NPU 模型 `am_3332_192_int8.mud` 离线监听唤醒词（仅占 ~38MB 内存，旁人闲聊 0 误触发、0 云端消耗）。
  - [starcone_voice_manager.py](../ai_interaction_system/scripts/starcone_voice_manager.py)：单进程独占管理麦克风生命周期（NPU 唤醒词命中 → 叮咚提示音 → 释放 `hw:0,0` → 拉起 `o5-harness-rs --headless --mode audio` 实时对话 → 说话自动续期 → 超时/手动结束 → 休眠音 → 无缝回 NPU 待机）。
- **2.4 寸物理屏极简主界面 + 二级控制台**：
  - [pineacam_face_display.py](../ai_interaction_system/scripts/pineacam_face_display.py)：加载原生思源黑体中文；一级主屏为纯黑 OLED 画布 + 中央大表情 + 左上呼吸状态点 + 右上唯一 `控制` 入口 + 底部两行极简数据 HUD；二级窗口提供哑光黑曜石 3 页签控制（语音音量 / 车载功能 / 形象系统）。
- **O5 Harness 8 工具桥接与配置生成**：
  - [harness_bridge.py](../ai_interaction_system/robot_ai/pinecone/harness_bridge.py) & [setup_pineacam_o5.py](../ai_interaction_system/scripts/setup_pineacam_o5.py)：注入 8 个车载自定义工具 + 播报防自打断门控（`micGateWhilePlaying` / `residualEchoGuard` / `nearAgc: false`）。

### 3. 多端 Web 控制台与表情动作视觉交付集成
- [debug_hub_html.py](../ai_interaction_system/robot_ai/pinecone/debug_hub_html.py)（`/debug`）：哑光工业风集成控制台（电脑左侧栏 + 手机底部 5 标签），集成实机画面监视器、实时硬件音量滑条、自定义唤醒词热重载、Muse 手机真机执行桥、车载场景演练与结构化事件日志。
- [ui_server.py](../ai_interaction_system/robot_ai/pinecone/ui_server.py)：同源反代 7 页 Web UI（`/app`、`/debug`、`/tuanzi`、`/face`、`/settings`、`/director`、`/journal`）及 `/assets/skins/*` 静态资源。
- **四皮肤表情动作交付包集成（`济宁下小雨` & `晴天`）**：46 张 `240×320` PNG 精灵图 + 动作交互 `tuanzi_face.html`（已注入 350ms 实时状态同步脚本）。

### 4. ESP32-S3 协议、GX10 微调模板与自动化测试
- [schemas.py](../ai_interaction_system/robot_ai/protocol/schemas.py) & [esp32s3_protocol_demo.ino](../ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino)：V2 无云台 JSON Lines 协议（含 `face_cmd` 7 态、`skin`、`light`、`buzzer`、`telemetry`、`event`）。
- [training/](../ai_interaction_system/training/README.md)：华硕 GX10 远距路障 `MiniCPM-V` LoRA 微调数据脚本与样例。
- [test_end_to_end.py](../ai_interaction_system/tests/test_end_to_end.py)：11 项全链路单元与端到端自动化测试（`11/11 OK`，约 2.6 秒完成）。
- [mobile_app_html.py](../ai_interaction_system/robot_ai/pinecone/mobile_app_html.py)（`/app`）：车主手机伴侣页，内置 4 大一键场景模式、实时 Muse 手机消息接收桥（授权即叮咚提示 + `sms:` / 一键复制发微信 / 高德 / 美团 + Webhook）与后置实拍画面预览。
- [install_pineacam_app.sh](../ai_interaction_system/scripts/install_pineacam_app.sh)：已实机注册松果原厂桌面应用图标 `/maixapp/apps/starcone_copilot/`（「星果副驾」`128x128` 图标），脱离电脑 SSH 一键点开启动。

### 5. 产品差异化构想、低成本 BOM 与 3+1 专利护城河（`ik76` 主导完成）
- [PRODUCT_STRATEGY_AND_PATENTS.md](./PRODUCT_STRATEGY_AND_PATENTS.md)：完成 2025–2026 在售竞品对标（极氪 EVA / CAMI o2 / 70迈 / Meta Muse / 便携智慧屏）、“燃油车 AI 行动副驾”无云台差异化产品定型、¥150~¥220 量产 BOM 与 ¥399~¥499 零售价测算，以及 **3 项核心发明专利 + 1 项实用新型专利**保护布局。

---

## 二、 诚实的“未完全落地”差距清单（为什么觉得乱？）

到目前为止，**框架、硬件主屏、NPU 唤醒、Web 控制台、8 工具协议全都搭齐并跑通了**，但有 **5 个具体业务环节还没有完成“真外部数据 / 真硬件闭环”**，这就是感觉项目还没彻底落地的根源：

1. **导航接口尚未填写真实高德 Key**：代码已对接高德 Web API，但目前 `amap_key` 为空，跑的是内置城市路网估算兜底。
2. **类 Muse 手机联动尚未绑定一台真手机**：后端 Webhook 和 `/debug` 里的 `sms:/高德/美团` 协议桥已经写好，但还没在团队手机上配通 **Bark / 飞书机器人 / 安卓 MacroDroid** 跑一次端到端真机弹窗演示。
3. **远距路障预警的「真实触发机制」还没挂到待机巡检上**：
   - 现状：为了消除旁人闲聊误触发，现在待机态走的是「NPU 唤醒词 (`starcone_kws_worker.py`) + 唤醒后 `--mode audio`」，此时后置摄像头虽然空闲，但**没有后台自动/半自动巡检线程去定时拍前路并识别滑坡/倒树**！
   - 解决思路非常清晰：因为 NPU 待机与 `--mode audio` **完全不占用摄像头**，我们可以直接利用松果后置摄像头，增加一个可控的**「前路路障实拍巡检开关」（支持手动一键真拍识别 + 低频定时扫描，调用 MAP `MiniCPM-V-4.7-35B-A3B` 或本地轻量视觉触发）**！
4. **语音唤醒与口语指令尚未在真实嘈杂环境下完成回归调优**：需要拿真实人声实测 5 组核心语音指令（喊「团子」→ 换灭霸 / 敲木鱼 / 记后备箱物品 / 查加油站 / Muse 发消息），确认唤醒阈值（`0.20 / 0.30 / 0.45`）和工具调用命中率。
5. **ESP32-S3 实体硬件明天才到 + 缺少开机一键进入与普通人极简模式**：
   - 目前重启松果后会回到原厂桌面（需要 SSH 执行脚本），需要注册为松果桌面应用图标 `/maixapp/apps/starcone_copilot/`，开机点一下直接进星果！
   - `/debug` 目前兼顾了工程师调试与车主使用，可在顶部或独立路由提供一个面向普通车主的「极简车主视图」（只保留皮肤、音量、唤醒词、下车清单、Muse 开关）。

---

## 三、 下一步清晰行动路线（按 P0 → P1 → P2 逐个勾掉，绝不再同时开新坑！）

### 阶段一 · 今晚（先解决 4 个核心真落地问题，预计 2~2.5 小时）

- [ ] **Step 1（15 分钟）· 打通真导航 + 真手机 Muse 推送**
  1. 在 [高德开放平台](https://lbs.amap.com/) 申请免费「Web 服务 Key」，填入 `/debug → Muse 手机联动 → 高德地图 Web Key` 保存，实测语音/文本「导航去西湖」「查附近加油站」拿到真实公里数与真实服务区名称。
  2. 在自己手机上装 **Bark**（iOS）或拉一个 **飞书/企微群机器人**（或安卓装 **MacroDroid**），把 Webhook 填入 `/debug → Muse 手机联动`，实测一次「起草发消息 → 点松果头像授权 → 手机真响铃弹窗」。
- [x] **Step 2（代码与板端已落地，待连 GX10 微调）· 松果后置真镜头前路巡检已实机打通**（`640×480` 子进程主线程安全抓拍 + 8 秒可选巡检 + `/api/v1/camera/preview`；接下来连 GX10 完成微调或填 MAP 个人 API Key 即可上线真实滑坡/倒树视觉识别，详见 [`GX10_HAZARD_FINETUNE_GUIDE.md`](../ai_interaction_system/training/GX10_HAZARD_FINETUNE_GUIDE.md)）
- [ ] **Step 3（25 分钟）· 实机语音唤醒与 5 大指令真声回归调优**
  1. 实机喊 10 次「团子 / 你好团子」，查看 `/tmp/voice_manager.log` 里 NPU 实际得分，把默认 `threshold` 锁定在最舒服的甜点值。
  2. 唤醒后实口测 5 条核心指令（换灭霸、敲木鱼、记后备箱物品、查加油站、Muse 发消息），微调 `O5_COPILOT_TASK_PROMPT` 保证一次命中。
- [x] **Step 4（已实机完成）· 注册松果桌面一键启动图标 + 车主手机页 `/app` + 4 大一键场景模式**
  1. 已在松果板端安装 `/maixapp/apps/starcone_copilot/`（「星果副驾」图标）并刷新 `gen_app_info.py`（支持 `--autostart` 开机自启）。
  2. 已上线 `/app` 车主极简手机伴侣页与 4 大一键驾驶场景模式（长途护航 / 堵车解压 / 展厅演示 / 夜间护眼）。

### 阶段二 · 明天上午（ESP32-S3 + MPU6500 + KY-037 到货即插即用，预计 1.5 小时）

- [ ] **Step 5（45 分钟）· 与成员3 `北辰浅港` 串口首联（已预置 V2.2 通用固件）**
  1. 直接烧录已打通全部硬件的 [esp32s3_protocol_demo.ino](../ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino)：
     - **P0 必接**：`WS2812`（GPIO 6）+ `触摸`（GPIO 7）+ `MPU6050 / MPU6500(MPU6560)`（原生 I2C 8/9，自动识别 `0x68/0x70`，无需第三方库，内置「发动机微震动归零自动报熄火」）+ `VL53L0X`（共用 I2C 8/9，挥手授权/上车迎宾）；
     - **P2 选配**：`KY-037`（DO=GPIO 10，电位器拧高阈值；与 IMU 同震触发 `sound_impact` 声振双模碰撞预警，单独敲台面触发 `knock_clap` 敲木鱼；展厅若太吵直接注释 `#define ENABLE_KY037` 即可）。
  2. 将松果 `run_tuanzi_on_board.sh` 中 `--esp32 simulator` 改为 `--esp32 serial --serial-port /dev/ttyUSB0`。
  3. 逐项验收：`WS2812` 红黄路障爆闪 → `MPU6500` 倾斜进高负荷暂缓 Muse + 静置熄火自动报清单 → `VL53L0X` 挥手免视授权发真消息 → 触摸摸头 →（可选）`KY-037` 敲台面敲木鱼 & 声振碰撞。
- [ ] **Step 6（30 分钟）· 与成员2 `晴天` 整机装壳与供电稳定性测试**
  1. 确认背面后置镜头开孔无遮挡、正面双麦/喇叭不闷声、顶部触摸与前面 VL53L0X 窗口无遮挡、5V/2A 供电满载不掉压重启。

## 四、 V3.0 三会话合并总成果里程碑（2026-12-19 23:25 验收）

> **当前形态**：**单台松果 CAM 零外接 ESP32、零超算依赖、断网也能独立完成离线路障预警 + 六轴姿态感知 + 行车记录仪 + 语音交互；联网后直连高德官方 MCP、高德实时导航、飞书企业机器人与实时天气！**

### 已实机验收闭环（全部跑在 `10.33.59.1` / `192.168.43.23`）
- [x] **视觉模型端侧化（来自会话 `ef47243b`）**：完成 1,230 张 7 类远距非标路障数据集训练，导出 **`MobileNetV2 (256×256 · 8.49MB)`** 刷入松果本机；实测纯推理 **`~302ms`**（`pinecam_local:mobilenet_v2`），7 类准确率 **`88.59%`**（同基准 `90.14%`）、危险召回 **`92.96%`**、误报率仅 **`4.76%`**，内存增量仅 **`~30MB`**。
- [x] **原生硬件传感器一体驱动（来自会话 `2e9914be`）**：弃用外接 ESP32 + 杜邦线，直接驱动松果内置 **ST LSM6DSOW 六轴 IMU**（10Hz 姿态/重力眼神/高负荷门控/急刹锁录像/熄火微振检测）、**cw2015 电池计**（`4.17V` 实时监控+拔电提醒）及 **板载警示灯**（`--esp32 native`）。
- [x] **高德官方 MCP & 实时导航打通（当前会话）**：接入 **高德地图官方 MCP**（15 个真实工具在线，实测天气/加油站 `<1s`），同步高德 Web Key 开启 **`amap_live`** 真实路线规划 ETA 与沿途加油站。
- [x] **飞书官方企业应用机器人打通（当前会话）**：在企业组织 `飞书用户6720YK的组织` 发布 `StarCone` 应用机器人（`feishu_app` 自动续期令牌），已实机从松果硬件直发消息送达 **`星果副驾测试群`**。
- [x] **15.6fps 高清实时流 & 12fps 循环行车记录仪（当前会话）**：支持 USB / Wi-Fi 双通道直收实时流（15 帧 AE 预热曝光清晰），循环录影自动保护急刹/路障锁定片段，网页支持在线回放与 MP4 下载。
- [x] **三端控制台全量同步**：`/settings`、`/debug`、`/app` 全部同步更新「端侧 `MobileNetV2` 引擎切换 + 原生 `LSM6DSOW` 姿态电量遥测 + 云端 MCP/机器人 + 行车记录仪」。
- [x] **产品差异化构想、低成本 BOM 与 3+1 专利布局**：由 **`ik76`** 主导完成；**四皮肤表情与动作交付包**：由 **`济宁下小雨` & `晴天`** 共同完成。

### 赛前最后 2 项收口
- [ ] **真声与实拍彩排**：手机打开滑坡/倒树/落石照片对准松果后置镜头实测 `MobileNetV2` 声光报警 + 记录仪锁存，并喊「团子」回归测试 5 条高频语音指令。
- [ ] **整机装壳与 30 分钟连续烤机**：确认背面后置镜头无暗角、正面麦/喇叭不闷声，录制一镜到底演示保底视频并完成 4 分钟路演联排。
