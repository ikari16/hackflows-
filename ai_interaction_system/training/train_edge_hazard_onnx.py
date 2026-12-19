"""在华硕 GX10 上训练专供松果 CAM (AX630C) 单机离线运行的轻量化 7 类路障视觉模型.

特性：
- 使用 MobileNetV2（纯 Conv+BN+ReLU6，100% 兼容松果本机 OpenCV cv2.dnn / onnxruntime / AXERA Pulsar2 NPU）
- 复用 460 张 7 类远距路障 ROI 数据集（train.jsonl / val.jsonl），叠加行车视角强数据增强（光影/色偏/抖动/裁剪）
- 训练完成后自动导出静态 opset=11 ONNX（~8.5MB）并用 cv2.dnn.readNetFromONNX 做逐像素精度一致性验证
- 输出完整验证集评测报告（7 类准确率、危险召回率、误报率、混淆矩阵）
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("train_edge_hazard")

CLASSES: List[str] = [
    "landslide",
    "fallen_tree",
    "rockfall",
    "flooded_road",
    "road_work",
    "animal_crossing",
    "clear",
]
CLASS_TO_IDX: Dict[str, int] = {c: i for i, c in enumerate(CLASSES)}

IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]


class EdgeHazardDataset(Dataset):
    def __init__(self, jsonl_path: Path, dataset_dir: Path, transform: Any) -> None:
        self.dataset_dir = dataset_dir
        self.transform = transform
        self.samples: List[Tuple[Path, int]] = []
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            h = row.get("hazard")
            if h not in CLASS_TO_IDX:
                continue
            p = dataset_dir / row["image"]
            if p.exists():
                self.samples.append((p, CLASS_TO_IDX[h]))
        logger.info("加载 %s: %d 条样本", jsonl_path.name, len(self.samples))

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, int]:
        path, label = self.samples[idx]
        img = Image.open(path).convert("RGB")
        return self.transform(img), label


def build_backbone(arch: str, num_classes: int) -> nn.Module:
    if arch == "mobilenet_v2":
        m = models.mobilenet_v2(weights=models.MobileNet_V2_Weights.IMAGENET1K_V2)
        m.classifier[1] = nn.Linear(m.classifier[1].in_features, num_classes)
        return m
    if arch == "resnet18":
        m = models.resnet18(weights=models.ResNet18_Weights.IMAGENET1K_V1)
        m.fc = nn.Linear(m.fc.in_features, num_classes)
        return m
    if arch == "shufflenet_v2_x1_0":
        m = models.shufflenet_v2_x1_0(weights=models.ShuffleNet_V2_X1_0_Weights.IMAGENET1K_V1)
        m.fc = nn.Linear(m.fc.in_features, num_classes)
        return m
    raise ValueError(f"Unsupported arch: {arch}")


@torch.inference_mode()
def evaluate_model(model: nn.Module, loader: DataLoader) -> Dict[str, Any]:
    model.eval()
    total = 0
    correct = 0
    per_cls_total: Counter[str] = Counter()
    per_cls_correct: Counter[str] = Counter()
    confusion: Dict[str, Counter[str]] = defaultdict(Counter)
    tp = fp = fn = tn = 0
    clear_idx = CLASS_TO_IDX["clear"]

    for x, y in loader:
        x = x.cuda()
        logits = model(x)
        preds = logits.argmax(dim=1).cpu().tolist()
        for gt_i, pr_i in zip(y.tolist(), preds):
            gt_name = CLASSES[gt_i]
            pr_name = CLASSES[pr_i]
            total += 1
            per_cls_total[gt_name] += 1
            confusion[gt_name][pr_name] += 1
            if gt_i == pr_i:
                correct += 1
                per_cls_correct[gt_name] += 1
            gt_danger = gt_i != clear_idx
            pr_danger = pr_i != clear_idx
            if gt_danger and pr_danger:
                tp += 1
            elif not gt_danger and pr_danger:
                fp += 1
            elif gt_danger and not pr_danger:
                fn += 1
            else:
                tn += 1

    return {
        "total": total,
        "accuracy_7class": round(correct / max(1, total), 4),
        "danger_recall": round(tp / max(1, tp + fn), 4),
        "false_alarm_rate": round(fp / max(1, fp + tn), 4),
        "per_class_acc": {
            c: round(per_cls_correct[c] / max(1, per_cls_total[c]), 4)
            for c in CLASSES
            if per_cls_total[c] > 0
        },
        "confusion": {k: dict(v) for k, v in confusion.items()},
    }


def export_and_verify_cv2_onnx(model: nn.Module, onnx_path: Path, img_size: int = 224) -> float:
    """导出静态 ONNX 并直接用 OpenCV cv2.dnn 验证前向输出一致性（确保松果本机可直接跑）."""
    model_cpu = copy.deepcopy(model).cpu().eval()
    dummy = torch.randn(1, 3, img_size, img_size, dtype=torch.float32)
    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(
        model_cpu,
        dummy,
        str(onnx_path),
        export_params=True,
        opset_version=11,
        do_constant_folding=True,
        input_names=["input"],
        output_names=["logits"],
        dynamo=False,
    )

    with torch.inference_mode():
        pt_out = model_cpu(dummy).numpy()

    net = cv2.dnn.readNetFromONNX(str(onnx_path))
    net.setInput(dummy.numpy())
    cv_out = net.forward()
    max_diff = float(np.max(np.abs(pt_out - cv_out)))
    size_mb = onnx_path.stat().st_size / (1024 * 1024)
    logger.info("ONNX 导出成功: %s (%.2f MB) | cv2.dnn 最大误差=%.6f", onnx_path, size_mb, max_diff)
    return max_diff


def train_one_arch(
    arch: str,
    train_loader: DataLoader,
    val_loader: DataLoader,
    class_weights: torch.Tensor,
    epochs: int,
    lr: float,
) -> Tuple[nn.Module, Dict[str, Any]]:
    t0 = time.time()
    model = build_backbone(arch, len(CLASSES)).cuda()
    criterion = nn.CrossEntropyLoss(weight=class_weights.cuda(), label_smoothing=0.08)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    best_score = -1.0
    best_state = None
    best_metrics: Dict[str, Any] = {}

    for ep in range(1, epochs + 1):
        model.train()
        loss_sum = 0.0
        n_steps = 0
        for x, y in train_loader:
            x, y = x.cuda(), y.cuda()
            optimizer.zero_grad()
            logits = model(x)
            loss = criterion(logits, y)
            loss.backward()
            optimizer.step()
            loss_sum += float(loss.detach().cpu())
            n_steps += 1
        scheduler.step()

        metrics = evaluate_model(model, val_loader)
        # 综合打分：7 类准确率为主，同时奖励高危险召回与低误报
        score = (
            metrics["accuracy_7class"] * 0.65
            + metrics["danger_recall"] * 0.25
            + (1.0 - metrics["false_alarm_rate"]) * 0.10
        )
        if score > best_score:
            best_score = score
            best_state = copy.deepcopy(model.state_dict())
            best_metrics = dict(metrics)
            best_metrics["best_epoch"] = ep

        if ep % 5 == 0 or ep == epochs:
            logger.info(
                "[%s] Epoch %2d/%d | loss=%.4f | val_acc=%.2f%% | danger_recall=%.2f%% | far=%.2f%%",
                arch,
                ep,
                epochs,
                loss_sum / max(1, n_steps),
                metrics["accuracy_7class"] * 100,
                metrics["danger_recall"] * 100,
                metrics["false_alarm_rate"] * 100,
            )

    if best_state is not None:
        model.load_state_dict(best_state)
    best_metrics["arch"] = arch
    best_metrics["train_sec"] = round(time.time() - t0, 1)
    return model, best_metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="训练松果 CAM 单机离线轻量化 7 类路障视觉模型")
    parser.add_argument("--dataset-dir", type=Path, default=Path("training/dataset_v1"))
    parser.add_argument("--output-dir", type=Path, default=Path("training/outputs/edge_pinecam"))
    parser.add_argument("--epochs", type=int, default=28)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--img-size", type=int, default=224)
    args = parser.parse_args()

    train_tf = transforms.Compose(
        [
            transforms.RandomResizedCrop(args.img_size, scale=(0.72, 1.0), ratio=(0.8, 1.35)),
            transforms.RandomHorizontalFlip(p=0.5),
            transforms.ColorJitter(brightness=0.35, contrast=0.35, saturation=0.25, hue=0.05),
            transforms.RandomRotation(degrees=8),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
            transforms.RandomErasing(p=0.15, scale=(0.02, 0.12)),
        ]
    )
    val_tf = transforms.Compose(
        [
            transforms.Resize((args.img_size, args.img_size)),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        ]
    )

    train_ds = EdgeHazardDataset(args.dataset_dir / "train.jsonl", args.dataset_dir, train_tf)
    val_ds = EdgeHazardDataset(args.dataset_dir / "val.jsonl", args.dataset_dir, val_tf)

    counts = Counter(lbl for _, lbl in train_ds.samples)
    total_n = sum(counts.values())
    # 轻微类别平衡权重，保护正常道路 clear 不被误报
    weights = []
    for i, c in enumerate(CLASSES):
        w = total_n / max(1, len(CLASSES) * counts.get(i, 1))
        if c == "clear":
            w *= 1.15
        weights.append(min(2.2, max(0.6, w)))
    class_weights = torch.tensor(weights, dtype=torch.float32)

    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True, num_workers=4, pin_memory=True)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, num_workers=2, pin_memory=True)

    candidates = [
        ("mobilenet_v2", 6e-4),
    ]
    results: List[Tuple[nn.Module, Dict[str, Any]]] = []
    for arch, lr in candidates:
        logger.info("========== 开始训练端侧架构: %s ==========", arch)
        m, met = train_one_arch(arch, train_loader, val_loader, class_weights, args.epochs, lr)
        results.append((m, met))
        logger.info("[%s] 最佳验证指标: %s", arch, json.dumps(met, ensure_ascii=False))

    # 选择综合表现最优的模型导出为松果端侧主模型
    def rank_key(item: Tuple[nn.Module, Dict[str, Any]]) -> float:
        m = item[1]
        return m["accuracy_7class"] * 0.65 + m["danger_recall"] * 0.25 + (1.0 - m["false_alarm_rate"]) * 0.10

    best_model, best_met = max(results, key=rank_key)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = args.output_dir / "hazard_edge_v1.onnx"
    max_diff = export_and_verify_cv2_onnx(best_model, onnx_path, args.img_size)

    # 也把另一个架构保存下来备用
    for m, met in results:
        alt_path = args.output_dir / f"hazard_{met['arch']}.onnx"
        export_and_verify_cv2_onnx(m, alt_path, args.img_size)

    meta_out = {
        "model_file": "hazard_edge_v1.onnx",
        "arch": best_met["arch"],
        "img_size": args.img_size,
        "mean": IMAGENET_MEAN,
        "std": IMAGENET_STD,
        "classes": CLASSES,
        "danger_threshold": 0.52,
        "cv2_max_diff": round(max_diff, 6),
        "metrics": best_met,
        "all_candidates": [met for _, met in results],
    }
    meta_path = args.output_dir / "hazard_edge_v1.json"
    meta_path.write_text(json.dumps(meta_out, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("全部完成！最优松果端侧模型: %s (val_acc=%.2f%%, danger_recall=%.2f%%, far=%.2f%%)",
                best_met["arch"], best_met["accuracy_7class"] * 100,
                best_met["danger_recall"] * 100, best_met["false_alarm_rate"] * 100)


if __name__ == "__main__":
    main()
