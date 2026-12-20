"""车载驾驶员声音情绪与声学感知统一协议 + 跨平台确定性特征提取器.

GX10 训练端、GX10 推理服务、Mac 表情联动台、松果 CAM 离线 ONNX 共同复用此文件，
确保 7 类标签、3 通道 Log-Mel 特征、团子 17 态表情与 ESP32 8 态灯光映射 100% 一致。
"""

from __future__ import annotations

import io
import math
import random
import struct
import wave
from typing import Any, Dict, List, Optional, Tuple

try:
    import numpy as np
except ImportError:  # pragma: no cover - optional on host environments without numpy
    np = None  # type: ignore[assignment]


def _require_numpy() -> Any:
    if np is None:
        raise RuntimeError("numpy_unavailable_on_host")
    return np

SAMPLE_RATE = 16000
WINDOW_SEC = 3.0
NUM_SAMPLES = int(SAMPLE_RATE * WINDOW_SEC)  # 48000
N_FFT = 512
HOP_LENGTH = 384  # 24ms hop -> 126 frames for 48000 samples (centered)
N_MELS = 64
FMIN = 50.0
FMAX = 7600.0
NUM_FRAMES = 126

VOICE_EMOTION_CLASSES: List[str] = [
    "happy",
    "angry_stress",
    "sad",
    "tired_yawn",
    "surprised_alert",
    "confused_question",
    "neutral_ambient",
]
CLASS_TO_IDX: Dict[str, int] = {c: i for i, c in enumerate(VOICE_EMOTION_CLASSES)}

# 每个感知类别的完整联动映射：团子表情 (完整版表情.html) + ESP32 灯光动作 (action.c) + 团子中文回应
EMOTION_REACTIONS: Dict[str, Dict[str, Any]] = {
    "happy": {
        "zh_label": "开心愉悦",
        "tuanzi_state": "happy",
        "alt_tuanzi_state": "excited",
        "esp_cmd": "HAPPY",
        "starcone_emotion": "happy",
        "light_rgb": [0, 200, 60],
        "light_mode": "solid",
        "priority": 2,
        "min_confidence": 0.45,
        "replies": [
            "听你声音这么开心，我也跟着高兴起来啦！一路好心情！",
            "哇，今天心情不错呀！团子陪你开开心心一路顺风！",
            "哈哈，听到你笑我就放心了，注意看路保持好心情哦！",
        ],
    },
    "angry_stress": {
        "zh_label": "烦躁路怒",
        "tuanzi_state": "moku",
        "alt_tuanzi_state": "moku",
        "esp_cmd": "MOKU",
        "starcone_emotion": "moku",
        "light_rgb": [255, 160, 40],
        "light_mode": "blink",
        "priority": 4,
        "min_confidence": 0.48,
        "replies": [
            "消消气消消气，我陪你敲木鱼积功德，不跟前车置气！",
            "深呼吸一下，安全第一，团子帮你把烦心事都敲走！",
            "别上火别上火，慢一点稳一点，平平安安到家最重要！",
        ],
    },
    "sad": {
        "zh_label": "低落叹气",
        "tuanzi_state": "sad",
        "alt_tuanzi_state": "love",
        "esp_cmd": "SAD",
        "starcone_emotion": "sad",
        "light_rgb": [0, 80, 220],
        "light_mode": "breathe",
        "priority": 3,
        "min_confidence": 0.46,
        "replies": [
            "听起来有点累、不太开心，我一直陪着你，别给自己太大压力。",
            "辛苦啦，要不要放首舒缓的音乐，我安静陪你开一段？",
            "抱抱你，不管遇到什么事，先平平安安开回家歇一歇吧。",
        ],
    },
    "tired_yawn": {
        "zh_label": "困倦哈欠",
        "tuanzi_state": "drowsy",
        "alt_tuanzi_state": "drowsy",
        "esp_cmd": "DROWSY",
        "starcone_emotion": "drowsy",
        "light_rgb": [255, 180, 0],
        "light_mode": "blink",
        "priority": 5,
        "min_confidence": 0.45,
        "replies": [
            "听到你有点犯困啦！打起精神，要不要我帮你找最近的服务区歇十分钟？",
            "困意上来了可别硬撑，开一点车窗吹吹风，安全第一！",
            "精神提起来！团子给你亮提神灯，坚持不住一定要靠边休息哦！",
        ],
    },
    "surprised_alert": {
        "zh_label": "惊呼预警",
        "tuanzi_state": "surprised",
        "alt_tuanzi_state": "obstacle",
        "esp_cmd": "OBSTACLE",
        "starcone_emotion": "surprised",
        "light_rgb": [255, 40, 40],
        "light_mode": "blink",
        "priority": 6,
        "min_confidence": 0.50,
        "replies": [
            "小心！发生什么情况了？稳住方向盘，注意观察周围！",
            "吓我一跳！注意保持车距，减速慢行看清前方！",
            "警惕！听到异常动静了，请务必注意行车安全！",
        ],
    },
    "confused_question": {
        "zh_label": "疑惑提问",
        "tuanzi_state": "confused",
        "alt_tuanzi_state": "thinking",
        "esp_cmd": "THINK",
        "starcone_emotion": "confused",
        "light_rgb": [255, 180, 0],
        "light_mode": "solid",
        "priority": 2,
        "min_confidence": 0.46,
        "replies": [
            "怎么啦？听你语气有点疑惑，直接问我就好！",
            "嗯？是不是在找路或者有什么不确定？需要我帮你查一下吗？",
            "别着急，有什么问题随时告诉我，团子帮你看看！",
        ],
    },
    "neutral_ambient": {
        "zh_label": "平静待机",
        "tuanzi_state": "idle",
        "alt_tuanzi_state": "listening",
        "esp_cmd": "IDLE",
        "starcone_emotion": "neutral",
        "light_rgb": [0, 120, 200],
        "light_mode": "breathe",
        "priority": 1,
        "min_confidence": 0.0,
        "replies": [
            "",
        ],
    },
}


# ---------------------------------------------------------------------------
# 纯 numpy 确定性 Mel 频谱提取（跨 GX10 / Mac / 松果 CAM 零依赖差异）
# ---------------------------------------------------------------------------

_MEL_BASIS_CACHE: Optional[np.ndarray] = None
_HANN_WIN_CACHE: Optional[np.ndarray] = None


def _hz_to_mel(hz: np.ndarray) -> np.ndarray:
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: np.ndarray) -> np.ndarray:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def get_mel_basis() -> np.ndarray:
    _require_numpy()
    global _MEL_BASIS_CACHE
    if _MEL_BASIS_CACHE is not None:
        return _MEL_BASIS_CACHE

    n_freqs = N_FFT // 2 + 1
    fft_freqs = np.linspace(0.0, SAMPLE_RATE / 2.0, n_freqs, dtype=np.float32)
    mel_min = _hz_to_mel(np.array([FMIN], dtype=np.float32))[0]
    mel_max = _hz_to_mel(np.array([FMAX], dtype=np.float32))[0]
    mel_pts = np.linspace(mel_min, mel_max, N_MELS + 2, dtype=np.float32)
    hz_pts = _mel_to_hz(mel_pts)

    basis = np.zeros((N_MELS, n_freqs), dtype=np.float32)
    for m in range(N_MELS):
        f_left, f_center, f_right = hz_pts[m], hz_pts[m + 1], hz_pts[m + 2]
        up = (fft_freqs - f_left) / max(f_center - f_left, 1e-6)
        down = (f_right - fft_freqs) / max(f_right - f_center, 1e-6)
        tri = np.maximum(0.0, np.minimum(up, down))
        # Slaney area normalization
        enorm = 2.0 / max(f_right - f_left, 1e-6)
        basis[m] = tri * enorm
    _MEL_BASIS_CACHE = basis
    return basis


def get_hann_window() -> np.ndarray:
    _require_numpy()
    global _HANN_WIN_CACHE
    if _HANN_WIN_CACHE is None:
        _HANN_WIN_CACHE = np.hanning(N_FFT).astype(np.float32)
    return _HANN_WIN_CACHE


def resample_linear(wav: np.ndarray, orig_sr: int, target_sr: int = SAMPLE_RATE) -> np.ndarray:
    """无依赖线性重采样（若已有 scipy/librosa 可在训练脚本用更高阶重采样，部署端零依赖兜底）."""
    _require_numpy()
    wav = np.asarray(wav, dtype=np.float32).reshape(-1)
    if orig_sr == target_sr or len(wav) == 0:
        return wav
    new_len = max(1, int(round(len(wav) * target_sr / float(orig_sr))))
    x_old = np.linspace(0.0, 1.0, len(wav), dtype=np.float32)
    x_new = np.linspace(0.0, 1.0, new_len, dtype=np.float32)
    return np.interp(x_new, x_old, wav).astype(np.float32)


def decode_wav_bytes(raw_bytes: bytes) -> Tuple[np.ndarray, int]:
    """纯标准库解码 PCM WAV（支持 8/16/24/32-bit mono/stereo）."""
    _require_numpy()
    with wave.open(io.BytesIO(raw_bytes), "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        nframes = wf.getnframes()
        frames = wf.readframes(nframes)

    if sw == 2:
        arr = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    elif sw == 1:
        arr = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sw == 4:
        arr = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif sw == 3:
        raw_u8 = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3)
        signed = (
            raw_u8[:, 0].astype(np.int32)
            | (raw_u8[:, 1].astype(np.int32) << 8)
            | (raw_u8[:, 2].astype(np.int32) << 16)
        )
        signed = np.where(signed >= 0x800000, signed - 0x1000000, signed)
        arr = signed.astype(np.float32) / 8388608.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sw}")

    if nch > 1:
        arr = arr.reshape(-1, nch).mean(axis=1)
    return arr.astype(np.float32), int(sr)


def encode_wav_bytes(wav: np.ndarray, sr: int = SAMPLE_RATE) -> bytes:
    """将 float32 [-1, 1] 音频编码为 16-bit mono PCM WAV 字节."""
    _require_numpy()
    clipped = np.clip(np.asarray(wav, dtype=np.float32).reshape(-1), -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def prepare_waveform_3s(wav: np.ndarray, sr: int = SAMPLE_RATE, random_crop: bool = False) -> np.ndarray:
    """统一为 16kHz、3.0s (48000 samples) float32 波形：去直流、活跃段居中裁剪/零填充."""
    _require_numpy()
    x = np.asarray(wav, dtype=np.float32).reshape(-1)
    if sr != SAMPLE_RATE:
        x = resample_linear(x, sr, SAMPLE_RATE)
    if len(x) == 0:
        return np.zeros(NUM_SAMPLES, dtype=np.float32)

    x = x - float(np.mean(x))
    x = np.clip(x, -1.0, 1.0)

    if len(x) > NUM_SAMPLES:
        if random_crop:
            start = random.randint(0, len(x) - NUM_SAMPLES)
        else:
            # 寻找能量最高窗口中心，避免切掉关键语音段
            step = 1600
            best_s, best_e = 0, -1.0
            for s in range(0, len(x) - NUM_SAMPLES + 1, step):
                e = float(np.mean(x[s : s + NUM_SAMPLES] ** 2))
                if e > best_e:
                    best_e = e
                    best_s = s
            start = best_s
        x = x[start : start + NUM_SAMPLES]
    elif len(x) < NUM_SAMPLES:
        pad_total = NUM_SAMPLES - len(x)
        if random_crop:
            pad_left = random.randint(0, pad_total)
        else:
            pad_left = pad_total // 2
        pad_right = pad_total - pad_left
        x = np.pad(x, (pad_left, pad_right), mode="constant")

    return x.astype(np.float32)


def extract_logmel_3ch(wav_3s: np.ndarray) -> np.ndarray:
    """提取 (3, 64, 126) float32 特征张量：
    - Ch0: 全局归一化 Log-Mel（保留响度/静音/爆发声学信息）
    - Ch1: 单条实例归一化 Log-Mel（保留音高/语调/共振峰，抗麦克风增益差异）
    - Ch2: 时域一阶差分 Delta（捕捉语调升降、突发冲击与拖长哈欠节奏）
    """
    _require_numpy()
    x = np.asarray(wav_3s, dtype=np.float32).reshape(-1)
    if len(x) != NUM_SAMPLES:
        x = prepare_waveform_3s(x, SAMPLE_RATE, random_crop=False)

    # Centered padding to get exact 126 frames for 48000 samples (hop=384, n_fft=512)
    pad = N_FFT // 2
    x_pad = np.pad(x, (pad, pad), mode="reflect")
    win = get_hann_window()
    n_frames = 1 + (len(x_pad) - N_FFT) // HOP_LENGTH
    # Vectorized framing via stride_tricks
    stride = x_pad.strides[0]
    frames = np.lib.stride_tricks.as_strided(
        x_pad,
        shape=(n_frames, N_FFT),
        strides=(HOP_LENGTH * stride, stride),
    ).copy()
    frames *= win[None, :]

    spec = np.fft.rfft(frames, n=N_FFT, axis=1)
    power = (spec.real ** 2 + spec.imag ** 2).astype(np.float32)  # (T, F)
    mel = np.matmul(get_mel_basis(), power.T)  # (64, T)

    if mel.shape[1] >= NUM_FRAMES:
        mel = mel[:, :NUM_FRAMES]
    else:
        mel = np.pad(mel, ((0, 0), (0, NUM_FRAMES - mel.shape[1])), mode="edge")

    log_mel = np.log(mel + 1e-6).astype(np.float32)  # roughly [-13.8, +4]

    # Ch0: Global fixed scaling (preserves absolute loudness)
    ch0 = (log_mel + 7.0) / 4.0

    # Ch1: Per-clip normalized (preserves prosody & harmonics)
    mean = float(np.mean(log_mel))
    std = float(np.std(log_mel)) + 1e-5
    ch1 = (log_mel - mean) / std

    # Ch2: Temporal delta of Ch1
    ch2 = np.zeros_like(ch1)
    ch2[:, 1:-1] = 0.5 * (ch1[:, 2:] - ch1[:, :-2])
    ch2[:, 0] = ch1[:, 1] - ch1[:, 0]
    ch2[:, -1] = ch1[:, -1] - ch1[:, -2]

    feat = np.stack([ch0, ch1, ch2], axis=0).astype(np.float32)
    return feat


def compute_audio_stats(wav: np.ndarray) -> Dict[str, float]:
    """计算音频能量与活跃度，用于静音门限防误触."""
    _require_numpy()
    x = np.asarray(wav, dtype=np.float32).reshape(-1)
    if len(x) == 0:
        return {"rms": 0.0, "peak": 0.0, "rms_db": -100.0, "duration_sec": 0.0}
    rms = float(np.sqrt(np.mean(x ** 2)) + 1e-12)
    peak = float(np.max(np.abs(x)))
    rms_db = 20.0 * math.log10(max(rms, 1e-6))
    return {
        "rms": round(rms, 5),
        "peak": round(peak, 5),
        "rms_db": round(rms_db, 2),
        "duration_sec": round(len(x) / float(SAMPLE_RATE), 3),
    }


def build_reaction_payload(
    probs: Dict[str, float],
    rms_db: float = -25.0,
    silence_db_threshold: float = -46.0,
    engine: str = "gx10_wavlm",
    latency_ms: float = 0.0,
    reply_index: Optional[int] = None,
) -> Dict[str, Any]:
    """将 7 类概率分布转化为团子完整动作/表情/灯光/语音回应载荷."""
    ranked = sorted(probs.items(), key=lambda kv: kv[1], reverse=True)
    top_cls, top_prob = ranked[0]

    # 极低音量静音门限：强制归为平静待机，避免底噪乱切表情
    if rms_db < silence_db_threshold:
        final_cls = "neutral_ambient"
        final_conf = max(float(probs.get("neutral_ambient", 0.5)), 0.85)
        triggered = False
        reason = f"silence_gate({rms_db:.1f}dB < {silence_db_threshold:.1f}dB)"
    else:
        meta = EMOTION_REACTIONS[top_cls]
        min_conf = float(meta.get("min_confidence", 0.45))
        if top_cls != "neutral_ambient" and top_prob < min_conf:
            final_cls = "neutral_ambient"
            final_conf = float(top_prob)
            triggered = False
            reason = f"below_threshold({top_cls}:{top_prob:.2f} < {min_conf:.2f})"
        else:
            final_cls = top_cls
            final_conf = float(top_prob)
            triggered = final_cls != "neutral_ambient"
            reason = "matched"

    info = EMOTION_REACTIONS[final_cls]
    # 高置信度惊呼预警升级为 obstacle 表情
    tuanzi_state = info["tuanzi_state"]
    if final_cls == "surprised_alert" and final_conf >= 0.78:
        tuanzi_state = info["alt_tuanzi_state"]
    elif final_cls == "happy" and final_conf >= 0.85:
        tuanzi_state = info["alt_tuanzi_state"]

    replies = [r for r in info["replies"] if r]
    if replies:
        idx = (reply_index % len(replies)) if reply_index is not None else random.randrange(len(replies))
        reply_text = replies[idx]
    else:
        reply_text = ""

    return {
        "ok": True,
        "emotion": final_cls,
        "zh_label": info["zh_label"],
        "confidence": round(final_conf, 4),
        "raw_top_emotion": top_cls,
        "raw_top_confidence": round(float(top_prob), 4),
        "triggered": triggered,
        "reason": reason,
        "tuanzi_state": tuanzi_state,
        "esp_cmd": info["esp_cmd"],
        "starcone_emotion": info["starcone_emotion"],
        "light_rgb": info["light_rgb"],
        "light_mode": info["light_mode"],
        "priority": info["priority"],
        "reply_text": reply_text,
        "probs": {k: round(float(v), 4) for k, v in probs.items()},
        "top3": [{"emotion": k, "zh_label": EMOTION_REACTIONS[k]["zh_label"], "prob": round(float(v), 4)} for k, v in ranked[:3]],
        "rms_db": round(float(rms_db), 2),
        "engine": engine,
        "latency_ms": round(float(latency_ms), 1),
    }
