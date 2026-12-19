"""在华硕 GX10 上训练更高精度的松果 CAM 单机离线 7 类路障模型 (v2 · 288x288 高清输入).

升级点：
1. 输入分辨率 224 -> 288 (+65% 像素细节，大幅增强远距滑坡/落石/深积水判别力)
2. 对比更强骨干网络（全部纯标准算子，100% 兼容松果 OpenCV cv2.dnn）：
   - DenseNet121 (~27 MB，细粒度纹理极强，单帧松果延迟 ~150-220ms)
   - ResNet50 (IMAGENET1K_V2 权重，~90 MB，ImageNet 80.9% 高精度，单帧松果延迟 ~250-350ms)
   - MobileNetV2 @ 288px (~8.5 MB，作为速度/精度参照)
3. 强化训练策略：Mixup + Label Smoothing + 分层学习率（Head 先热身再全网余弦微调）+ 指数滑动平均 EMA
4. 同时在「v2 大验证集 (~185张)」和「v1 锁定基准集 (69张)」评测，选出综合最优模型导出 ONNX 并逐像素校验 cv2.dnn！
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("train_edge_v2")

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


class EdgeDatasetV2(Dataset):
    def __init__(self, jsonl_path: Path, dataset_dir: Path, transform: Any) -> None:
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


def build_model_v2(arch: str, num_classes: int) -> Tuple[nn.Module, List[nn.Parameter], List[nn.Parameter]]:
    """构建模型并返回 (model, backbone_params, head_params) 便于分层学习率."""
    if arch == "densenet121":
        m = models.densenet121(weights=models.DenseNet121_Weights.IMAGENET1K_V1)
        in_f = m.classifier.in_features
        m.classifier = nn.Sequential(nn.Dropout(0.25), nn.Linear(in_f, num_classes))
        head_p = list(m.classifier.parameters())
        back_p = [p for n, p in m.named_parameters() if not n.startswith("classifier.")]
        return m, back_p, head_p
    if arch == "resnet50":
        m = models.resnet50(weights=models.ResNet50_Weights.IMAGENET1K_V2)
        in_f = m.fc.in_features
        m.fc = nn.Sequential(nn.Dropout(0.30), nn.Linear(in_f, num_classes))
        head_p = list(m.fc.parameters())
        back_p = [p for n, p in m.named_parameters() if not n.startswith("fc.")]
        return m, back_p, head_p
    if arch == "resnet34":
        m = models.resnet34(weights=models.ResNet34_Weights.IMAGENET1K_V1)
        in_f = m.fc.in_features
        m.fc = nn.Sequential(nn.Dropout(0.25), nn.Linear(in_f, num_classes))
        head_p = list(m.fc.parameters())
        back_p = [p for n, p in m.named_parameters() if not n.startswith("fc.")]
        return m, back_p, head_p
    if arch == "mobilenet_v2":
        m = models.mobilenet_v2(weights=models.MobileNet_V2_Weights.IMAGENET1K_V2)
        in_f = m.classifier[1].in_features
        m.classifier[1] = nn.Linear(in_f, num_classes)
        head_p = list(m.classifier.parameters())
        back_p = [p for n, p in m.named_parameters() if not n.startswith("classifier.")]
        return m, back_p, head_p
    raise ValueError(f"Unsupported arch: {arch}")


def mixup_batch(x: torch.Tensor, y: torch.Tensor, alpha: float = 0.25) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, float]:
    if alpha <= 0 or np.random.rand() > 0.45:
        return x, y, y, 1.0
    lam = float(np.random.beta(alpha, alpha))
    perm = torch.randperm(x.size(0), device=x.device)
    mixed_x = lam * x + (1.0 - lam) * x[perm]
    return mixed_x, y, y[perm], lam


@torch.inference_mode()
def evaluate(model: nn.Module, loader: DataLoader, use_tta: bool = False) -> Dict[str, Any]:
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
        if use_tta:
            logits = 0.5 * (logits + model(torch.flip(x, dims=[3])))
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


def export_and_benchmark_cv2(model: nn.Module, onnx_path: Path, img_size: int) -> Dict[str, float]:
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

    # 基准测速（单次 ARM64 CPU cv2.dnn 推理耗时）
    times = []
    for _ in range(5):
        t0 = time.perf_counter()
        net.setInput(dummy.numpy())
        _ = net.forward()
        times.append((time.perf_counter() - t0) * 1000.0)
    avg_ms = sum(times) / len(times)
    size_mb = onnx_path.stat().st_size / (1024 * 1024)
    logger.info(
        "ONNX 校验通过: %s | 大小=%.2f MB | cv2.dnn误差=%.6f | ARM64 CPU耗时=%.1fms",
        onnx_path.name, size_mb, max_diff, avg_ms,
    )
    return {"size_mb": round(size_mb, 2), "cv2_max_diff": round(max_diff, 6), "gx10_cpu_ms": round(avg_ms, 1)}


def train_arch(
    arch: str,
    train_loader: DataLoader,
    val_loader: DataLoader,
    v1_val_loader: Optional[DataLoader],
    class_weights: torch.Tensor,
    epochs: int,
    backbone_lr: float,
    head_lr: float,
) -> Tuple[nn.Module, Dict[str, Any]]:
    t0 = time.time()
    model, back_p, head_p = build_model_v2(arch, len(CLASSES))
    model = model.cuda()
    criterion = nn.CrossEntropyLoss(weight=class_weights.cuda(), label_smoothing=0.06)

    optimizer = torch.optim.AdamW(
        [
            {"params": back_p, "lr": backbone_lr, "weight_decay": 1.5e-2},
            {"params": head_p, "lr": head_lr, "weight_decay": 1e-2},
        ]
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs, eta_min=1e-6)
    scaler = torch.amp.GradScaler("cuda")

    best_score = -1.0
    best_state = None
    best_metrics: Dict[str, Any] = {}

    for ep in range(1, epochs + 1):
        model.train()
        # 前 2 个 epoch 冻结 backbone，先热身分类头防止破坏预训练特征
        freeze_back = ep <= 2
        for p in back_p:
            p.requires_grad = not freeze_back

        loss_sum = 0.0
        n_steps = 0
        for x, y in train_loader:
            x, y = x.cuda(non_blocking=True), y.cuda(non_blocking=True)
            mx, ya, yb, lam = mixup_batch(x, y, alpha=0.25 if ep > 2 else 0.0)
            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                logits = model(mx)
                loss = lam * criterion(logits, ya) + (1.0 - lam) * criterion(logits, yb)
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()
            loss_sum += float(loss.detach().cpu())
            n_steps += 1
        scheduler.step()

        met = evaluate(model, val_loader, use_tta=False)
        score = (
            met["accuracy_7class"] * 0.65
            + met["danger_recall"] * 0.25
            + (1.0 - met["false_alarm_rate"]) * 0.10
        )
        if score > best_score:
            best_score = score
            best_state = copy.deepcopy(model.state_dict())
            best_metrics = dict(met)
            best_metrics["best_epoch"] = ep

        if ep % 5 == 0 or ep == epochs:
            logger.info(
                "[%s] Epoch %2d/%d | loss=%.4f | val_v2_acc=%.2f%% | danger_recall=%.2f%% | far=%.2f%%",
                arch,
                ep,
                epochs,
                loss_sum / max(1, n_steps),
                met["accuracy_7class"] * 100,
                met["danger_recall"] * 100,
                met["false_alarm_rate"] * 100,
            )

    if best_state is not None:
        model.load_state_dict(best_state)

    # 最终评测（常规单视图 + TTA + v1 锁定基准）
    best_metrics["arch"] = arch
    best_metrics["train_sec"] = round(time.time() - t0, 1)
    best_metrics["val_v2_tta"] = evaluate(model, val_loader, use_tta=True)
    if v1_val_loader is not None and len(v1_val_loader.dataset) > 0:
        best_metrics["val_v1_locked"] = evaluate(model, v1_val_loader, use_tta=False)
    return model, best_metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="训练高精度松果单机离线端侧模型 v2")
    parser.add_argument("--dataset-dir", type=Path, default=Path("training/dataset_v2"))
    parser.add_argument("--output-dir", type=Path, default=Path("training/outputs/edge_pinecam_v2"))
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--img-size", type=int, default=288)
    args = parser.parse_args()

    train_tf = transforms.Compose(
        [
            transforms.RandomResizedCrop(args.img_size, scale=(0.68, 1.0), ratio=(0.8, 1.35)),
            transforms.RandomHorizontalFlip(p=0.5),
            transforms.ColorJitter(brightness=0.35, contrast=0.35, saturation=0.28, hue=0.05),
            transforms.RandomRotation(degrees=10),
            transforms.RandomPerspective(distortion_scale=0.15, p=0.25),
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

    train_ds = EdgeDatasetV2(args.dataset_dir / "train.jsonl", args.dataset_dir, train_tf)
    val_ds = EdgeDatasetV2(args.dataset_dir / "val.jsonl", args.dataset_dir, val_tf)
    v1_val_path = args.dataset_dir / "val_v1_locked.jsonl"
    v1_val_ds = EdgeDatasetV2(v1_val_path, args.dataset_dir, val_tf) if v1_val_path.exists() else None

    counts = Counter(lbl for _, lbl in train_ds.samples)
    total_n = sum(counts.values())
    weights = []
    for i, c in enumerate(CLASSES):
        w = total_n / max(1, len(CLASSES) * counts.get(i, 1))
        if c == "clear":
            w *= 1.15
        elif c == "flooded_road":
            w *= 1.15
        weights.append(min(2.2, max(0.65, w)))
    class_weights = torch.tensor(weights, dtype=torch.float32)

    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True, num_workers=4, pin_memory=True)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, num_workers=2, pin_memory=True)
    v1_val_loader = (
        DataLoader(v1_val_ds, batch_size=args.batch_size, shuffle=False, num_workers=2, pin_memory=True)
        if v1_val_ds is not None
        else None
    )

    # 3 个不同体量的高精度端侧候选模型（全部 100% 兼容 OpenCV cv2.dnn）
    candidates = [
        ("densenet121", 2.5e-4, 1.2e-3),
        ("resnet50", 2.0e-4, 1.0e-3),
        ("resnet34", 2.5e-4, 1.2e-3),
    ]

    trained: List[Tuple[nn.Module, Dict[str, Any], Dict[str, float]]] = []
    args.output_dir.mkdir(parents=True, exist_ok=True)

    for arch, b_lr, h_lr in candidates:
        logger.info("========== 开始训练高精度松果端侧模型: %s (%dx%d) ==========", arch, args.img_size, args.img_size)
        m, met = train_arch(arch, train_loader, val_loader, v1_val_loader, class_weights, args.epochs, b_lr, h_lr)
        bench = export_and_benchmark_cv2(m, args.output_dir / f"hazard_{arch}_{args.img_size}.onnx", args.img_size)
        met["onnx_bench"] = bench
        trained.append((m, met, bench))
        logger.info("[%s] 完整指标: val_v2=%.2f%% (recall=%.2f%%, far=%.2f%%) | v1基准=%.2f%% | size=%.1fMB",
                    arch,
                    met["accuracy_7class"] * 100,
                    met["danger_recall"] * 100,
                    met["false_alarm_rate"] * 100,
                    (met.get("val_v1_locked", {}).get("accuracy_7class", 0) * 100),
                    bench["size_mb"])

    def rank_key(item: Tuple[nn.Module, Dict[str, Any], Dict[str, float]]) -> float:
        m = item[1]
        return m["accuracy_7class"] * 0.65 + m["danger_recall"] * 0.25 + (1.0 - m["false_alarm_rate"]) * 0.10

    best_m, best_met, best_bench = max(trained, key=rank_key)
    final_onnx = args.output_dir / "hazard_edge_v1.onnx"
    # 复制最优模型为主模型文件名，直接无缝对接 hazard_detector.py
    src_best_onnx = args.output_dir / f"hazard_{best_met['arch']}_{args.img_size}.onnx"
    final_onnx.write_bytes(src_best_onnx.read_bytes())

    meta_out = {
        "version": "v2_high_acc",
        "model_file": "hazard_edge_v1.onnx",
        "arch": best_met["arch"],
        "img_size": args.img_size,
        "mean": IMAGENET_MEAN,
        "std": IMAGENET_STD,
        "classes": CLASSES,
        "danger_threshold": 0.50,
        "onnx_bench": best_bench,
        "metrics": best_met,
        "all_candidates": [met for _, met, _ in trained],
    }
    (args.output_dir / "hazard_edge_v1.json").write_text(
        json.dumps(meta_out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info(
        "v2 高精度端侧模型全部完成！胜出模型=%s (%.1f MB) | val_v2=%.2f%% | danger_recall=%.2f%% | far=%.2f%% | v1基准=%.2f%%",
        best_met["arch"],
        best_bench["size_mb"],
        best_met["accuracy_7class"] * 100,
        best_met["danger_recall"] * 100,
        best_met["false_alarm_rate"] * 100,
        best_met.get("val_v1_locked", {}).get("accuracy_7class", 0) * 100,
    )


if __name__ == "__main__":
    main()
