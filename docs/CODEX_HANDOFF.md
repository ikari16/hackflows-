# Codex 无缝交接手册（从 Antigravity 切换至 OpenAI Codex）

> 本文档帮你 **30 秒内** 把整个 **StarCone 星果** 项目无缝交接给 Codex，不用重新解释一遍历史背景、硬件约束和已踩过的坑。

---

## 一、 最简交接 3 步走

1. **在本地打开仓库目录**（Codex 会自动读取根目录的 [`AGENTS.md`](../AGENTS.md)）：
   ```bash
   cd /Users/fariye7/.gemini/antigravity/scratch/hackflows
   ```
2. **先跑一遍基线测试确认环境健康**：
   ```bash
   python3 ai_interaction_system/tests/test_end_to_end.py
   # 预期输出: Ran 10 tests ... OK
   ```
3. **把下面这段「首条提示词」直接复制发给 Codex**，它就能立刻接手干活：

```text
请先阅读根目录的 AGENTS.md、docs/PROJECT_STATUS_AND_ROADMAP.md、docs/API_AND_INTERFACE_SPEC.md 和 ai_interaction_system/training/GX10_HAZARD_FINETUNE_GUIDE.md。
本项目是 StarCone 星果（无云台传统燃油车 AI 行动副驾，松果 CAM MaixCAM2 + ESP32-S3 + 华硕 GX10）。
本地 E2E 测试基线是 python3 ai_interaction_system/tests/test_end_to_end.py (10/10 OK)。
不要重新引入 MG90S 舵机云台，不要修改松果板端 /maixapp/modelbest/ 目录。

我现在需要你按顺序帮我推进：
1. 我会把华硕 GX10 连到我的 Mac 上，请先帮我检查 GX10 连通性、CUDA/Python/LLaMA-Factory 环境，并协助我完成「远距离非标路障（山体滑坡、倒树、落石、深积水）」图片收集、标注、ROI 预处理和 MiniCPM-V LoRA 微调训练；
2. 训练完后帮我把微调模型部署成可被 ai_interaction_system/robot_ai/brain/hazard_detector.py 直接调用的服务（OpenAI 兼容接口）；
3. 接着帮我把松果 CAM 背面后置摄像头的「真实抓拍 + 定时/手动/语音触发」接入 hazard_detector.py，用实拍照片验证红黄爆闪与短语音预警。
```

---

## 二、 当前系统状态快照（截至 2026-12-19）

- **Git 分支**：`main`（所有已改动代码和完整文档均已提交，无敏感 Key 泄露）
- **自动化测试**：`10/10` 全部通过（`ai_interaction_system/tests/test_end_to_end.py`）
- **松果 CAM 实机状态（`192.168.43.23`，密码 `sipeed`）**：
  - `start_car_node.py --harness-companion --esp32 simulator`：在线（`:8080` API 网关 + `:8090` 6 页 Web UI）
  - `pineacam_face_display.py`：在线（2.4 寸 `640×480` 思源黑体极简主屏 + 二级哑光控制台）
  - `starcone_voice_manager.py` + `starcone_kws_worker.py`：在线（NPU 离线自定义唤醒词，默认「团子」，命中后自动切 `o5-harness-rs --headless --mode audio`）
  - 集成控制台：`http://192.168.43.23:8090/debug`（电脑左侧栏 + 手机底栏 5 标签）
  - 四皮肤动态大屏：`http://192.168.43.23:8090/tuanzi`
- **ESP32-S3**：硬件预计明天到货，V2.2 固件 [`esp32s3_protocol_demo.ino`](../ai_interaction_system/firmware_reference/esp32s3_protocol_demo.ino) 已兼容 **MPU6050 / MPU6500 (MPU6560)**、发动机微震动归零自动报熄火、VL53L0X 迎宾/挥手、WS2812、触摸及可选 KY-037 声振双模碰撞/敲台面敲木鱼。

---

## 三、 必须同步给 Codex 的“已知大坑”汇总

| 问题 | 根因 | 正确做法 |
| :--- | :--- | :--- |
| 松果屏幕报 `VO init failed (0x80038a80)` | `launcher.service` 由 systemd 托管，普通 `pkill` 会被立刻拉起抢屏 | 必须 `systemctl stop launcher.service` 且 `pkill -x launcher_daemon; pkill -x launcher` |
| `urllib` 访问局域网/localhost 报 HTTP 400 | Mac 开着 Clash TUN/系统代理劫持了本地请求 | 仓库内统一使用 `robot_ai.net_utils.urlopen_smart`，命令行用 `curl --noproxy '*'` |
| SSH/SCP 报 `Connection closed` | Mac ssh-agent 公钥探测超过 `MaxAuthTries` | 加 `-o PubkeyAuthentication=no -o PreferredAuthentications=password,keyboard-interactive` |
| 摄像头用完导致板端重启 | MaixPy VI 管线未释放就调模型 API 触发 `AX_POOL` 异常 | 抓拍后必须在 `finally` 里立刻 `cam.close()` |
| `fsm.py` 启动后立刻进 `SLEEP` | 板端刚连网时 NTP 跳变导致 `time.time()` 差值异常 | 已改为 `time.monotonic()`，新增计时器请保持使用 `time.monotonic()` |
| `pkill -f` 杀掉自己的 SSH 会话 | SSH 命令行文本自身包含匹配字符串 | 用 `pkill -x` 或 `pkill -f "[s]cript_name.py"` 技巧 |

---

## 四、 关键文档索引
- 现状审计与待办清单：[`docs/PROJECT_STATUS_AND_ROADMAP.md`](./PROJECT_STATUS_AND_ROADMAP.md)
- 全量 API / 8 工具 / 协议：[`docs/API_AND_INTERFACE_SPEC.md`](./API_AND_INTERFACE_SPEC.md)
- 系统架构与进程独占设计：[`docs/ARCHITECTURE_AND_PROTOCOL.md`](./ARCHITECTURE_AND_PROTOCOL.md)
- 华硕 GX10 路障微调训练手册：[`ai_interaction_system/training/GX10_HAZARD_FINETUNE_GUIDE.md`](../ai_interaction_system/training/GX10_HAZARD_FINETUNE_GUIDE.md)
- 五人团队 1 对 1 交接：[`docs/TEAM_WORKFLOW_AND_HANDOFF.md`](./TEAM_WORKFLOW_AND_HANDOFF.md)
