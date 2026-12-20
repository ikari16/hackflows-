#!/usr/bin/env python3
"""松果 CAM 端侧 7 类声音情绪模型验证与实时麦克风联动脚本.

用法：
  # 1) 用 7 类留出验证集真声一键评测松果本机离线 ONNX 精度与推理耗时
  python3 /root/starcone/scripts/test_voice_emotion_board.py --bench

  # 2) 用松果板载麦克风实录 3 秒并识别（--engine edge 离线 / --engine gx10 超算）
  python3 /root/starcone/scripts/test_voice_emotion_board.py --mic --engine edge --speak

  # 3) 持续感知模式：识别后自动联动本机 StarCone (8080)、外放语音回应与 Mac 表情联动台
  python3 /root/starcone/scripts/test_voice_emotion_board.py --loop --engine edge --speak --push-hub http://172.20.10.4:8080
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from robot_ai.brain.voice_emotion import VoiceEmotionDetector  # noqa: E402

REPLY_DIR = ROOT / "assets" / "edge_models" / "tuanzi_reply_audio"
_REPLY_IDX: dict[str, int] = {}


def play_reply_audio(emotion: str) -> None:
    manifest_p = REPLY_DIR / "manifest.json"
    if not manifest_p.exists():
        return
    try:
        manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
        items = manifest.get(emotion) or []
        if not items:
            return
        idx = _REPLY_IDX.get(emotion, 0) % len(items)
        _REPLY_IDX[emotion] = idx + 1
        wav_p = REPLY_DIR / items[idx]["file"]
        if wav_p.exists():
            subprocess.run(["aplay", "-q", str(wav_p)], check=False, timeout=12)
    except Exception:
        pass


def push_to_starcone(res: dict, starcone_url: str) -> None:
    if not res.get("triggered"):
        return
    base = starcone_url.rstrip("/")
    emo = res["emotion"]
    endpoint = None
    body = {"synthesize_audio": False}
    if emo == "angry_stress":
        endpoint = f"{base}/api/v1/moku"
    elif emo == "tired_yawn":
        endpoint = f"{base}/api/v1/drowsy"
    elif emo in ("happy", "sad", "surprised_alert", "confused_question"):
        endpoint = f"{base}/api/v1/sensor/event"
        body = {"event": "sound", "emotion": res["starcone_emotion"], "speech": res.get("reply_text", "")}
    if not endpoint:
        return
    try:
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.0) as r:
            r.read()
    except Exception:
        pass


def push_to_expr_hub(res: dict, hub_url: str) -> None:
    if not res.get("triggered") or not hub_url:
        return
    try:
        req = urllib.request.Request(
            f"{hub_url.rstrip('/')}/act",
            data=json.dumps({"kind": "state", "name": res["tuanzi_state"], "cid": "pinecam"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.0) as r:
            r.read()
    except Exception:
        pass


def run_bench(det: VoiceEmotionDetector, engine: str) -> None:
    demo_dir = ROOT / "assets" / "edge_models" / "voice_demo_samples"
    manifest_p = demo_dir / "manifest.json"
    if not manifest_p.exists():
        print("未找到演示样本清单:", manifest_p)
        return
    items = json.loads(manifest_p.read_text(encoding="utf-8"))
    # Warmup once
    if items:
        _ = det.predict_file(demo_dir / items[0]["file"], engine=engine)
    ok_cnt = 0
    latencies = []
    print(f"=== 松果 CAM 声音情绪实机评测 (engine={engine}, edge_ready={det.edge_ready}) ===")
    for item in items:
        wav_p = demo_dir / item["file"]
        res = det.predict_file(wav_p, engine=engine)
        pred = res["raw_top_emotion"]
        hit = pred == item["emotion"]
        ok_cnt += int(hit)
        latencies.append(res["latency_ms"])
        mark = "OK" if hit else "MISS"
        print(
            f"  [{mark}] true={item['emotion']:<18} pred={pred:<18} "
            f"conf={res['raw_top_confidence']:.2f} -> face={res['tuanzi_state']:<10} "
            f"esp={res['esp_cmd']:<8} {res['latency_ms']:.1f}ms | {res['reply_text']}"
        )
    avg_ms = sum(latencies) / max(1, len(latencies))
    print(f"汇总: {ok_cnt}/{len(items)} 命中 | 平均单次推理耗时: {avg_ms:.1f} ms")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", action="store_true", help="对 7 类验证集代表音频跑端到端评测")
    ap.add_argument("--mic", action="store_true", help="板载麦克风单次录 3 秒识别")
    ap.add_argument("--loop", action="store_true", help="板载麦克风持续感知循环")
    ap.add_argument("--engine", default="edge", choices=["edge", "gx10"])
    ap.add_argument("--gx10-url", default="http://172.20.10.5:8088/v1/voice/emotion")
    ap.add_argument("--speak", action="store_true", help="触发情绪时在松果喇叭播报团子回应")
    ap.add_argument("--push-starcone", action="store_true")
    ap.add_argument("--starcone-url", default="http://127.0.0.1:8080")
    ap.add_argument("--push-hub", default="", help="可选：同步推送表情到 Mac 表情联动台，如 http://172.20.10.4:8080")
    args = ap.parse_args()

    det = VoiceEmotionDetector(gx10_url=args.gx10_url, default_engine=args.engine)
    if args.bench or (not args.mic and not args.loop):
        run_bench(det, args.engine)
    if args.mic:
        print("请对着松果麦克风说话（3 秒）...")
        res = det.record_mic_and_predict(duration_sec=3.0, engine=args.engine)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if res.get("triggered"):
            if args.push_starcone:
                push_to_starcone(res, args.starcone_url)
            if args.push_hub:
                push_to_expr_hub(res, args.push_hub)
            if args.speak:
                play_reply_audio(res["emotion"])
    if args.loop:
        print("持续监听中（Ctrl+C 退出）...")
        try:
            while True:
                res = det.record_mic_and_predict(duration_sec=3.0, engine=args.engine)
                print(
                    f"[{time.strftime('%H:%M:%S')}] {res['zh_label']} ({res['confidence']:.0%}) "
                    f"-> face={res['tuanzi_state']} esp={res['esp_cmd']} {res['latency_ms']:.1f}ms "
                    f"| {res['reply_text']}"
                )
                if res.get("triggered"):
                    if args.push_starcone:
                        push_to_starcone(res, args.starcone_url)
                    if args.push_hub:
                        push_to_expr_hub(res, args.push_hub)
                    if args.speak:
                        play_reply_audio(res["emotion"])
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
