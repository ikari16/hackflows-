# 华硕 GX10 × 松果 CAM · 远距离意外路障识别模型专项微调指南

> **适用目标**：让「星果」在经典燃油车前挡风玻璃后置固定视角下，**低延迟、高准确地识别未被导航收录的突发非标路障**（山体滑坡、横倒树木、塌方落石、深积水断路、临时施工、动物穿行）。

---

## 一、 先搞清楚：「松果自带的模型」到底怎么微调？

松果 CAM（AX630C）上涉及两层视觉模型，**建议根据时间和算力按「VLM 主攻语义 + NPU 快筛降延迟」配合**：

| 层级 | 模型 | 在哪训练 | 在哪推理 | 优点 |
| :--- | :--- | :--- | :--- | :--- |
| **方案 A（首选 · 1 天内最易出成果）** | **OpenBMB `MiniCPM-V` 系列**（如 `MiniCPM-V-2_6` / `MiniCPM-o` 视觉分支）LoRA 微调 | **华硕 Ascent GX10**（NVIDIA GB10 · 128GB 统一内存，bf16 轻松微调） | GX10 本地 vLLM / Ollama OpenAI 兼容服务（或展台局域网直连） | 泛化强，无需画框，只需给图+JSON标签即可微调，直接对接 `hazard_detector.py` |
| **方案 B（进阶 · 端侧零延迟快筛）** | **YOLOv8n / YOLO11n 目标检测** → 量化导出 `.axmodel` | **华硕 GX10** | **松果 CAM 本地 NPU**（3.2 TOPS@INT8） | 断网/弱网也能 30~50ms 初筛，命中可疑目标后再抓 ROI 发给 VLM 复核，省流量、降误报 |

---

## 二、 第一步：把华硕 GX10 连到你的 Mac

1. **物理连接**：用网线直连 Mac（或将 GX10 和 Mac 接入同一路由器/交换机），在 GX10 上确认 IP 地址（`ip a` 或 `hostname -I`）。
2. **Mac 端验证 SSH 连通与 GPU 状态**：
   ```bash
   ssh <GX10用户名>@<GX10_IP> "nvidia-smi && free -h && df -h"
   ```
3. **把本仓库同步到 GX10**（在 Mac 执行）：
   ```bash
   rsync -avz --exclude '.git' --exclude 'cache' \
     /Users/fariye7/.gemini/antigravity/scratch/hackflows/ai_interaction_system/ \
     <GX10用户名>@<GX10_IP>:~/starcone_train/
   ```

---

## 三、 第二步：收集与标注「远距非标路障」图片数据集

### 1. 类别定义（与 `robot_ai/brain/hazard_detector.py` 严格一致）
| 标签 ID | 中文含义 | 建议采集数量（MVP 版） |
| :--- | :--- | :---: |
| `landslide` | 山体滑坡 / 泥石流 / 边坡塌土 | 60~100 张 |
| `fallen_tree` | 横倒路面树木 / 断枝占道 | 60~100 张 |
| `rockfall` | 路面落石 / 碎石塌方 | 60~100 张 |
| `flooded_road` | 深积水 / 漫水断路 | 50~80 张 |
| `road_work` | 未标注临时施工 / 锥桶围挡 | 50~80 张 |
| `animal_crossing` | 牲畜 / 野生动物穿行 | 40~60 张 |
| `clear` | **负样本**：正常道路 / 树影 / 护栏 / 阴雨路面 | 120~200 张（**极关键，压低误报！**） |

> **采集小技巧**：
> - 优先找 **行车记录仪视角 / 车载前挡风玻璃透视角度** 的图片，尽量贴近松果 CAM 真实安装视角；
> - 可在 Roboflow Universe、Kaggle、百度/Google 图片搜索（关键词：`highway landslide dashcam`、`fallen tree road dashcam`、`rockfall road`、`flooded road driving`、`山体滑坡 公路 行车记录仪`）快速凑齐第一批 400~600 张。

### 2. 数据标注与目录组织
在 `training/raw_images/` 下按类别放图（或使用 **Label Studio** / **X-AnyLabeling** 导出）：
- **VLM 微调格式（推荐先做这个，最省事！）**：每条样本一行 JSONL，格式参考 [`sample_hazard_dataset.jsonl`](./sample_hazard_dataset.jsonl)：
  ```json
  {"image": "images/landslide_001.jpg", "hazard": "landslide", "severity": "critical", "detail": "前方弯道左侧边坡发生山体滑坡，泥石流占用车道，请立刻减速并靠右避让！"}
  ```
- **若后续做方案 B（YOLO `.axmodel`）**：用 **Roboflow** 或 **X-AnyLabeling** 画框导出 `YOLO txt` 格式（`class cx cy w h`）。

### 3. 一键校验与远景 ROI 预处理
```bash
cd ~/starcone_train
# 校验标注格式
python3 training/prepare_hazard_dataset.py --input training/my_hazard_dataset.jsonl --validate-only

# 批量裁剪「前挡风玻璃远景道路 ROI」并生成训练 JSONL
python3 training/prepare_hazard_dataset.py \
  --input training/my_hazard_dataset.jsonl \
  --output-dir training/prepared_roi_v1
```

---

## 四、 第三步：在华硕 GX10 上启动 `MiniCPM-V` LoRA 微调

### 1. 安装微调环境（GX10 端）
```bash
pip install -U torch transformers peft accelerate datasets pillow
# 或使用 LLaMA-Factory（最省心）
git clone --depth 1 https://github.com/hiyouga/LLaMA-Factory.git
cd LLaMA-Factory && pip install -e ".[torch,metrics]"
```

### 2. 启动 LoRA 微调
参考 [`training/README.md`](./README.md) 中的 `llamafactory-cli train` 命令：
- 基础模型：`openbmb/MiniCPM-V-2_6`
- LoRA rank：`16`，学习率：`1e-4`，epochs：`3~5`，`bf16: true`
- 400~600 张图在 GX10 上通常 **10~20 分钟**即可完成一轮微调！

### 3. 合并权重并部署成 OpenAI 兼容 API
1. 使用 `llamafactory-cli export` 将 LoRA 合并到基础模型，输出到 `./exports/minicpm_v_hazard_v1/`；
2. 用 **vLLM** 或 **Ollama** 在 GX10 上启动 OpenAI 兼容视觉服务（端口如 `8000` 或 `11434`）；
3. 在手机/电脑打开 `http://<松果IP>:8090/settings` → 找到 **`gx10_private`（华硕 GX10 私有大脑）**：
   - Base URL 填：`http://<GX10_IP>:8000/v1`（或 `:11434/v1`）
   - Vision Model 填：`minicpm-v-hazard-v1`
   - 保存并设为优先模型！
4. `robot_ai/brain/hazard_detector.py` **无需改任何业务代码**，会自动把松果背面后置镜头抓拍的远景 ROI 发给 GX10 微调模型，检出滑坡/倒树立刻触发 ESP32 红黄爆闪与短语音预警！

---

## 五、 第四步：给松果 CAM 接上「真实路障触发机制」（微调后立刻验证）
在 `start_car_node.py` 中接入松果后置镜头（注意 `starcone_voice_manager` 在 KWS 待机与 `--mode audio` 时均不占用摄像头，完全无冲突）：
1. **主动语音触发**：喊「团子，看看前面有没有危险」→ 抓拍 1 帧 → `cam.close()` → 送 `hazard_detector.scan_frame()`。
2. **手动按键实测**：在 2.4 寸屏二级窗口或 `/debug` 点「真镜头扫描」→ 对准手机里的滑坡/倒树图片实测。
3. **可选低频定时巡检**：开启开关后每 `5~8` 秒抓拍 1 帧远景 ROI 异步检测，命中 `landslide / fallen_tree / rockfall / flooded_road` 且置信度达标时立即锁定 `OBSTACLE` 报警！
