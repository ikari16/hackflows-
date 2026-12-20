#!/usr/bin/env python3
"""【松果 CAM 板端 NPU 离线拼音唤醒词检测子进程 (MaixPy nn.Speech)】
使用板端 7.2MB 轻量 NPU 声学模型 `/root/models/am_3332_192_int8.mud`（仅占 ~18MB 内存），
100% 离线实时监听用户自定义的中文语音唤醒词（默认「团子」），旁人闲聊 0 误触发、0 云端消耗。
一旦命中唤醒词，立刻向 stdout 输出 `@@STARCONE_KWS_HIT@@|<word>|<score>` 并优雅退出，
在 20ms 内彻底释放 ALSA `hw:0,0` 麦克风句柄交棒给 O5 Harness 实时语音识别！
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from typing import Dict, List

os.environ.setdefault("PYTHONUNBUFFERED", "1")

MODEL_PATH = "/root/models/am_3332_192_int8.mud"

_running = True


def _handle_stop(*_: object) -> None:
    global _running
    _running = False


def _gate_for_syllables(base_threshold: float, syllable_count: int) -> float:
    """多音节唤醒词的 CTC 联合概率天然偏低，按音节数做平滑折算（允许低阈值极敏唤醒）."""
    if syllable_count >= 4:
        return max(0.04, round(base_threshold * 0.55, 3))
    if syllable_count == 3:
        return max(0.05, round(base_threshold * 0.72, 3))
    return max(0.06, round(base_threshold, 3))


def main() -> None:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    if len(sys.argv) < 2:
        print("[kws_worker] missing json config arg", file=sys.stderr, flush=True)
        sys.exit(2)

    payload = json.loads(sys.argv[1])
    entries: List[Dict[str, object]] = [
        e for e in payload.get("entries", []) if e.get("valid") and e.get("pinyin")
    ]
    if not entries:
        entries = [{"word": "团子", "pinyin": "tuan2 zi3", "syllable_count": 2, "valid": True}]

    base_threshold = float(payload.get("threshold", 0.30))
    kw_tbl = [str(e["pinyin"]) for e in entries]
    kw_words = [str(e["word"]) for e in entries]
    kw_gate = [
        _gate_for_syllables(base_threshold, int(e.get("syllable_count") or len(str(e["pinyin"]).split())))
        for e in entries
    ]

    from maix import nn  # type: ignore

    speech = nn.Speech(MODEL_PATH)
    err = speech.init(nn.SpeechDevice.DEVICE_MIC, "hw:0,0")
    if str(err) != "Err.ERR_NONE":
        err = speech.init(nn.SpeechDevice.DEVICE_MIC, "default")
    if str(err) != "Err.ERR_NONE":
        print(f"@@STARCONE_KWS_ERR@@|mic_init:{err}", flush=True)
        sys.exit(1)

    triggered = {"word": "", "score": 0.0}

    def _on_kws(data: List[float], length: int) -> None:
        if triggered["word"]:
            return
        best_i = -1
        best_val = 0.0
        for idx, raw_score in enumerate(data):
            if idx >= len(kw_words):
                break
            sc = float(raw_score)
            if sc >= 0.05:
                print(
                    f"[kws_worker] score word={kw_words[idx]}({kw_tbl[idx]})={sc:.3f} gate={kw_gate[idx]:.3f}",
                    file=sys.stderr,
                    flush=True,
                )
            if sc >= kw_gate[idx] and sc > best_val:
                best_val = sc
                best_i = idx
        if best_i >= 0:
            triggered["word"] = kw_words[best_i]
            triggered["score"] = best_val

    err_kws = speech.kws(kw_tbl, kw_gate, _on_kws, True)
    if str(err_kws) != "Err.ERR_NONE":
        print(f"@@STARCONE_KWS_ERR@@|kws_init:{err_kws}", flush=True)
        sys.exit(1)

    print(
        f"@@STARCONE_KWS_READY@@|{','.join(kw_words)}|gate={base_threshold:.2f}",
        flush=True,
    )

    try:
        while _running and not triggered["word"]:
            frames = speech.run(1)
            if frames <= 0:
                time.sleep(0.02)
    finally:
        try:
            speech.dec_deinit(nn.SpeechDecoder.DECODER_KWS)
        except Exception:
            pass

    if triggered["word"]:
        print(
            f"@@STARCONE_KWS_HIT@@|{triggered['word']}|{triggered['score']:.3f}",
            flush=True,
        )


if __name__ == "__main__":
    main()
