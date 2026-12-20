#!/usr/bin/env python3
"""在华硕 GX10 上通过知识蒸馏训练松果 CAM 离线 7 类声音情绪轻量 ONNX 模型 (voice_emotion_edge_v1.onnx).

特性：
- 教师模型：GX10 微调后的 WavLM-Base-Plus 软标签 logits（KL 蒸馏 + 硬标签交叉熵）
- 学生模型：MobileNetV2 (3 通道 Log-Mel + Norm-Log-Mel + Delta, 输入 1x3x64x126)，纯 Conv+BN+ReLU6
- 数据增强：真实车内背景噪混音 + SpecAugment（频率/时间遮挡）+ 音量与轻度变速抖动
- 产物：
  1) assets/edge_models/voice_emotion_edge_v1.onnx（~8.5MB，松果 CAM onnxruntime 单次推理 ~30-60ms）
  2) assets/edge_models/voice_emotion_edge_v1.json（完整元信息、评测指标、混淆矩阵、PyTorch/ORT 误差校验）
  3) assets/edge_models/voice_demo_samples/（7 类真实留出验证样本，用于一键现场验证演示）
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import random
import shutil
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import onnxruntime as ort
import soundfile as sf
import torch
import torch.nn as nn
import torch.nn.functional as F
from sklearn.metrics import f1_score
from torch.utils.data import DataLoader, Dataset
from torchvision import models

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from robot_ai.brain.voice_emotion_schema import (  # noqa: E402
    CLASS_TO_IDX,
    EMOTION_REACTIONS,
    FMAX,
    FMIN,
    HOP_LENGTH,
    N_FFT,
    N_MELS,
    NUM_FRAMES,
    NUM_SAMPLES,
    SAMPLE_RATE,
    VOICE_EMOTION_CLASSES,
    extract_logmel_3ch,
    prepare_waveform_3s,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("train_voice_edge")

DATASET_DIR = ROOT / "training" / "voice_dataset_v1"
TEACHER_DIR = ROOT / "training" / "outputs" / "voice_emotion_teacher_wavlm"
OUT_DIR = ROOT / "training" / "outputs" / "voice_emotion_edge"
EDGE_ASSETS_DIR = ROOT / "assets" / "edge_models"


def set_seed(seed: int = 42) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


class VoiceMelDistillDataset(Dataset):
    def __init__(
        self,
        rows: List[Dict[str, Any]],
        teacher_logits: np.ndarray,
        dataset_dir: Path,
        noise_wavs: List[np.ndarray],
        is_train: bool = True,
    ) -> None:
        self.rows = rows
        self.teacher_logits = teacher_logits.astype(np.float32)
        self.noise_wavs = noise_wavs
        self.is_train = is_train
        self.wav_cache: List[np.ndarray] = []
        self.val_mel_cache: List[np.ndarray] = []
        for r in rows:
            data, _ = sf.read(str(dataset_dir / r["path"]), dtype="float32")
            if data.ndim > 1:
                data = data.mean(axis=1)
            arr = data.astype(np.float32)
            self.wav_cache.append(arr)
            if not is_train:
                w3 = prepare_waveform_3s(arr, SAMPLE_RATE, random_crop=False)
                self.val_mel_cache.append(extract_logmel_3ch(w3))

    def __len__(self) -> int:
        return len(self.rows)

    def _spec_augment(self, feat: np.ndarray) -> np.ndarray:
        feat = feat.copy()
        _, n_mels, n_frames = feat.shape
        # Frequency masking (1~2 bands)
        for _ in range(random.randint(1, 2)):
            f = random.randint(2, 8)
            f0 = random.randint(0, max(0, n_mels - f))
            feat[:, f0 : f0 + f, :] = 0.0
        # Time masking (1~2 segments)
        for _ in range(random.randint(1, 2)):
            t = random.randint(4, 16)
            t0 = random.randint(0, max(0, n_frames - t))
            feat[:, :, t0 : t0 + t] = 0.0
        return feat

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, int, torch.Tensor, int]:
        row = self.rows[idx]
        if not self.is_train:
            feat = self.val_mel_cache[idx]
        else:
            x = self.wav_cache[idx]
            if random.random() < 0.35 and len(x) > 4000:
                rate = random.uniform(0.93, 1.07)
                new_len = max(1600, int(len(x) / rate))
                xi = np.linspace(0, len(x) - 1, new_len, dtype=np.float32)
                x = np.interp(xi, np.arange(len(x), dtype=np.float32), x).astype(np.float32)
            x = prepare_waveform_3s(x, SAMPLE_RATE, random_crop=True)
            if self.noise_wavs and random.random() < 0.55 and row["label"] != "neutral_ambient":
                noise = random.choice(self.noise_wavs)
                if len(noise) >= NUM_SAMPLES:
                    s = random.randint(0, len(noise) - NUM_SAMPLES)
                    n_seg = noise[s : s + NUM_SAMPLES]
                else:
                    n_seg = np.pad(noise, (0, NUM_SAMPLES - len(noise)), mode="wrap")
                sig_rms = float(np.sqrt(np.mean(x ** 2)) + 1e-6)
                noi_rms = float(np.sqrt(np.mean(n_seg ** 2)) + 1e-6)
                snr_db = random.uniform(10.0, 26.0)
                x = x + n_seg * (sig_rms / (noi_rms * (10.0 ** (snr_db / 20.0))))
            if random.random() < 0.65:
                x = x * (10.0 ** (random.uniform(-6.0, 6.0) / 20.0))
            x = np.clip(x, -1.0, 1.0).astype(np.float32)
            feat = extract_logmel_3ch(x)
            if random.random() < 0.55:
                feat = self._spec_augment(feat)

        return (
            torch.from_numpy(feat),
            CLASS_TO_IDX[row["label"]],
            torch.from_numpy(self.teacher_logits[idx]),
            idx,
        )


def build_edge_student(num_classes: int = 7) -> nn.Module:
    try:
        m = models.mobilenet_v2(weights=models.MobileNet_V2_Weights.IMAGENET1K_V1)
    except Exception:
        logger.warning("Pretrained MobileNetV2 weights unavailable, falling back to random init")
        m = models.mobilenet_v2(weights=None)
    in_f = m.classifier[1].in_features
    m.classifier = nn.Sequential(
        nn.Dropout(0.25),
        nn.Linear(in_f, num_classes),
    )
    return m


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
        confusion[cname] = dict(Counter(VOICE_EMOTION_CLASSES[p] for p in preds[mask]))

    real_idx = [i for i, r in enumerate(rows) if r.get("is_real_human")]
    if real_idx:
        rt = y_true[real_idx]
        rp = preds[real_idx]
        real_acc = float((rt == rp).mean())
        present = sorted(set(rt.tolist()))
        real_f1 = float(f1_score(rt, rp, labels=present, average="macro", zero_division=0))
    else:
        real_acc, real_f1 = 0.0, 0.0

    by_source = {}
    src_groups = defaultdict(list)
    for i, r in enumerate(rows):
        src_groups[r["source"]].append(i)
    for src, idxs in sorted(src_groups.items()):
        by_source[src] = {"count": len(idxs), "acc": round(float((y_true[idxs] == preds[idxs]).mean()), 4)}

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


def export_demo_samples(val_rows: List[Dict[str, Any]], val_logits: np.ndarray) -> List[Dict[str, Any]]:
    """从留出验证集挑出 7 类高置信度代表性音频，优先中文真声/场景句，供一键现场演示."""
    demo_dir = EDGE_ASSETS_DIR / "voice_demo_samples"
    demo_dir.mkdir(parents=True, exist_ok=True)
    probs = torch.softmax(torch.from_numpy(val_logits), dim=-1).numpy()
    chosen = []
    for ci, cname in enumerate(VOICE_EMOTION_CLASSES):
        cands = []
        for idx, r in enumerate(val_rows):
            if r["label"] != cname:
                continue
            p = float(probs[idx, ci])
            pred_ok = int(val_logits[idx].argmax()) == ci
            # Prefer Chinese real (CASIA) -> Chinese driving prosodic -> ESC50/RAVDESS
            src_rank = 3 if r["source"] == "casia_zh_real" else (2 if r["source"] == "zh_driving_prosodic" else 1)
            cands.append((pred_ok, src_rank, p, idx, r))
        cands.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
        if cands:
            _, _, p, _, r = cands[0]
            dst = demo_dir / f"{cname}.wav"
            shutil.copy2(DATASET_DIR / r["path"], dst)
            chosen.append({
                "emotion": cname,
                "zh_label": EMOTION_REACTIONS[cname]["zh_label"],
                "file": f"{cname}.wav",
                "source": r["source"],
                "val_prob": round(p, 4),
            })
    (demo_dir / "manifest.json").write_text(json.dumps(chosen, ensure_ascii=False, indent=2), encoding="utf-8")
    return chosen


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=36)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--lr", type=float, default=8e-4)
    ap.add_argument("--kd-alpha", type=float, default=0.55)
    ap.add_argument("--kd-temp", type=float, default=3.0)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    set_seed(args.seed)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    EDGE_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    train_rows = [json.loads(l) for l in (DATASET_DIR / "train.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    val_rows = [json.loads(l) for l in (DATASET_DIR / "val.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    npz = np.load(TEACHER_DIR / "teacher_soft_logits.npz")
    train_t_logits = npz["train_logits"]
    val_t_logits = npz["val_logits"]
    teacher_eval = json.loads((TEACHER_DIR / "eval_teacher.json").read_text(encoding="utf-8"))

    noise_wavs = []
    for np_path in sorted((DATASET_DIR / "noise_bank").glob("*.wav")):
        arr, _ = sf.read(str(np_path), dtype="float32")
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        noise_wavs.append(arr.astype(np.float32))

    train_ds = VoiceMelDistillDataset(train_rows, train_t_logits, DATASET_DIR, noise_wavs, is_train=True)
    val_ds = VoiceMelDistillDataset(val_rows, val_t_logits, DATASET_DIR, [], is_train=False)
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True, num_workers=6, pin_memory=True, drop_last=True)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size, shuffle=False, num_workers=4, pin_memory=True)

    counts = Counter(CLASS_TO_IDX[r["label"]] for r in train_rows)
    weights = torch.tensor(
        [1.0 / math.sqrt(max(counts[i], 1)) for i in range(len(VOICE_EMOTION_CLASSES))],
        dtype=torch.float32,
        device=device,
    )
    weights = weights / weights.mean()
    ce_loss_fn = nn.CrossEntropyLoss(weight=weights, label_smoothing=0.04)

    model = build_edge_student(len(VOICE_EMOTION_CLASSES)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=2e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=1e-5)

    best_score = -1.0
    best_metrics: Dict[str, Any] = {}
    best_val_logits = None
    t0 = time.time()

    for epoch in range(1, args.epochs + 1):
        model.train()
        ep_loss = 0.0
        n_b = 0
        for feat, y, t_logits, _ in train_loader:
            feat = feat.to(device, non_blocking=True)
            y = y.to(device, non_blocking=True)
            t_logits = t_logits.to(device, non_blocking=True)

            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(device.type == "cuda")):
                s_logits = model(feat)
                loss_ce = ce_loss_fn(s_logits, y)
                T = args.kd_temp
                loss_kd = F.kl_div(
                    F.log_softmax(s_logits / T, dim=-1),
                    F.softmax(t_logits / T, dim=-1),
                    reduction="batchmean",
                ) * (T * T)
                loss = args.kd_alpha * loss_kd + (1.0 - args.kd_alpha) * loss_ce
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            optimizer.step()
            ep_loss += float(loss.item())
            n_b += 1
        scheduler.step()

        model.eval()
        val_logits = np.zeros((len(val_rows), len(VOICE_EMOTION_CLASSES)), dtype=np.float32)
        with torch.no_grad():
            for feat, _, _, idxs in val_loader:
                feat = feat.to(device, non_blocking=True)
                out = model(feat)
                val_logits[idxs.numpy()] = out.float().cpu().numpy()

        metrics = evaluate_predictions(val_rows, val_logits)
        score = 0.6 * metrics["macro_f1_7class"] + 0.4 * metrics["real_human_macro_f1"]
        if epoch % 4 == 0 or epoch == 1 or score > best_score:
            logger.info(
                "Edge Epoch %02d/%02d | loss=%.4f | val_acc=%.4f val_f1=%.4f | real_acc=%.4f real_f1=%.4f",
                epoch,
                args.epochs,
                ep_loss / max(1, n_b),
                metrics["accuracy_7class"],
                metrics["macro_f1_7class"],
                metrics["real_human_acc"],
                metrics["real_human_macro_f1"],
            )
        if score > best_score:
            best_score = score
            best_metrics = dict(metrics, best_epoch=epoch, arch="mobilenet_v2_mel3ch_kd")
            best_val_logits = val_logits.copy()
            torch.save(model.state_dict(), OUT_DIR / "best_edge_student.pt")

    best_metrics["train_sec"] = round(time.time() - t0, 1)

    # Export static ONNX (opset 11/13, embedded weights, no external .data file!)
    model.load_state_dict(torch.load(OUT_DIR / "best_edge_student.pt", map_location="cpu", weights_only=True))
    model.cpu().eval()
    dummy = torch.randn(1, 3, N_MELS, NUM_FRAMES, dtype=torch.float32)
    onnx_path = OUT_DIR / "voice_emotion_edge_v1.onnx"
    torch.onnx.export(
        model,
        dummy,
        str(onnx_path),
        input_names=["mel_3ch"],
        output_names=["logits"],
        opset_version=13,
        do_constant_folding=True,
        dynamo=False,
    )

    # Verify ONNXRuntime numerical consistency vs PyTorch
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    in_name = sess.get_inputs()[0].name
    max_diff = 0.0
    for k in range(min(20, len(val_ds))):
        feat_t, _, _, _ = val_ds[k]
        inp = feat_t.unsqueeze(0)
        with torch.no_grad():
            pt_out = model(inp).numpy()
        ort_out = sess.run(None, {in_name: inp.numpy()})[0]
        max_diff = max(max_diff, float(np.max(np.abs(pt_out - ort_out))))

    shutil.copy2(onnx_path, EDGE_ASSETS_DIR / "voice_emotion_edge_v1.onnx")
    demo_manifest = export_demo_samples(val_rows, best_val_logits)

    meta = {
        "model_file": "voice_emotion_edge_v1.onnx",
        "size_mb": round(onnx_path.stat().st_size / (1024 * 1024), 2),
        "arch": "mobilenet_v2_mel3ch_kd",
        "teacher_backbone": teacher_eval.get("backbone", "microsoft/wavlm-base-plus"),
        "input_shape": [1, 3, N_MELS, NUM_FRAMES],
        "audio_params": {
            "sample_rate": SAMPLE_RATE,
            "window_sec": 3.0,
            "num_samples": NUM_SAMPLES,
            "n_fft": N_FFT,
            "hop_length": HOP_LENGTH,
            "n_mels": N_MELS,
            "fmin": FMIN,
            "fmax": FMAX,
            "num_frames": NUM_FRAMES,
        },
        "classes": VOICE_EMOTION_CLASSES,
        "reactions": EMOTION_REACTIONS,
        "ort_max_diff": round(max_diff, 7),
        "edge_metrics": best_metrics,
        "teacher_metrics": {
            "accuracy_7class": teacher_eval.get("accuracy_7class"),
            "macro_f1_7class": teacher_eval.get("macro_f1_7class"),
            "real_human_acc": teacher_eval.get("real_human_acc"),
            "real_human_macro_f1": teacher_eval.get("real_human_macro_f1"),
        },
        "demo_samples": demo_manifest,
    }
    meta_txt = json.dumps(meta, ensure_ascii=False, indent=2)
    (OUT_DIR / "voice_emotion_edge_v1.json").write_text(meta_txt, encoding="utf-8")
    (EDGE_ASSETS_DIR / "voice_emotion_edge_v1.json").write_text(meta_txt, encoding="utf-8")
    logger.info("=== EDGE ONNX EXPORT COMPLETE (size=%.2fMB, ort_max_diff=%.2e) ===\n%s", meta["size_mb"], max_diff, json.dumps(best_metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
