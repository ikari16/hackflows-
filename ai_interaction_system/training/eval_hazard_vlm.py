"""在验证集 val.jsonl 上评测 MiniCPM-V-2_6（微调前 vs 微调后 LoRA）路障识别准确率、召回率与延迟."""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import torch
from peft import PeftModel
from PIL import Image
from tqdm import tqdm
from transformers import AutoModel, AutoTokenizer

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.hazard_detector import HAZARD_CATALOG, HAZARD_SYSTEM_PROMPT

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("eval_hazard_vlm")


def extract_json(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if m:
        cleaned = m.group(1)
    else:
        s, e = cleaned.find("{"), cleaned.rfind("}")
        if s != -1 and e != -1 and e > s:
            cleaned = cleaned[s : e + 1]
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="评测远距路障识别模型（支持基础模型或加载 LoRA）")
    parser.add_argument("--dataset-dir", type=Path, default=Path("training/dataset_v1"))
    parser.add_argument("--val-file", type=Path, default=None)
    parser.add_argument("--base-model", type=str, default="openbmb/MiniCPM-V-2_6")
    parser.add_argument("--lora-path", type=str, default="")
    parser.add_argument("--output-json", type=Path, default=None)
    args = parser.parse_args()

    val_path = args.val_file or (args.dataset_dir / "val.jsonl")
    rows = [json.loads(line) for line in val_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    logger.info("加载验证集 %s，共 %d 条样本。", val_path, len(rows))

    model = AutoModel.from_pretrained(
        args.base_model,
        trust_remote_code=True,
        attn_implementation="sdpa",
        torch_dtype=torch.bfloat16,
    )
    tokenizer = AutoTokenizer.from_pretrained(args.base_model, trust_remote_code=True)
    if args.lora_path:
        logger.info("加载并合并 LoRA 适配器: %s", args.lora_path)
        model = PeftModel.from_pretrained(model, args.lora_path)
        model = model.merge_and_unload()
    model = model.eval().cuda()

    # Warmup 1 次避免冷启动计入平均延迟
    if rows:
        warm_img = Image.open(args.dataset_dir / rows[0]["image"]).convert("RGB")
        with torch.inference_mode():
            _ = model.chat(
                image=warm_img,
                msgs=[{"role": "user", "content": "快速检测前方远处路面是否有山体滑坡、倒树、落石等突发障碍，输出JSON。"}],
                tokenizer=tokenizer,
                system_prompt=HAZARD_SYSTEM_PROMPT,
                sampling=False,
                max_new_tokens=96,
            )

    total = 0
    correct = 0
    json_valid = 0
    latencies: List[float] = []
    per_class_total: Counter[str] = Counter()
    per_class_correct: Counter[str] = Counter()
    confusion: Dict[str, Counter[str]] = defaultdict(Counter)

    # 二分类指标（危险 vs 安全 clear）
    tp_danger = fp_danger = fn_danger = tn_danger = 0

    for row in tqdm(rows, desc="Evaluating"):
        gt = row["hazard"]
        img_path = args.dataset_dir / row["image"]
        img = Image.open(img_path).convert("RGB")
        t0 = time.perf_counter()
        with torch.inference_mode():
            raw = model.chat(
                image=img,
                msgs=[{"role": "user", "content": "快速检测前方远处路面是否有山体滑坡、倒树、落石等突发障碍，输出JSON。"}],
                tokenizer=tokenizer,
                system_prompt=HAZARD_SYSTEM_PROMPT,
                sampling=False,
                max_new_tokens=110,
            )
        lat_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(lat_ms)

        parsed = extract_json(str(raw))
        pred = "invalid"
        if parsed is not None:
            json_valid += 1
            cand = str(parsed.get("hazard", "")).strip().lower()
            pred = cand if cand in HAZARD_CATALOG else "invalid"

        total += 1
        per_class_total[gt] += 1
        confusion[gt][pred] += 1
        if pred == gt:
            correct += 1
            per_class_correct[gt] += 1

        gt_danger = gt != "clear"
        pred_danger = pred not in ("clear", "invalid")
        if gt_danger and pred_danger:
            tp_danger += 1
        elif not gt_danger and pred_danger:
            fp_danger += 1
        elif gt_danger and not pred_danger:
            fn_danger += 1
        else:
            tn_danger += 1

    acc = correct / max(1, total)
    json_rate = json_valid / max(1, total)
    danger_recall = tp_danger / max(1, tp_danger + fn_danger)
    false_alarm_rate = fp_danger / max(1, fp_danger + tn_danger)
    avg_lat = sum(latencies) / max(1, len(latencies))

    report = {
        "model": args.base_model,
        "lora_path": args.lora_path or None,
        "total": total,
        "accuracy_7class": round(acc, 4),
        "json_valid_rate": round(json_rate, 4),
        "danger_recall": round(danger_recall, 4),
        "false_alarm_rate": round(false_alarm_rate, 4),
        "avg_latency_ms": round(avg_lat, 1),
        "per_class_acc": {
            k: round(per_class_correct[k] / max(1, per_class_total[k]), 4)
            for k in HAZARD_CATALOG.keys()
            if per_class_total[k] > 0
        },
        "confusion": {k: dict(v) for k, v in confusion.items()},
    }

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("评测报告已写入 %s", args.output_json)


if __name__ == "__main__":
    main()
