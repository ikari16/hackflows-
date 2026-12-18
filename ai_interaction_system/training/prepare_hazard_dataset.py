"""华硕 GX10 远距路障微调数据集校验与视界 ROI 裁剪预处理脚本."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.brain.hazard_detector import HAZARD_CATALOG, crop_distant_horizon_roi


def validate_and_preprocess(
    input_jsonl: Path,
    output_dir: Path | None = None,
    validate_only: bool = True,
) -> int:
    valid_count = 0
    with input_jsonl.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            convs = row.get("conversations") or []
            if len(convs) < 2:
                raise ValueError(f"第 {lineno} 行缺少 user/assistant 对话字段")
            ans_obj = json.loads(convs[1]["content"])
            hazard = ans_obj.get("hazard")
            if hazard not in HAZARD_CATALOG:
                raise ValueError(f"第 {lineno} 行包含未定义路障类别: {hazard}")

            if not validate_only and output_dir is not None:
                img_rel = row.get("image", "")
                src_img = input_jsonl.parent / img_rel
                if src_img.exists():
                    roi_bytes = crop_distant_horizon_roi(src_img.read_bytes())
                    dst_img = output_dir / img_rel
                    dst_img.parent.mkdir(parents=True, exist_ok=True)
                    dst_img.write_bytes(roi_bytes)

            valid_count += 1
    return valid_count


def main() -> None:
    parser = argparse.ArgumentParser(description="校验并裁剪远距路障 LoRA 微调数据集")
    parser.add_argument("--input", type=Path, required=True, help="输入 JSONL 数据集路径")
    parser.add_argument("--output-dir", type=Path, default=None, help="ROI 裁剪图像输出目录")
    parser.add_argument("--validate-only", action="store_true", help="仅校验 JSONL 格式与类别合法性")
    args = parser.parse_args()

    count = validate_and_preprocess(
        args.input,
        output_dir=args.output_dir,
        validate_only=args.validate_only,
    )
    print(f"[OK] 数据集校验通过，共 {count} 条合法远距路障微调样本。")


if __name__ == "__main__":
    main()
