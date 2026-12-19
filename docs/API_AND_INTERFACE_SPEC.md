# StarCone 星果 · 全量 API、工具与外部联动接口规范 (V2.1)

> 本文档覆盖 **HTTP REST API（`:8080` 核心网关 / `:8090` 同源反代）**、**O5 Harness 8 个自定义 HTTP 工具**、**ESP32-S3 串口 JSON Lines V2 协议**、**NPU 唤醒词协议** 以及 **高德导航 / Muse 手机真机联动 / 华硕 GX10 接入规范**，供全体成员与手机端/后续开发者直接查阅对接。

---

## 一、 服务端口与同源访问规则

| 服务 | 端口 | 职责 | 说明 |
| :--- | :--- | :--- | :--- |
| **StarCone Brain Gateway** (`server.py`) | `8080` | 全部业务 API、O5 工具回调、OpenAI 透明代理、ESP32 桥接 | 板端本机 `127.0.0.1:8080` 供 O5 与 2.4 寸屏直连 |
| **StarCone Web UI & Proxy** (`ui_server.py`) | `8090` | 6 个 Web 页面 + `/assets/skins/*` + 全量同源反代 `/api/v1/*`、`/v1/*` | 手机/电脑访问 `http://<松果IP>:8090/debug` 零跨域 |

### Web 页面路由表（端口 `8090`）
| 路由 | 页面名称 | 适用端 |
| :--- | :--- | :--- |
| `/app`、`/mobile` | **车主手机伴侣主控页（普通用户首选）**（4 大一键场景模式 + 实时 Muse 手机消息接收桥 + 后置真镜头实拍预览与巡检 + 音量/下车清单） | 手机主用 |
| `/debug`、`/console` | **专业一体化调试台** | 电脑左侧栏 / 手机底部 5 标签自适应 |
| `/tuanzi` | **四皮肤动态大屏**（`济宁下小雨` & `晴天` 表情动作包实时同步） | 展台大屏 / 电脑 / iPad |
| `/settings` | **完整配置中心**（唤醒词 / 下车清单 / Webhook / 多模型商） | 手机 / 电脑 |
| `/face` | **纯享拟人眼神副驾屏** | 备用全屏展示 |
| `/director` | **导演快速遥控台** | 路演台下保底操控 |
| `/journal` | **今日出行情绪与路障旅拍手账** | 手机 / 电脑复盘 |

---

## 二、 全量 HTTP REST API 参考

> 所有路径均可直接请求 `http://<松果IP>:8090<path>`（或 `8080`），请求与响应均为 `application/json; charset=utf-8`。

### 2.1 全局状态与核心交互
| 方法与路径 | 请求体示例 | 说明 |
| :--- | :--- | :--- |
| `GET /health`、`GET /api/v1/state` | — | 返回完整快照：`ui_state`、`sensor`、`muse`、`reminders`、`wake_words`、`navigation`、`active_hazard`、`last_esp32_frame`、`smoothness_score` |
| `POST /api/v1/interact/wake` | `{"trigger":"wake_word:团子","synthesize_audio":false}` | 触发唤醒态并记录事件 |
| `POST /api/v1/interact/text` | `{"text":"导航去杭州","synthesize_audio":false}` | 统一自然语言交互主入口（自动串联 Muse 确认 → 皮肤/木鱼 → 路障 → 熄火 → 遗忘物抽取 → Muse 起草 → 导航 → 视觉 → L0 快反 → 多模型商） |
| `POST /api/v1/interact/voice` | `{"audio_base64":"...","fallback_text":""}` | 上传 16kHz WAV 执行 ASR + 交互 |
| `POST /api/v1/interact/vision` | `{"prompt":"看看车头前面有什么","save_snapshot":true}` | 后置摄像头抓拍并走 VLM 视觉问答 |
| `POST /api/v1/interact/playback_done` | `{}` | 播报完成回调，通知状态机回落（木鱼模式下自动保持 `moku`） |
| `GET /api/v1/audio/latest?since_id=0` | — | 轮询最新合成音频事件 |
| `GET /api/v1/snapshots/<filename>` | — | 读取后置镜头抓拍落盘的 JPEG 路况/风景照片 |

### 2.2 四皮肤表情、木鱼与防困控制
| 方法与路径 | 请求体示例 | 说明 |
| :--- | :--- | :--- |
| `POST /api/v1/skin` | `{"skin":"thanos","synthesize_audio":false}` | 切换皮肤：`tuanzi` / `thanos` / `naiwa` / `taffy` |
| `POST /api/v1/moku` | `{"synthesize_audio":false}` | 进入持久敲木鱼模式并累加 `moku_count += 1` |
| `POST /api/v1/moku/exit` | `{"synthesize_audio":false}` | 退出敲木鱼模式，恢复常规待机 |
| `POST /api/v1/drowsy` | `{"synthesize_audio":false}` | 触发长途防困醒醒表情与冰蓝闪烁提神灯 |

### 2.3 自定义语音唤醒词与板端硬件音量（V2.1 新增）
| 方法与路径 | 请求体示例 | 说明 |
| :--- | :--- | :--- |
| `GET /api/v1/wake_words` | — | 获取当前唤醒词配置、自动编译后的 NPU 拼音表（`compiled`）、预设词与实时运行状态（`standby/connecting/listening/tap_standby/always_on`） |
| `POST /api/v1/wake_words` | `{"action":"add","word":"灭霸,塔菲"}` | 支持 `action`: `add` / `remove` / `toggle` / `reset_default`，以及直接更新 `mode`（`wake_word`/`tap_talk`/`always_on`）、`threshold`（`0.10~0.80`）、`session_timeout_sec`（`10~90`）、`mic_sens`（`near`/`mid`/`far`）。每次变更 `version++`，板端 NPU 在 0.5s 内自动热重载 |
| `POST /api/v1/wake_words/action` | `{"action":"wake"}` | 触屏/网页手动指令：`wake`（立即唤醒 O5 语音）/ `sleep`（结束对话回待机）/ `reconnect`（重启语音调度） |
| `POST /api/v1/wake_words/runtime` | `{"wake_status":"listening","kws_ready":false,"listening_until_ts":1734600000}` | 供 `starcone_voice_manager.py` 回写板端实时状态 |
| `GET /api/v1/hardware/volume` | — | 读取当前松果板端扬声器音量百分比（`0~100`） |
| `POST /api/v1/hardware/volume` | `{"volume":80}` | 实时调整松果 ALSA `TX LEFT/RIGHT DIG GAIN`（`0~42`）与 `DAC MUTE`，零重启秒生效 |

### 2.4 远距路障、Muse 助理、下车防遗忘、导航与传感
| 方法与路径 | 请求体示例 | 说明 |
| :--- | :--- | :--- |
| `POST /api/v1/hazard/scan` | `{"simulated_hazard":"landslide","synthesize_audio":false}` | 触发远距路障扫描；不传 `simulated_hazard` 时走松果后置真镜头子进程主线程抓拍 + ROI 裁剪 + VLM 推理；类别：`landslide` / `fallen_tree` / `rockfall` / `flooded_road` / `road_work` / `animal_crossing` |
| `GET/POST /api/v1/hazard/patrol` | `{"enabled":true,"interval_sec":8}` | 读写后置真镜头定时前路巡检状态（道路畅通时静默覆写 `latest_road.jpg` 不膨胀闪存，发现危险瞬间锁屏爆闪告警） |
| `GET /api/v1/camera/preview` | — | 即时调用后置真镜头抓拍一帧 `image/jpeg` 前视画面 |
| `GET /api/v1/modes`、`POST /api/v1/mode` | `{"mode":"highway_guard"}` | 查询/切换 4 大一键驾驶场景模式：`highway_guard`（长途护航）/ `traffic_relax`（堵车解压）/ `demo_booth`（展厅演示）/ `night_care`（夜间护眼） |
| `POST /api/v1/hazard/clear` | `{}` | 手动解除当前最高优先级路障警报锁定 |
| `GET /api/v1/muse` | — | 获取当前驾驶负荷（`low`/`high`）、已连云端 MCP/机器人数量、待授权任务与历史执行记录 |
| `POST /api/v1/muse/approve` | `{"method":"screen_tap","synthesize_audio":false}` | 授权执行当前待确认的 Muse 任务（同步触发匹配的云端 MCP `tools/call` + 多平台机器人账号真实推送，并将订座/待办/取餐码并入下车清单） |
| `POST /api/v1/muse/cancel` | `{"synthesize_audio":false}` | 取消当前待确认 Muse 任务 |
| `GET /api/v1/mcp/state` | — | 获取已接入的所有云端 MCP Server（含动态发现的 `tools` 列表）、多平台机器人账号（脱敏）、生态一键模板与最近云端执行日志 |
| `POST /api/v1/mcp/servers` | `{"name":"高德 MCP","url":"https://mcp.amap.com/mcp?key=...","auto_discover":true}` | 新增/更新标准 Streamable HTTP MCP Server（支持 JSON 与 SSE 响应），并自动执行 `initialize` + `tools/list` 发现工具 |
| `POST /api/v1/mcp/servers/test`、`.../delete` | `{"id":"mcp_xxx"}` | 重新握手发现工具或删除指定 MCP Server |
| `POST /api/v1/mcp/call` | `{"server_id":"mcp_xxx","tool_name":"...","arguments":{},"direct":true}` | 直接调用任意已发现的云端 MCP 工具（`direct=false` 时进入驾驶负荷门控待挥手授权队列） |
| `POST /api/v1/mcp/channels` | `{"platform":"feishu","name":"家庭群","url":"https://...","secret":"","tags":"family"}` | 新增/更新多平台真实机器人账号（支持 `feishu`/`wecom`/`dingtalk`/`serverchan`/`pushplus`/`bark`/`telegram`/`discord`/`slack`/`home_assistant`/`generic`） |
| `POST /api/v1/mcp/channels/test`、`.../delete` | `{"id":"bot_xxx"}` | 向指定机器人账号立即发送真实连通性测试消息或删除账号 |
| `GET /api/v1/reminders` | — | 获取默认常带物品、本次临时物品、驻车待办与播报风格 |
| `POST /api/v1/reminders` | `{"action":"add_temp","name":"合同","location":"后备箱"}` | 支持 `update_permanent` / `add_temp` / `add_todo` / `toggle_todo` / `delete` |
| `POST /api/v1/parking/engine_off` | `{"trigger":"acc_drop","synthesize_audio":false}` | 触发熄火下车防遗忘播报并清空一次性临时项 |
| `POST /api/v1/nav/route` | `{"destination":"杭州"}` | 规划路线并返回里程、时长、ETA 与路况（高德 API 实连或内置兜底） |
| `POST /api/v1/sensor/event` | `{"type":"event","event":"wave","data":{"distance_mm":95}}` | 注入 ESP32 遥测或事件（`touch` / `proximity` / `wave` / `hard_brake` / `rough_bump` / `engine_off`） |
| `GET/POST /api/v1/settings` | `{"active_provider":"pinecone_builtin","navigation":{"amap_key":"..."}}` | 读写账号、多模型商、高德 Key 与 Muse Webhook（持久化到 `config/runtime_profile.json`，不提交 Git） |
| `POST /api/v1/settings/test` | `{"provider_id":"pinecone_builtin"}` | 测试指定模型商 API 连通性 |
| `GET /api/v1/journal`、`POST /api/v1/journal/summarize` | `{}` | 获取行车手账或触发大模型/GX10 复盘总结 |
| `POST /v1/chat/completions` | OpenAI 标准格式 | 透明多模型商代理（供 O5 Harness `background` 委派直接热切模型商） |

---

## 三、 O5 Harness 8 个自定义 HTTP 工具契约

配置由 [setup_pineacam_o5.py](../ai_interaction_system/scripts/setup_pineacam_o5.py) 自动写入 `/root/o5_config.json` 的 `tools.custom.http`，前缀为 `http://127.0.0.1:8080/api/v1/harness/tool/`：

| 工具名 | 触发场景 | 关键参数 | 联动行为 |
| :--- | :--- | :--- | :--- |
| `report_distant_hazard` | 前视画面发现滑坡/倒树/落石/深积水 | `hazard`, `detail` | 触发最高优先级 `OBSTACLE` 锁定 + ESP32 红黄爆闪 + 写入手账 |
| `control_cabin_light` | 语音调氛围灯颜色/模式/亮度 | `mode`, `color`, `brightness` | 编译限幅 `<=85` 下发 ESP32 WS2812 |
| `record_offcar_item` | 随口说某物放后备箱/记待办 | `item`, `location`, `is_todo` | 存入下车防遗忘临时清单或驻车待办 |
| `trigger_engine_off_reminder` | 熄火/下车问别忘带什么 | 无 | 点亮提醒黄灯并返回完整防遗忘播报清单 |
| `muse_personal_task` | 发消息 / 订餐厅 / 点外卖 | `tool`, `recipient`, `content`, `cuisine`, `party_size`, `item` | 走 `MPU6050` 驾驶负荷门控，高负荷暂缓、低负荷等待授权 |
| `muse_confirm_or_cancel` | 口头确认或取消刚才的 Muse 任务 | `action` (`approve`/`cancel`) | 执行 Webhook 推送并写入取餐/订座码 |
| `check_vehicle_and_nav` | 查路线 ETA / 沿途加油站 / 驾驶平稳度 | `destination`, `query_fuel` | 调高德 API 或读取行车平稳度与驾驶负荷 |
| `switch_skin_or_fun_mode` | 换四套皮肤 / 敲木鱼 / 退木鱼 / 防困 | `skin`, `mode` (`moku`/`normal`/`drowsy`) | 支持同时传 `skin` + `mode`，实时刷新 2.4 寸屏与 `/tuanzi` |

---

## 四、 ESP32-S3 串口通信协议（JSON Lines `v=2`，`115200 8N1`）

### 下行帧（松果 CAM → ESP32-S3）
```json
{"v":2,"seq":12,"type":"cmd","state":"ALERT","emotion":"alert","face_cmd":"OBSTACLE","skin":"thanos","light":{"mode":"alert_hazard","rgb":[255,30,0],"brightness":85,"period_ms":220},"buzzer":"hazard"}
```
- `face_cmd`（对齐 `济宁下小雨` & `晴天` 7态表情动作表）：`IDLE` / `THINK` / `HAPPY` / `TOUCHED` / `MOKU` / `OBSTACLE` / `DROWSY`
- `light.mode`：`off` / `solid` / `breathe` / `blink` / `rainbow` / `speaking` / `alert_brake` / `alert_hazard`
- `buzzer`：`null` / `wake` / `snap` / `remind` / `alert` / `hazard` / `moku`

### 上行帧（ESP32-S3 → 松果 CAM）
```json
{"v":2,"ack":12,"type":"ack","ok":true}
{"v":2,"type":"telemetry","data":{"distance_mm":650,"roll":18.5,"pitch":1.2,"accel_x":-0.12,"accel_y":0.38,"accel_z":1.02,"vbat":5.0,"acc_power":true}}
{"v":2,"type":"event","event":"wave","data":{"distance_mm":95}}
{"v":2,"type":"event","event":"touch","data":{"pressed":true}}
{"v":2,"type":"event","event":"proximity","data":{"distance_mm":260}}
{"v":2,"type":"event","event":"hard_brake","data":{"accel_x":-0.85,"roll":2.1}}
{"v":2,"type":"event","event":"rough_bump","data":{"roll":38.0,"shake":true}}
{"v":2,"type":"event","event":"sound_impact","data":{"source":"ky037_mpu_fusion"}}
{"v":2,"type":"event","event":"knock_clap","data":{"source":"ky037"}}
{"v":2,"type":"event","event":"engine_off","data":{"reason":"imu_engine_vibration_stop"}}
```
- **新增 V2.2 硬件事件说明**：
  - `sound_impact`（`MPU6500` 冲击 + `KY-037` 巨响在 600ms 内双模融合命中）：立刻触发最高优先级 `OBSTACLE` 红黄爆闪、留存前视抓拍并进入高负荷锁；
  - `knock_clap`（`KY-037` 单独拍手/敲台面）：安全态下直接触发 `trigger_moku()`（功德 +1），活跃路障警报期间自动让位不覆盖；
  - `engine_off`（支持 `acc_power_drop` 或 `MPU6500` 发动机怠速微震动归零 5 秒自动上报 `imu_engine_vibration_stop`）：自动播报下车防遗忘物品与待办清单。

---

## 五、 外部服务与手机联动接入方式

### 1. 高德地图 Web 服务 API（真实导航 ETA 与加油站/服务区）
- 申请地址：高德开放平台控制台 → 创建应用 → 添加 **Web 服务** Key。
- 填入位置：`/debug → Muse 手机联动 → 高德地图 Web Key`（或 `/settings`），保存即时生效。
- 后端调用接口（[navigation.py](../ai_interaction_system/robot_ai/brain/navigation.py)）：
  - 地理编码：`https://restapi.amap.com/v3/geocode/geo`
  - 驾车路径规划：`https://restapi.amap.com/v3/direction/driving`
  - 沿途 POI 检索：`https://restapi.amap.com/v3/place/text`

### 2. 类 Muse 手机真机联动（零原生 App 3 种接法）
- **Bark（iPhone 极速推荐）**：装 App 复制 `https://api.day.app/<你的Key>/` 填入 Webhook URL → 车端授权后后端自动 `POST` 标题与正文，iPhone 0.5 秒响铃推送。
- **飞书 / 企微 / 钉钉群机器人**：填入机器人 Webhook URL → 后端自动按对应 JSON 卡片格式发送真实消息到团队/家人手机群。
- **安卓 MacroDroid 全自动执行**：在安卓端新建 Webhook Trigger 自动化（动作设为发短信/拉起高德/语音播报）→ 把 MacroDroid URL 填进 Webhook 栏，即可实现车端挥手、手机真发短信/导航。
- **手机浏览器协议桥**：手机打开 `http://<松果IP>:8090/debug` → **Muse** 页，车端授权后自动拼好 `sms:?body=...`、`https://uri.amap.com/search?keyword=...`、美团外卖跳转入口。

### 3. 松果板端外设与防冲突铁律（开发者交接必读）
1. **严禁修改 `/maixapp/modelbest/`**：该目录由官方 OTA 管理；用户配置仅写 `/root/o5_config.json`，防演示中途被 OTA 升级可写 PID 到 `/maixapp/modelbest/run/busy`。
2. **麦克风独占接力**：`starcone_kws_worker.py`（NPU 离线唤醒）与 `o5-harness-rs` 绝不可同时打开 `hw:0,0`，必须统一由 `starcone_voice_manager.py` 调度（终止子进程释放 ALSA 句柄后再启动 O5）。
3. **显示与摄像头 AX_POOL 顺序**：启动原生 `display.Display(640, 480)` 前必须先 `systemctl stop launcher.service` 且清理 `launcher_daemon` / `launcher`，否则报 `VO init failed (0x80038a80)`；单次后置摄像头抓拍后务必立即 `cam.close()` 再发网络请求，防止 `AX_POOL` 内存耗尽重启。
