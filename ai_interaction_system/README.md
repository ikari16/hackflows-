# 星果 (StarCone) · AI 交互子系统开发与板端运维手册

> 负责成员：`ik76`（成员4 · AI 交互与端云协同）
> 完整全量 API 契约见 [`../docs/API_AND_INTERFACE_SPEC.md`](../docs/API_AND_INTERFACE_SPEC.md)，项目现状与待收口清单见 [`../docs/PROJECT_STATUS_AND_ROADMAP.md`](../docs/PROJECT_STATUS_AND_ROADMAP.md)。

---

## 一、 代码模块职责速览

| 目录 / 文件 | 核心职责 |
| :--- | :--- |
| `robot_ai/brain/fsm.py` | 核心状态机（单调时钟、四皮肤、持久木鱼、路障高优锁、Muse 门控、下车防遗忘、导航、手账） |
| `robot_ai/brain/server.py` | 零依赖多线程 HTTP 网关（`:8080`，含 24+ REST API、O5 工具回调、硬件音量控制、OpenAI 代理） |
| `robot_ai/brain/llm_providers.py` | 多模型商热切换引擎（松果 MAP 优先 / GX10 / 通义 / DeepSeek / 豆包 / 智谱 / 离线兜底） |
| `robot_ai/brain/hazard_detector.py` | 远距非标路障检测器（道路远景 ROI 裁剪 + VLM 提示词 + 6 类路障预警） |
| `robot_ai/brain/muse_agent.py` | 类 Muse 代理（发消息 / 订餐厅 / 点外卖）+ `MPU6050` 驾驶负荷门控 + Webhook 推送器 |
| `robot_ai/brain/navigation.py` | 高德 Web API 路线 ETA + 加油站/服务区 POI 检索（无 Key 内置兜底） |
| `robot_ai/brain/reminders.py` | 下车防遗忘清单（常带项可编辑 + 对话隐式抽词 + 驻车待办） |
| `robot_ai/pinecone/wake_words.py` | 自定义中文语音唤醒词管理 + 板端 20,888 汉字转 NPU 拼音编译 + 版本热更新 |
| `robot_ai/pinecone/harness_bridge.py` | O5 Harness 8 个自定义 HTTP 工具声明与分发逻辑 + `/v1/chat/completions` 代理 |
| `robot_ai/pinecone/debug_hub_html.py` | 哑光工业风集成控制台（`/debug` & `/console`，桌面左侧栏 + 手机底部 5 标签 + Muse 手机桥） |
| `robot_ai/pinecone/ui_server.py` | 7 页同源反代 Web UI 服务（`:8090`，含 `/app` & `/debug`）+ `济宁下小雨` & `晴天` 四皮肤表情动作资源 `/assets/skins/*` |
| `scripts/pineacam_face_display.py` | 松果 2.4 寸 `640×480` 思源黑体中文极简主屏（两行数据 + 单一控制入口）与二级控制台 |
| `scripts/starcone_kws_worker.py` | AX630C NPU 7.2MB 离线拼音唤醒词子进程（默认「团子」） |
| `scripts/starcone_voice_manager.py` | 唤醒词 ↔ O5 实时语音单进程独占调度器 + 叮咚/休眠提示音 |
| `scripts/setup_pineacam_o5.py` | 基于官方 `1.1.12` 模板生成 `/root/o5_config.json` |
| `scripts/run_tuanzi_on_board.sh` | 松果 CAM 一键启动全套服务脚本 |
| `scripts/restore_launcher.sh` | 松果 CAM 一键退回原厂桌面脚本 |
| `scripts/deploy_to_pineacam.sh` | Mac 一键打包上传代码到松果 CAM（自动绕开 SSH 公钥探测限制） |

---

## 二、 常用开发与运维命令

### 1. 本地测试与仿真（Mac / Windows / Linux）
```bash
cd ai_interaction_system
python3 tests/test_end_to_end.py        # 10/10 全链路自动化测试（约 2 秒）
python3 scripts/start_all_local.py      # 启动本地仿真（访问 http://127.0.0.1:8090/debug）
```

### 2. 松果 CAM 真机部署与启动（当前板端 Wi-Fi：`192.168.43.23`，密码 `sipeed`）
```bash
# Mac 端同步代码到板端 /root/starcone
bash scripts/deploy_to_pineacam.sh 192.168.43.23

# 板端一键启动全部 4 个核心进程（网关 + 2.4寸屏 + 语音调度 + NPU 唤醒）
ssh root@192.168.43.23 "bash /root/starcone/scripts/run_tuanzi_on_board.sh"

# 板端一键退回松果原厂桌面（方便切 Wi-Fi 或扫码绑定）
ssh root@192.168.43.23 "bash /root/starcone/scripts/restore_launcher.sh"
```

### 3. 明天接入真实 ESP32-S3 串口
修改 `scripts/run_tuanzi_on_board.sh` 中启动 `start_car_node.py` 的参数：
```bash
--esp32 serial --serial-port /dev/ttyUSB0
```

### 4. 板端快速排障命令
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
