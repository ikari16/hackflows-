"""使用 MiniCPM-V-2_6 对采集的原始图片做视觉质检清洗、远景 ROI 裁剪与分层 Train/Val 切分.

输入: training/dataset_v1/raw_manifest.jsonl
输出:
  - training/dataset_v1/roi/<class>/*.jpg   (与 hazard_detector.py 完全一致的远景 ROI 图像)
  - training/dataset_v1/train.jsonl         (85% 分层训练集，含完整与 ROI 视角)
  - training/dataset_v1/val.jsonl           (15% 分层验证集，仅 ROI 视角用于严格评测)
  - training/dataset_v1/dataset_stats.json  (清洗与分布统计)
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import torch
from PIL import Image
from tqdm import tqdm
from transformers import AutoModel, AutoTokenizer

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.hazard_detector import HAZARD_CATALOG, HAZARD_SYSTEM_PROMPT, crop_distant_horizon_roi

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("clean_and_split_dataset")

CLASS_DESC_ZH: Dict[str, str] = {
    "landslide": "山体滑坡、泥石流或边坡塌方泥土覆压道路",
    "fallen_tree": "倒伏的树木或粗大断枝横在公路/车道上",
    "rockfall": "山体落石、大块岩石或碎石散落占据公路路面",
    "flooded_road": "道路大面积深积水、暴雨漫水路段或积水涵洞",
    "road_work": "公路临时施工、警示锥桶、围挡或封道设施",
    "animal_crossing": "牛、羊、鹿等牲畜或野生动物在公路/车道上穿行或停留",
    "clear": "正常通行的公路/高速/山路路面，无上述明显突发路障",
}

USER_PROMPT_TRAIN = "快速检测前方远处路面是否有山体滑坡、倒树、落石等突发障碍，输出JSON。"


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
    parser = argparse.ArgumentParser(description="视觉质检清洗并生成 MiniCPM-V LoRA 训练/验证集")
    parser.add_argument("--dataset-dir", type=Path, default=Path("training/dataset_v1"))
    parser.add_argument("--model-path", type=str, default="openbmb/MiniCPM-V-2_6")
    parser.add_argument("--val-ratio", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--skip-vlm-clean", action="store_true", help="跳过 VLM 质检（仅做 ROI 裁剪和切分）")
    args = parser.parse_args()

    manifest_path = args.dataset_dir / "raw_manifest.jsonl"
    if not manifest_path.exists():
        raise FileNotFoundError(f"未找到原始清单: {manifest_path}")

    raw_rows = [
        json.loads(line)
        for line in manifest_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    logger.info("读取原始采集样本共 %d 条。", len(raw_rows))

    model = None
    tokenizer = None
    if not args.skip_vlm_clean:
        logger.info("加载 %s 执行自动视觉质检与场景化预警文案生成...", args.model_path)
        model = AutoModel.from_pretrained(
            args.model_path,
            trust_remote_code=True,
            attn_implementation="sdpa",
            torch_dtype=torch.bfloat16,
        ).eval().cuda()
        tokenizer = AutoTokenizer.from_pretrained(args.model_path, trust_remote_code=True)

    roi_root = args.dataset_dir / "roi"
    roi_root.mkdir(parents=True, exist_ok=True)

    kept_by_class: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    dropped_counts: Dict[str, int] = defaultdict(int)

    for idx, row in enumerate(tqdm(raw_rows, desc="Cleaning & ROI")):
        cls_name = row["class"]
        if cls_name not in HAZARD_CATALOG:
            continue
        src_path = args.dataset_dir / row["image"]
        if not src_path.exists():
            continue

        meta = HAZARD_CATALOG[cls_name]
        distance_zone = "far"
        detail = meta["short_alert"]

        if model is not None and tokenizer is not None:
            try:
                img = Image.open(src_path).convert("RGB")
                verify_prompt = (
                    f"请严格审核这张图片是否适合作为车载道路路障训练集样本。\n"
                    f"候选标签：{cls_name}（含义：{CLASS_DESC_ZH[cls_name]}）。\n"
                    f"审核标准：\n"
                    f"1. 必须是真实的户外道路/公路/山路/行车实拍照片（不能是卡通插画、纯文字截图、新闻演播室、无关室内图）。\n"
                    f"2. 画面内容必须符合候选标签「{cls_name}」的含义。\n"
                    f"3. 如果合格，请结合画面位置写一句不超过35字的中文驾驶提醒（detail），并判断障碍大致距离（far/mid/near）。\n"
                    f"只输出一行 JSON："
                    f'{{"keep":true,"distance_zone":"far","detail":"一句话中文提醒"}}'
                )
                resp = model.chat(
                    image=img,
                    msgs=[{"role": "user", "content": verify_prompt}],
                    tokenizer=tokenizer,
                    sampling=False,
                    max_new_tokens=96,
                )
                parsed = extract_json(resp)
                if not parsed or not bool(parsed.get("keep", False)):
                    dropped_counts[cls_name] += 1
                    continue
                dz = str(parsed.get("distance_zone", "far")).strip().lower()
                if dz in ("far", "mid", "near"):
                    distance_zone = dz
                cand_detail = str(parsed.get("detail", "")).strip()
                if 6 <= len(cand_detail) <= 60:
                    detail = cand_detail
            except Exception as exc:
                logger.warning("样本 %s VLM 质检异常，跳过: %s", src_path.name, exc)
                dropped_counts[cls_name] += 1
                continue

        # 生成与车端完全一致的远景 ROI 图像
        roi_bytes = crop_distant_horizon_roi(src_path.read_bytes(), target_width=448)
        roi_rel = Path("roi") / cls_name / src_path.name
        roi_abs = args.dataset_dir / roi_rel
        roi_abs.parent.mkdir(parents=True, exist_ok=True)
        roi_abs.write_bytes(roi_bytes)

        target_json = json.dumps(
            {
                "hazard": cls_name,
                "severity": meta["severity"],
                "distance_zone": distance_zone,
                "confidence": 0.96 if cls_name != "clear" else 0.98,
                "detail": detail,
            },
            ensure_ascii=False,
        )

        kept_by_class[cls_name].append(
            {
                "id": f"{cls_name}_{idx:04d}",
                "hazard": cls_name,
                "image": str(roi_rel),
                "raw_image": row["image"],
                "system": HAZARD_SYSTEM_PROMPT,
                "conversations": [
                    {"role": "user", "content": f"<image>\n{USER_PROMPT_TRAIN}"},
                    {"role": "assistant", "content": target_json},
                ],
            }
        )

    rng = random.Random(args.seed)
    train_rows: List[Dict[str, Any]] = []
    val_rows: List[Dict[str, Any]] = []
    stats: Dict[str, Any] = {"per_class": {}, "total_train": 0, "total_val": 0}

    for cls_name in HAZARD_CATALOG.keys():
        items = kept_by_class.get(cls_name, [])
        rng.shuffle(items)
        n = len(items)
        n_val = max(3, int(round(n * args.val_ratio))) if n >= 10 else max(1, n // 4)
        n_val = min(n_val, max(0, n - 1))
        val_part = items[:n_val]
        train_part = items[n_val:]

        val_rows.extend(val_part)
        # 训练集同时加入 ROI 视角 + 少量原图视角做轻量数据增强，提高对镜头角度变化的鲁棒性
        for it in train_part:
            train_rows.append(it)
            if cls_name != "clear":
                aug = dict(it)
                aug["id"] = it["id"] + "_full"
                aug["image"] = it["raw_image"]
                train_rows.append(aug)

        stats["per_class"][cls_name] = {
            "kept": n,
            "dropped": dropped_counts.get(cls_name, 0),
            "train_unique": len(train_part),
            "val": len(val_part),
        }

    rng.shuffle(train_rows)
    stats["total_train"] = len(train_rows)
    stats["total_val"] = len(val_rows)

    train_path = args.dataset_dir / "train.jsonl"
    val_path = args.dataset_dir / "val.jsonl"
    stats_path = args.dataset_dir / "dataset_stats.json"

    with train_path.open("w", encoding="utf-8") as f:
        for r in train_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with val_path.open("w", encoding="utf-8") as f:
        for r in val_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    logger.info("清洗与切分完成！Train=%d 条 (含增强)，Val=%d 条。", len(train_rows), len(val_rows))
    logger.info("各类分布: %s", json.dumps(stats["per_class"], ensure_ascii=False))


if __name__ == "__main__":
    main()
