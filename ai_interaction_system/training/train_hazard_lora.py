"""华硕 GX10 · MiniCPM-V-2_6 远距路障 LoRA 极速微调脚本（目标：<= 10 分钟跑完 3 epochs）.

输入:
  - training/dataset_v1/train.jsonl
  - training/dataset_v1/val.jsonl
输出:
  - training/outputs/minicpm_v_hazard_lora/  (可直接被 serve_hazard_vlm.py 与 eval_hazard_vlm.py 加载)
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import torch
from peft import LoraConfig, get_peft_model
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from transformers import AutoModel, AutoTokenizer, get_cosine_schedule_with_warmup

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.hazard_detector import HAZARD_SYSTEM_PROMPT

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("train_hazard_lora")


class HazardSFTDataset(Dataset):
    def __init__(self, jsonl_path: Path, dataset_dir: Path) -> None:
        self.dataset_dir = dataset_dir
        self.rows: List[Dict[str, Any]] = []
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            img_path = dataset_dir / row["image"]
            if img_path.exists():
                self.rows.append(row)
        logger.info("加载数据集 %s: %d 条有效样本", jsonl_path, len(self.rows))

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, idx: int) -> Dict[str, Any]:
        return self.rows[idx]


def build_batch(
    batch_rows: List[Dict[str, Any]],
    dataset_dir: Path,
    model: Any,
    tokenizer: Any,
    max_length: int = 1024,
) -> Dict[str, Any]:
    """使用 MiniCPM-V-2_6 原生 processor 构造单条/小批多模态训练张量."""
    processor = getattr(model, "processor", None)
    if processor is None:
        from transformers import AutoProcessor
        processor = AutoProcessor.from_pretrained(model.config._name_or_path, trust_remote_code=True)

    # MiniCPM-V-2_6 原生 batch size=1 最稳，避免不同图像 slice 数量不一致
    row = batch_rows[0]
    img = Image.open(dataset_dir / row["image"]).convert("RGB")
    convs = row["conversations"]
    user_text = convs[0]["content"].replace("<image>", "").strip()
    assistant_text = convs[1]["content"].strip()

    prompt_msgs = [
        {"role": "system", "content": HAZARD_SYSTEM_PROMPT},
        {"role": "user", "content": f"(<image>./</image>)\n{user_text}"},
    ]
    prompt_str = tokenizer.apply_chat_template(
        prompt_msgs, tokenize=False, add_generation_prompt=True
    )
    full_str = prompt_str + assistant_text + tokenizer.eos_token

    inputs = processor(
        text=[full_str],
        images=[[img]],
        return_tensors="pt",
        max_length=max_length,
        truncation=True,
    )
    prompt_ids = tokenizer(prompt_str, add_special_tokens=False).input_ids
    input_ids = inputs["input_ids"]
    labels = input_ids.clone()
    prompt_len = min(len(prompt_ids), labels.shape[1] - 1)
    labels[:, :prompt_len] = -100
    inputs["labels"] = labels
    return inputs


def main() -> None:
    parser = argparse.ArgumentParser(description="MiniCPM-V-2_6 远距路障 LoRA 极速微调")
    parser.add_argument("--dataset-dir", type=Path, default=Path("training/dataset_v1"))
    parser.add_argument("--base-model", type=str, default="openbmb/MiniCPM-V-2_6")
    parser.add_argument("--output-dir", type=Path, default=Path("training/outputs/minicpm_v_hazard_lora"))
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--lr", type=float, default=1.5e-4)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    args = parser.parse_args()

    t_start = time.time()
    train_path = args.dataset_dir / "train.jsonl"
    if not train_path.exists():
        raise FileNotFoundError(f"未找到训练集: {train_path}")

    logger.info("加载基础模型: %s (bf16 on GB10)...", args.base_model)
    model = AutoModel.from_pretrained(
        args.base_model,
        trust_remote_code=True,
        attn_implementation="sdpa",
        torch_dtype=torch.bfloat16,
    )
    tokenizer = AutoTokenizer.from_pretrained(args.base_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    # 配置 LoRA（仅微调 LLM 注意力层，显存极省、收敛极快）
    lora_config = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
    )
    model = get_peft_model(model, lora_config)
    model.print_trainable_parameters()
    model.cuda()
    model.train()

    ds = HazardSFTDataset(train_path, args.dataset_dir)
    loader = DataLoader(ds, batch_size=1, shuffle=True, collate_fn=lambda x: x)

    total_steps = max(1, math.ceil(len(ds) * args.epochs / args.grad_accum))
    warmup_steps = max(1, int(total_steps * 0.08))
    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=args.lr,
        weight_decay=0.01,
    )
    scheduler = get_cosine_schedule_with_warmup(optimizer, warmup_steps, total_steps)

    logger.info("开始训练: samples=%d, epochs=%d, grad_accum=%d, total_opt_steps=%d",
                len(ds), args.epochs, args.grad_accum, total_steps)

    global_step = 0
    optimizer.zero_grad()

    for epoch in range(1, args.epochs + 1):
        running_loss = 0.0
        n_batches = 0
        for step, batch_rows in enumerate(loader, start=1):
            try:
                inputs = build_batch(batch_rows, args.dataset_dir, model, tokenizer)
            except Exception as exc:
                logger.warning("跳过异常样本 step=%d: %s", step, exc)
                continue

            def to_device(obj: Any) -> Any:
                if isinstance(obj, torch.Tensor):
                    return obj.cuda()
                if isinstance(obj, list):
                    return [to_device(x) for x in obj]
                if isinstance(obj, tuple):
                    return tuple(to_device(x) for x in obj)
                if hasattr(obj, "items"):
                    return {k: to_device(v) for k, v in obj.items()}
                return obj

            labels = inputs.pop("labels").long().cuda()
            data = to_device(inputs)
            if "position_ids" not in data:
                seq_len = data["input_ids"].shape[1]
                data["position_ids"] = torch.arange(seq_len, device="cuda").unsqueeze(0)
            outputs = model.base_model.model.llm(
                input_ids=data["input_ids"],
                attention_mask=data.get("attention_mask"),
                labels=labels,
            ) if "pixel_values" not in data else model(
                data=data,
                use_cache=False,
            )
            if hasattr(outputs, "loss") and outputs.loss is not None:
                loss = outputs.loss
            else:
                # 兼容 MiniCPM-V 返回 logits 的情况
                logits = outputs.logits if hasattr(outputs, "logits") else outputs[0]
                shift_logits = logits[..., :-1, :].contiguous()
                shift_labels = labels[..., 1:].contiguous()
                loss = torch.nn.functional.cross_entropy(
                    shift_logits.view(-1, shift_logits.size(-1)),
                    shift_labels.view(-1),
                    ignore_index=-100,
                )

            (loss / args.grad_accum).backward()
            running_loss += float(loss.detach().cpu())
            n_batches += 1

            if step % args.grad_accum == 0 or step == len(loader):
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad()
                global_step += 1

                if global_step % 5 == 0 or global_step == total_steps:
                    elapsed = time.time() - t_start
                    avg_loss = running_loss / max(1, n_batches)
                    logger.info(
                        "Epoch %d/%d | Step %d/%d | Loss %.4f | LR %.2e | Elapsed %.1fs",
                        epoch, args.epochs, global_step, total_steps,
                        avg_loss, scheduler.get_last_lr()[0], elapsed,
                    )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(args.output_dir))
    tokenizer.save_pretrained(str(args.output_dir))
    elapsed_total = time.time() - t_start
    logger.info("训练完成！总耗时 %.1f 秒 (%.1f 分钟)，LoRA 权重已保存至 %s",
                elapsed_total, elapsed_total / 60.0, args.output_dir)


if __name__ == "__main__":
    main()
