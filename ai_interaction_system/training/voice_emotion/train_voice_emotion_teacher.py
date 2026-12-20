#!/usr/bin/env python3
"""在华硕 GX10 (NVIDIA GB10) 上微调 WavLM-Base-Plus 车载 7 类声音情绪与声学感知教师模型.

架构：
- 骨干：microsoft/wavlm-base-plus（预训练针对含噪/混叠语音优化，极适合车厢环境）
- 聚合：可学习加权多层融合 + Attentive Statistics Pooling (ASP: 加权均值 + 加权标准差)
- 增强：实时混入 ESC-50 真实车内引擎/风雨/道路噪声 (SNR 10~28dB) + 音量抖动 + 轻微变速 + 随机裁剪
- 产物：
  1) outputs/voice_emotion_teacher_wavlm/best_teacher.pt
  2) outputs/voice_emotion_teacher_wavlm/eval_teacher.json (含总验证集 + 纯真实人声留出集 + 混淆矩阵)
  3) outputs/voice_emotion_teacher_wavlm/teacher_soft_logits.npz (用于端侧 ONNX 知识蒸馏)
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import soundfile as sf
import torch
import torch.nn as nn
import torch.nn.functional as F
from sklearn.metrics import f1_score
from torch.utils.data import DataLoader, Dataset
from transformers import AutoModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from robot_ai.brain.voice_emotion_schema import (  # noqa: E402
    CLASS_TO_IDX,
    NUM_SAMPLES,
    SAMPLE_RATE,
    VOICE_EMOTION_CLASSES,
    prepare_waveform_3s,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("train_voice_teacher")

DATASET_DIR = ROOT / "training" / "voice_dataset_v1"
OUT_DIR = ROOT / "training" / "outputs" / "voice_emotion_teacher_wavlm"


def set_seed(seed: int = 42) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


class VoiceWaveformDataset(Dataset):
    def __init__(
        self,
        rows: List[Dict[str, Any]],
        dataset_dir: Path,
        noise_wavs: List[np.ndarray],
        is_train: bool = True,
    ) -> None:
        self.rows = rows
        self.dataset_dir = dataset_dir
        self.noise_wavs = noise_wavs
        self.is_train = is_train
        # Pre-load all waveforms into unified memory (121GB RAM on GX10 -> ~4500 clips ~400MB!)
        self.cache: List[np.ndarray] = []
        for r in rows:
            data, sr = sf.read(str(dataset_dir / r["path"]), dtype="float32")
            if data.ndim > 1:
                data = data.mean(axis=1)
            self.cache.append(data.astype(np.float32))

    def __len__(self) -> int:
        return len(self.rows)

    def _augment(self, x: np.ndarray, label: str) -> np.ndarray:
        # 1. Mild speed jitter via linear interpolation (keeps prosody natural)
        if random.random() < 0.35 and len(x) > 4000:
            rate = random.uniform(0.94, 1.06)
            new_len = max(1600, int(len(x) / rate))
            idx = np.linspace(0, len(x) - 1, new_len, dtype=np.float32)
            x = np.interp(idx, np.arange(len(x), dtype=np.float32), x).astype(np.float32)

        x = prepare_waveform_3s(x, SAMPLE_RATE, random_crop=True)

        # 2. Cabin noise mixing from ESC-50 noise bank
        if self.noise_wavs and random.random() < 0.55 and label != "neutral_ambient":
            noise = random.choice(self.noise_wavs)
            if len(noise) >= NUM_SAMPLES:
                s = random.randint(0, len(noise) - NUM_SAMPLES)
                n_seg = noise[s : s + NUM_SAMPLES]
            else:
                n_seg = np.pad(noise, (0, NUM_SAMPLES - len(noise)), mode="wrap")
            sig_rms = float(np.sqrt(np.mean(x ** 2)) + 1e-6)
            noi_rms = float(np.sqrt(np.mean(n_seg ** 2)) + 1e-6)
            snr_db = random.uniform(10.0, 26.0)
            scale = sig_rms / (noi_rms * (10.0 ** (snr_db / 20.0)))
            x = x + n_seg * scale

        # 3. Gain perturbation (-5dB .. +5dB)
        if random.random() < 0.6:
            gain_db = random.uniform(-5.0, 5.0)
            x = x * (10.0 ** (gain_db / 20.0))

        # 4. Tiny mic floor white noise
        if random.random() < 0.3:
            x = x + np.random.normal(0.0, random.uniform(0.0005, 0.003), size=NUM_SAMPLES).astype(np.float32)

        return np.clip(x, -1.0, 1.0).astype(np.float32)

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, int, int]:
        row = self.rows[idx]
        x = self.cache[idx]
        if self.is_train:
            x = self._augment(x, row["label"])
        else:
            x = prepare_waveform_3s(x, SAMPLE_RATE, random_crop=False)

        # Standard WavLM zero-mean unit-variance waveform normalization (with gentle floor so silence stays distinguishable)
        rms = float(np.sqrt(np.mean(x ** 2)))
        if rms > 0.003:
            x_norm = (x - float(np.mean(x))) / (float(np.std(x)) + 1e-5)
        else:
            x_norm = x * 10.0  # preserve quiet floor signature
        return torch.from_numpy(x_norm.astype(np.float32)), CLASS_TO_IDX[row["label"]], idx


class WavLMEmotionTeacher(nn.Module):
    """WavLM-Base-Plus + Weighted Multi-Layer Fusion + Attentive Statistics Pooling."""

    def __init__(self, backbone_name: str = "microsoft/wavlm-base-plus", num_classes: int = 7) -> None:
        super().__init__()
        self.backbone_name = backbone_name
        self.encoder = AutoModel.from_pretrained(backbone_name, output_hidden_states=True)
        if hasattr(self.encoder, "freeze_feature_encoder"):
            self.encoder.freeze_feature_encoder()
        hidden = self.encoder.config.hidden_size
        num_layers = self.encoder.config.num_hidden_layers + 1
        self.layer_weights = nn.Parameter(torch.zeros(num_layers))
        self.attn = nn.Sequential(
            nn.Linear(hidden, 128),
            nn.Tanh(),
            nn.Linear(128, 1),
        )
        self.head = nn.Sequential(
            nn.LayerNorm(hidden * 2),
            nn.Dropout(0.25),
            nn.Linear(hidden * 2, 256),
            nn.GELU(),
            nn.Dropout(0.2),
            nn.Linear(256, num_classes),
        )

    def forward(self, wav: torch.Tensor) -> torch.Tensor:
        out = self.encoder(input_values=wav, output_hidden_states=True)
        # Weighted sum over all transformer layers
        hs = torch.stack(out.hidden_states, dim=0)  # (L, B, T, H)
        w = F.softmax(self.layer_weights, dim=0).view(-1, 1, 1, 1)
        feat = (hs * w).sum(dim=0)  # (B, T, H)

        # Attentive Statistics Pooling
        attn_w = F.softmax(self.attn(feat), dim=1)  # (B, T, 1)
        mean = (feat * attn_w).sum(dim=1)  # (B, H)
        var = ((feat - mean.unsqueeze(1)) ** 2 * attn_w).sum(dim=1)
        std = torch.sqrt(var.clamp(min=1e-6))
        pooled = torch.cat([mean, std], dim=-1)  # (B, 2H)
        return self.head(pooled)


def evaluate_predictions(rows: List[Dict[str, Any]], logits: np.ndarray) -> Dict[str, Any]:
    preds = logits.argmax(axis=1)
    y_true = np.array([CLASS_TO_IDX[r["label"]] for r in rows], dtype=np.int64)

    acc = float((preds == y_true).mean())
    macro_f1 = float(f1_score(y_true, preds, average="macro", zero_division=0))

    per_class = {}
    confusion: Dict[str, Dict[str, int]] = {}
    for i, cname in enumerate(VOICE_EMOTION_CLASSES):
        mask = y_true == i
        total_c = int(mask.sum())
        acc_c = float((preds[mask] == i).mean()) if total_c > 0 else 0.0
        per_class[cname] = {"support": total_c, "recall": round(acc_c, 4)}
        cm_row = Counter(VOICE_EMOTION_CLASSES[p] for p in preds[mask])
        confusion[cname] = dict(cm_row)

    # Real-human-only subset (CASIA + RAVDESS + ESC-50)
    real_idx = [i for i, r in enumerate(rows) if r.get("is_real_human")]
    if real_idx:
        rt = y_true[real_idx]
        rp = preds[real_idx]
        real_acc = float((rt == rp).mean())
        present_labels = sorted(set(rt.tolist()))
        real_f1 = float(f1_score(rt, rp, labels=present_labels, average="macro", zero_division=0))
    else:
        real_acc, real_f1 = 0.0, 0.0

    # Per-source accuracy
    by_source = {}
    src_groups = defaultdict(list)
    for i, r in enumerate(rows):
        src_groups[r["source"]].append(i)
    for src, idxs in sorted(src_groups.items()):
        st = y_true[idxs]
        sp = preds[idxs]
        by_source[src] = {"count": len(idxs), "acc": round(float((st == sp).mean()), 4)}

    return {
        "total": len(rows),
        "accuracy_7class": round(acc, 4),
        "macro_f1_7class": round(macro_f1, 4),
        "real_human_count": len(real_idx),
        "real_human_acc": round(real_acc, 4),
        "real_human_macro_f1": round(real_f1, 4),
        "by_source": by_source,
        "per_class": per_class,
        "confusion": confusion,
    }


@torch.no_grad()
def predict_all(model: nn.Module, loader: DataLoader, device: torch.device) -> np.ndarray:
    model.eval()
    n = len(loader.dataset)
    all_logits = np.zeros((n, len(VOICE_EMOTION_CLASSES)), dtype=np.float32)
    for wav, _, idxs in loader:
        wav = wav.to(device, non_blocking=True)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(device.type == "cuda")):
            logits = model(wav)
        all_logits[idxs.numpy()] = logits.float().cpu().numpy()
    return all_logits


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backbone", default="microsoft/wavlm-base-plus")
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--lr-backbone", type=float, default=3.5e-5)
    ap.add_argument("--lr-head", type=float, default=6e-4)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    set_seed(args.seed)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    logger.info("Training WavLM teacher on device=%s backbone=%s", device, args.backbone)

    train_rows = [json.loads(l) for l in (DATASET_DIR / "train.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    val_rows = [json.loads(l) for l in (DATASET_DIR / "val.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    noise_wavs: List[np.ndarray] = []
    for np_path in sorted((DATASET_DIR / "noise_bank").glob("*.wav")):
        arr, _ = sf.read(str(np_path), dtype="float32")
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        noise_wavs.append(arr.astype(np.float32))
    logger.info("Loaded train=%d val=%d noise_bank=%d", len(train_rows), len(val_rows), len(noise_wavs))

    train_ds = VoiceWaveformDataset(train_rows, DATASET_DIR, noise_wavs, is_train=True)
    train_eval_ds = VoiceWaveformDataset(train_rows, DATASET_DIR, [], is_train=False)
    val_ds = VoiceWaveformDataset(val_rows, DATASET_DIR, [], is_train=False)

    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True, num_workers=4, pin_memory=True, drop_last=True)
    train_eval_loader = DataLoader(train_eval_ds, batch_size=args.batch_size, shuffle=False, num_workers=4, pin_memory=True)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, num_workers=4, pin_memory=True)

    # Gentle inverse-sqrt class weights for balance
    counts = Counter(CLASS_TO_IDX[r["label"]] for r in train_rows)
    weights = torch.tensor(
        [1.0 / math.sqrt(max(counts[i], 1)) for i in range(len(VOICE_EMOTION_CLASSES))],
        dtype=torch.float32,
        device=device,
    )
    weights = weights / weights.mean()
    criterion = nn.CrossEntropyLoss(weight=weights, label_smoothing=0.05)

    model = WavLMEmotionTeacher(args.backbone, num_classes=len(VOICE_EMOTION_CLASSES)).to(device)
    backbone_params = [p for n, p in model.named_parameters() if n.startswith("encoder.") and p.requires_grad]
    head_params = [p for n, p in model.named_parameters() if not n.startswith("encoder.") and p.requires_grad]

    optimizer = torch.optim.AdamW(
        [
            {"params": backbone_params, "lr": args.lr_backbone, "weight_decay": 0.01},
            {"params": head_params, "lr": args.lr_head, "weight_decay": 0.01},
        ]
    )
    total_steps = args.epochs * len(train_loader)
    warmup_steps = max(1, len(train_loader))

    def lr_lambda(step: int) -> float:
        if step < warmup_steps:
            return float(step + 1) / float(warmup_steps)
        prog = (step - warmup_steps) / max(1, total_steps - warmup_steps)
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * prog))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)

    best_score = -1.0
    best_metrics: Dict[str, Any] = {}
    t0 = time.time()

    for epoch in range(1, args.epochs + 1):
        model.train()
        ep_loss = 0.0
        n_batches = 0
        et0 = time.time()
        for wav, labels, _ in train_loader:
            wav = wav.to(device, non_blocking=True)
            labels = labels.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(device.type == "cuda")):
                logits = model(wav)
                loss = criterion(logits, labels)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            ep_loss += float(loss.item())
            n_batches += 1

        val_logits = predict_all(model, val_loader, device)
        metrics = evaluate_predictions(val_rows, val_logits)
        # Combined selection metric: 60% overall macro-F1 + 40% real-human macro-F1
        score = 0.6 * metrics["macro_f1_7class"] + 0.4 * metrics["real_human_macro_f1"]
        logger.info(
            "Epoch %02d/%02d | loss=%.4f | val_acc=%.4f val_f1=%.4f | real_acc=%.4f real_f1=%.4f | %.1fs",
            epoch,
            args.epochs,
            ep_loss / max(1, n_batches),
            metrics["accuracy_7class"],
            metrics["macro_f1_7class"],
            metrics["real_human_acc"],
            metrics["real_human_macro_f1"],
            time.time() - et0,
        )
        if score > best_score:
            best_score = score
            best_metrics = dict(metrics, best_epoch=epoch, backbone=args.backbone)
            torch.save(
                {
                    "backbone": args.backbone,
                    "classes": VOICE_EMOTION_CLASSES,
                    "state_dict": model.state_dict(),
                    "metrics": best_metrics,
                },
                OUT_DIR / "best_teacher.pt",
            )

    best_metrics["train_sec"] = round(time.time() - t0, 1)
    logger.info("Loading best teacher (epoch %d) to export distillation soft logits...", best_metrics["best_epoch"])
    ckpt = torch.load(OUT_DIR / "best_teacher.pt", map_location=device, weights_only=False)
    model.load_state_dict(ckpt["state_dict"])

    train_logits = predict_all(model, train_eval_loader, device)
    val_logits = predict_all(model, val_loader, device)
    np.savez_compressed(
        OUT_DIR / "teacher_soft_logits.npz",
        train_logits=train_logits,
        val_logits=val_logits,
        train_paths=np.array([r["path"] for r in train_rows]),
        val_paths=np.array([r["path"] for r in val_rows]),
    )
    (OUT_DIR / "eval_teacher.json").write_text(json.dumps(best_metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("=== TEACHER COMPLETE ===\n%s", json.dumps(best_metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
