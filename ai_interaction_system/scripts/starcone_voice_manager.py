#!/usr/bin/env python3
"""【松果 CAM 语音唤醒词 + O5 实时语音会话统一调度守护进程】
独占管理板端麦克风生命周期，彻底杜绝硬件冲突与展厅旁人闲聊误触发：
  1. `wake_word` 模式（默认，触发词默认「团子」，支持用户自定义任意中文唤醒词）：
     - 待机时运行 7.2MB NPU 离线拼音唤醒词子进程 `starcone_kws_worker.py`（0 云端消耗，0 闲聊误触发）；
     - 喊出「团子」（或任意自定义词）瞬间：释放麦 -> 播放清脆叮咚唤醒音 -> 拉起 `o5-harness-rs --headless --mode audio`
       进入 MiniCPM-o 5 实时语音对话（全部 8 个 StarCone 车载工具可用）；
     - 每次对话回复自动续期；静默超时或触屏点「结束对话」后优雅关闭 O5 -> 播放休眠音 -> 立刻无缝恢复「团子」唤醒词待机！
     - 用户在手机 /settings 或 2.4 寸屏修改自定义唤醒词后，0.5 秒内自动热重载到 NPU！
  2. `tap_talk` 模式（点按对讲）：待机硬件静音 (`ADC MUTE on`)，点屏唤醒 O5 对话，结束后回静音待机。
  3. `always_on` 模式（安静车内常开）：O5 持续在线全双工收音（近场增益）。
"""

from __future__ import annotations

import json
import math
import os
import signal
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from robot_ai.net_utils import urlopen_smart

O5_DIR = Path("/maixapp/modelbest/current/apps/map_omni_cam2")
O5_BIN = O5_DIR / "o5-harness-rs"
O5_LOG = O5_DIR / "o5_harness_rs.log"
O5_HEADLESS_CFG = Path("/root/o5_headless_config.json")
O5_CFG = Path("/root/o5_config.json")
KWS_WORKER = ROOT_DIR / "scripts" / "starcone_kws_worker.py"
CHIME_DIR = Path("/tmp/starcone_chimes")


def _has_default_route() -> bool:
    """0.1ms 检测 Linux 是否存在默认外网网关（脱机无 Wi-Fi 时立即返回 False，避免傻等 16 秒云端超时）."""
    route_file = Path("/proc/net/route")
    if not route_file.exists():
        return True
    try:
        for line in route_file.read_text(encoding="utf-8", errors="ignore").splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 4 and parts[1] == "00000000":
                flags = int(parts[3], 16)
                if flags & 0x2:  # RTF_GATEWAY
                    return True
        return False
    except Exception:
        return True

SENS_GAINS: Dict[str, Tuple[int, int]] = {
    "near": (38, 18),
    "mid": (46, 28),
    "far": (52, 38),
}

_running = True


def _handle_stop(*_: object) -> None:
    global _running
    _running = False


def _gen_chime_wav(path: Path, notes: List[Tuple[float, float, float]]) -> None:
    """生成 24kHz 单声道柔和提示音 WAV（notes: [(freq_hz, duration_sec, amp), ...]）."""
    sr = 24000
    samples: List[int] = []
    for freq, dur, amp in notes:
        n = int(sr * dur)
        for i in range(n):
            t = i / sr
            env = min(1.0, i / (sr * 0.012)) * min(1.0, (n - i) / (sr * 0.045))
            val = math.sin(2.0 * math.pi * freq * t) + 0.25 * math.sin(4.0 * math.pi * freq * t)
            samples.append(max(-32767, min(32767, int(val * amp * env * 24000))))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _ensure_chimes() -> Dict[str, Path]:
    files = {
        "wake": CHIME_DIR / "wake.wav",
        "ready": CHIME_DIR / "ready.wav",
        "sleep": CHIME_DIR / "sleep.wav",
    }
    if not files["wake"].exists():
        _gen_chime_wav(files["wake"], [(659.25, 0.11, 0.72), (987.77, 0.16, 0.78)])
    if not files["ready"].exists():
        _gen_chime_wav(files["ready"], [(880.0, 0.09, 0.55)])
    if not files["sleep"].exists():
        _gen_chime_wav(files["sleep"], [(659.25, 0.10, 0.50), (440.0, 0.15, 0.45)])
    return files


def _play_chime(wav_path: Path) -> None:
    if not wav_path.exists():
        return
    try:
        subprocess.run(
            ["aplay", "-q", "-D", "plughw:0,1", str(wav_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2.0,
            check=False,
        )
    except Exception:
        pass


def _apply_mic_hardware(muted: bool, sens: str, for_o5: bool = False) -> None:
    # KWS 待机无外放时可用高数字增益提升唤醒距离；进入 O5 全双工对话时必须降回线性不削波增益，
    # 防止喇叭声音把板载麦顶到 -4dBFS 饱和失真导致 AEC 失效、频繁触发 [打断] 吞掉尾音！
    if for_o5:
        ana, dig = (32, 12)
    else:
        ana, dig = SENS_GAINS.get(sens, (46, 28))
    cmds = [
        ["ADC MUTE", "on" if muted else "off"],
        ["RX LEFT ANA GAIN", "0" if muted else str(ana)],
        ["RX RIGHT ANA GAIN", "0" if muted else str(ana)],
        ["RX LEFT DIG GAIN", "0" if muted else str(dig)],
        ["RX RIGHT DIG GAIN", "0" if muted else str(dig)],
    ]
    for args in cmds:
        try:
            subprocess.run(
                ["amixer", "-c", "0", "sset", *args],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except Exception:
            pass


def _http_get_json(url: str, timeout: float = 1.0) -> Optional[Dict[str, Any]]:
    try:
        with urlopen_smart(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _http_post_json(url: str, payload: Dict[str, Any], timeout: float = 1.2) -> None:
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urlopen_smart(req, timeout=timeout).read()
    except Exception:
        pass


class VoiceManager:
    def __init__(self, api_base: str = "http://127.0.0.1:8080") -> None:
        self.api_base = api_base.rstrip("/")
        self.chimes = _ensure_chimes()
        self.kws_proc: Optional[subprocess.Popen] = None
        self.o5_proc: Optional[subprocess.Popen] = None
        self.kws_hit_queue: List[Tuple[str, float]] = []
        self.kws_ready: bool = False
        self._lock = threading.Lock()

        self.active_cfg_version: int = -1
        self.active_mode: str = ""
        self.active_sens: str = "mid"
        self.last_manual_seq: int = 0
        self.o5_log_offset: int = 0
        self.o5_ready: bool = False
        self.o5_started_at: float = 0.0
        self.listening_until: float = 0.0
        self.kws_pause_until: float = 0.0

    def _report(self, **patch: Any) -> None:
        _http_post_json(f"{self.api_base}/api/v1/wake_words/runtime", patch)

    def _stop_kws(self) -> None:
        proc = self.kws_proc
        self.kws_proc = None
        self.kws_ready = False
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
            time.sleep(0.08)

    def _stop_o5(self, play_sleep_tone: bool = False) -> None:
        proc = self.o5_proc
        self.o5_proc = None
        self.o5_ready = False
        self.listening_until = 0.0
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
        subprocess.run(["pkill", "-x", "o5-harness-rs"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        time.sleep(0.15)
        if play_sleep_tone:
            _play_chime(self.chimes["sleep"])

    def _start_kws(self, cfg: Dict[str, Any]) -> None:
        self._stop_o5(play_sleep_tone=False)
        self._stop_kws()
        sens = str(cfg.get("mic_sens", "mid"))
        _apply_mic_hardware(muted=False, sens=sens)

        payload = {
            "entries": cfg.get("compiled", []),
            "threshold": float(cfg.get("threshold", 0.30)),
        }
        with self._lock:
            self.kws_hit_queue.clear()
        self.kws_ready = False
        print(
            f"[voice_mgr] 启动 NPU 唤醒词监听: words={cfg.get('words')} gate={payload['threshold']} sens={sens}",
            flush=True,
        )
        proc = subprocess.Popen(
            [sys.executable, str(KWS_WORKER), json.dumps(payload, ensure_ascii=False)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        self.kws_proc = proc

        def _reader(p: subprocess.Popen) -> None:
            assert p.stdout is not None
            for raw_line in p.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                if "@@STARCONE_KWS_READY@@" in line:
                    self.kws_ready = True
                    print(f"[voice_mgr] {line}", flush=True)
                    self._report(wake_status="standby", kws_ready=True, listening_until_ts=0.0)
                elif "@@STARCONE_KWS_HIT@@" in line:
                    parts = line.split("@@STARCONE_KWS_HIT@@", 1)[1].split("|")
                    word = parts[1] if len(parts) > 1 else "团子"
                    try:
                        score = float(parts[2]) if len(parts) > 2 else 0.5
                    except ValueError:
                        score = 0.5
                    print(f"[voice_mgr] 命中唤醒词! word={word} score={score:.3f}", flush=True)
                    with self._lock:
                        self.kws_hit_queue.append((word, score))
                elif "[kws_worker]" in line or "@@STARCONE_KWS_ERR@@" in line:
                    print(f"[voice_mgr] {line}", flush=True)

        threading.Thread(target=_reader, args=(proc,), daemon=True).start()
        self._report(wake_status="standby", kws_ready=False, listening_until_ts=0.0)

    def _start_o5_session(self, trigger_word: str, score: float, timeout_sec: int, sens: str, continuous: bool = False) -> None:
        self._stop_kws()
        self._stop_o5(play_sleep_tone=False)
        _apply_mic_hardware(muted=False, sens=sens, for_o5=True)

        if not continuous:
            _play_chime(self.chimes["wake"])

        # 脱机无外网时快速提示，避免 O5 云端握手傻等 16 秒
        if not _has_default_route():
            print(f"[voice_mgr] 脱机无外网网关，跳过云端 O5 握手 (trigger={trigger_word})", flush=True)
            self._report(
                wake_status="offline",
                last_triggered_word=trigger_word,
                last_triggered_score=round(score, 3),
                last_triggered_at=time.time(),
                kws_ready=False,
                listening_until_ts=0.0,
            )
            _play_chime(self.chimes["sleep"])
            # 留出足够时间窗口让 2.4 寸屏 (4Hz) 稳定捕获 offline 状态并弹出离线提示
            time.sleep(2.0 if continuous else 0.7)
            return

        now = time.time()
        self._report(
            wake_status="connecting",
            last_triggered_word=trigger_word,
            last_triggered_score=round(score, 3),
            last_triggered_at=now,
            kws_ready=False,
            listening_until_ts=0.0,
        )
        _http_post_json(
            f"{self.api_base}/api/v1/interact/wake",
            {"trigger": f"wake_word:{trigger_word}", "synthesize_audio": False},
        )

        # 记录当前日志文件偏移，只监控本次会话新产生的日志
        try:
            self.o5_log_offset = O5_LOG.stat().st_size if O5_LOG.exists() else 0
        except Exception:
            self.o5_log_offset = 0

        cfg_to_use = O5_HEADLESS_CFG if O5_HEADLESS_CFG.exists() else O5_CFG
        env = dict(os.environ)
        env["STARCONE_VOICE_HEADLESS"] = "1"
        print(f"[voice_mgr] 拉起 O5 无头语音会话 (trigger={trigger_word}, continuous={continuous}, cfg={cfg_to_use.name})", flush=True)
        self.o5_ready = False
        self.o5_started_at = time.monotonic()
        self.listening_until = 0.0 if continuous else (time.monotonic() + timeout_sec + 8.0)
        self.o5_proc = subprocess.Popen(
            [str(O5_BIN), "--headless", "--mode", "audio", "--config", str(cfg_to_use)],
            cwd=str(O5_DIR),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _poll_o5_log(self, timeout_sec: int, continuous: bool) -> None:
        if not O5_LOG.exists():
            return
        try:
            size = O5_LOG.stat().st_size
            if size < self.o5_log_offset:
                self.o5_log_offset = 0
            if size == self.o5_log_offset:
                return
            with O5_LOG.open("r", encoding="utf-8", errors="ignore") as f:
                f.seek(self.o5_log_offset)
                chunk = f.read()
                self.o5_log_offset = f.tell()
        except Exception:
            return

        now_mono = time.monotonic()
        now_wall = time.time()
        if (not self.o5_ready) and ("state -> Ready" in chunk or "首个 committed ACK" in chunk):
            self.o5_ready = True
            if not continuous:
                self.listening_until = now_mono + timeout_sec
            print("[voice_mgr] O5 语音会话已就绪，开始聆听！", flush=True)
            self._report(
                wake_status="always_on" if continuous else "listening",
                listening_until_ts=0.0 if continuous else (now_wall + timeout_sec),
                kws_ready=False,
            )

        if self.o5_ready and (not continuous):
            # 只要有工具调用或口播回复，自动续期让多轮对话顺畅不中断
            if ("[口播回合]" in chunk) or ("tool_call:" in chunk):
                self.listening_until = now_mono + timeout_sec
                self._report(
                    wake_status="listening",
                    listening_until_ts=now_wall + timeout_sec,
                )

    def run(self) -> None:
        print(f"[voice_mgr] 星果语音唤醒调度中心已启动，连接 {self.api_base}", flush=True)
        try:
            while _running:
                cfg = _http_get_json(f"{self.api_base}/api/v1/wake_words", timeout=1.0)
                if not cfg or not cfg.get("ok"):
                    time.sleep(0.5)
                    continue

                mode = str(cfg.get("mode", "wake_word"))
                version = int(cfg.get("version", 1))
                timeout_sec = int(cfg.get("session_timeout_sec", 24))
                sens = str(cfg.get("mic_sens", "mid"))
                rt = cfg.get("runtime") or {}
                manual_seq = int(rt.get("manual_action_seq", 0))
                manual_action = str(rt.get("manual_action", "")) if manual_seq > self.last_manual_seq else ""

                # 处理触屏/网页手动指令（唤醒 / 结束对话 / 重连 / 声音情绪借用麦克风）
                if manual_action:
                    self.last_manual_seq = manual_seq
                    self._report(ack_manual_seq=manual_seq)
                    if manual_action == "wake":
                        self.kws_pause_until = 0.0
                        self._start_o5_session("手动唤醒", 1.0, timeout_sec, sens, continuous=(mode == "always_on"))
                        self.active_cfg_version = version
                        self.active_mode = mode
                        self.active_sens = sens
                        continue
                    elif manual_action == "sleep":
                        self.kws_pause_until = 0.0
                        self._stop_o5(play_sleep_tone=True)
                        if mode == "wake_word":
                            self._start_kws(cfg)
                        elif mode == "tap_talk":
                            _apply_mic_hardware(muted=True, sens=sens)
                            self._report(wake_status="tap_standby", kws_ready=False, listening_until_ts=0.0)
                        continue
                    elif manual_action == "reconnect":
                        self.kws_pause_until = 0.0
                        self._stop_o5(play_sleep_tone=False)
                        self._stop_kws()
                        self.active_cfg_version = -1
                    elif manual_action == "pause_kws":
                        self._stop_kws()
                        self.kws_pause_until = time.monotonic() + 8.0
                        _apply_mic_hardware(muted=False, sens=sens)
                        self._report(wake_status="mic_busy", kws_ready=False, listening_until_ts=0.0)
                        print("[voice_mgr] 暂停 NPU 唤醒词监听以让出 ALSA 麦克风 (8s 安全保护)", flush=True)
                        continue
                    elif manual_action == "resume_kws":
                        self.kws_pause_until = 0.0
                        print("[voice_mgr] 收到恢复指令，释放麦克风借用", flush=True)
                        if self.o5_proc is None:
                            if mode == "wake_word":
                                self._start_kws(cfg)
                            elif mode == "tap_talk":
                                _apply_mic_hardware(muted=True, sens=sens)
                                self._report(wake_status="tap_standby", kws_ready=False, listening_until_ts=0.0)
                        continue

                # 配置版本/模式/灵敏度变更处理
                cfg_changed = (version != self.active_cfg_version) or (mode != self.active_mode)
                sens_changed = sens != self.active_sens
                if sens_changed and self.o5_proc is not None:
                    _apply_mic_hardware(muted=False, sens=sens, for_o5=True)
                    self.active_sens = sens

                if cfg_changed:
                    self.active_cfg_version = version
                    self.active_mode = mode
                    self.active_sens = sens
                    if mode == "always_on":
                        self._start_o5_session("常开模式", 1.0, timeout_sec, sens, continuous=True)
                    elif mode == "tap_talk":
                        self._stop_kws()
                        self._stop_o5(play_sleep_tone=False)
                        _apply_mic_hardware(muted=True, sens=sens)
                        self._report(wake_status="tap_standby", kws_ready=False, listening_until_ts=0.0)
                    else:
                        # wake_word 模式：若当前正在对话或麦克风被借用则暂不拉起 KWS，否则立刻热重载 NPU 唤醒词！
                        if self.o5_proc is None and time.monotonic() >= self.kws_pause_until:
                            self._start_kws(cfg)

                # 检查 NPU 唤醒词是否命中
                hit: Optional[Tuple[str, float]] = None
                with self._lock:
                    if self.kws_hit_queue:
                        hit = self.kws_hit_queue.pop(0)
                if hit is not None:
                    self._start_o5_session(hit[0], hit[1], timeout_sec, sens, continuous=False)
                    continue

                # 监控正在运行的 O5 会话
                if self.o5_proc is not None:
                    if self.o5_proc.poll() is not None:
                        print("[voice_mgr] O5 进程意外退出，恢复待机...", flush=True)
                        self._stop_o5(play_sleep_tone=False)
                        if mode == "wake_word":
                            self._start_kws(cfg)
                        elif mode == "always_on":
                            time.sleep(1.5)
                            self._start_o5_session("自动重连", 1.0, timeout_sec, sens, continuous=True)
                        else:
                            _apply_mic_hardware(muted=True, sens=sens)
                            self._report(wake_status="tap_standby", listening_until_ts=0.0)
                    else:
                        self._poll_o5_log(timeout_sec, continuous=(mode == "always_on"))
                        now_m = time.monotonic()
                        # 连接超时保护（16秒连不上自动回退待机）
                        if (not self.o5_ready) and (now_m - self.o5_started_at > 16.0):
                            print("[voice_mgr] O5 连接超时，回退待机", flush=True)
                            self._stop_o5(play_sleep_tone=True)
                            if mode == "wake_word":
                                self._start_kws(cfg)
                            elif mode == "tap_talk":
                                _apply_mic_hardware(muted=True, sens=sens)
                                self._report(wake_status="tap_standby", listening_until_ts=0.0)
                        elif mode != "always_on" and self.listening_until > 0 and now_m >= self.listening_until:
                            print("[voice_mgr] 对话静默超时，回归唤醒词待机", flush=True)
                            self._stop_o5(play_sleep_tone=True)
                            if mode == "wake_word":
                                self._start_kws(cfg)
                            else:
                                _apply_mic_hardware(muted=True, sens=sens)
                                self._report(wake_status="tap_standby", listening_until_ts=0.0)
                elif self.kws_pause_until > 0.0:
                    # 麦克风借用期：不自动重启 KWS；到期后作为安全网自动恢复
                    if time.monotonic() >= self.kws_pause_until:
                        print("[voice_mgr] 麦克风借用期满，安全自动恢复守护", flush=True)
                        self.kws_pause_until = 0.0
                        if mode == "wake_word":
                            self._start_kws(cfg)
                        elif mode == "tap_talk":
                            _apply_mic_hardware(muted=True, sens=sens)
                            self._report(wake_status="tap_standby", kws_ready=False, listening_until_ts=0.0)
                elif mode == "wake_word":
                    # 确保 KWS 子进程在待机期间存活
                    if self.kws_proc is None or self.kws_proc.poll() is not None:
                        time.sleep(0.5)
                        self._start_kws(cfg)

                time.sleep(0.25)
        finally:
            self._stop_kws()
            self._stop_o5(play_sleep_tone=False)


def main() -> None:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)
    api = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"
    VoiceManager(api_base=api).run()


if __name__ == "__main__":
    main()
