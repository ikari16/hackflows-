# 华硕 GX10 超算 · 远距离非标突发路障视觉大模型（MiniCPM-V）LoRA 微调工作流

本目录展示了**华硕 Ascent GX10 超算（NVIDIA GB10 · 128GB 统一内存）**在项目中的关键研发价值：**专门负责长尾非标路障（未被导航统计的山体滑坡、横倒路面树木、塌方落石、深积水断路）数据集的 ROI 预处理与 `MiniCPM-V` LoRA 专项微调**，训练后的轻量化权重/适配器同步下发至松果 CAM 车端实现低延迟推理。

## 1. 数据集标注格式（OpenBMB MiniCPM-V 多模态对话格式）
示例见 [`sample_hazard_dataset.jsonl`](./sample_hazard_dataset.jsonl)，每条样本统一映射为 7 类远距路障标签：
* `landslide`（山体滑坡/泥石流）
* `fallen_tree`（横倒路面树木）
* `rockfall`（路面落石/塌方）
* `flooded_road`（深积水/漫水断路）
* `road_work`（未标注临时施工封道）
* `animal_crossing`（牲畜/野生动物穿行）
* `clear`（道路畅通无异常）

## 2. 一键校验数据并生成远景道路视界 ROI 预处理集
```bash
python3 training/prepare_hazard_dataset.py --input training/sample_hazard_dataset.jsonl --validate-only
```

## 3. 在华硕 GX10（128GB 统一内存）启动 LoRA 专项微调参考命令
使用 OpenBMB 官方 `MiniCPM-V` 微调脚本或 `LLaMA-Factory`：
```bash
# 示例（基于 LLaMA-Factory 在 GX10 上对 MiniCPM-V-2_6 做 QLoRA/LoRA 微调）
llamafactory-cli train \
  --stage sft \
  --do_train true \
  --model_name_or_path openbmb/MiniCPM-V-2_6 \
  --dataset road_hazard_roi_v1 \
  --template minicpm_v \
  --finetuning_type lora \
  --lora_target q_proj,v_proj,k_proj,o_proj \
  --lora_rank 16 \
  --output_dir ./saves/minicpm_v_road_hazard_lora \
  --per_device_train_batch_size 2 \
  --gradient_accumulation_steps 8 \
  --learning_rate 1e-4 \
  --num_train_epochs 3 \
  --bf16 true
```
训练完成后，将 LoRA 合并并量化导出（GGUF/Ollama 或 OpenBMB 端侧格式），部署回松果 CAM 内置推理服务或 GX10 私有大脑节点，即可直接被 [`robot_ai/brain/hazard_detector.py`](../robot_ai/brain/hazard_detector.py) 调用。
