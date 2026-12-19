"""可自定义中文语音唤醒词管理器 + 全量 20,888 汉字转 MaixPy NPU 拼音转换器.

核心能力：
  1. 默认触发语音词为「团子」（附带常用别名「小团子」「你好团子」），支持用户通过手机网页 /settings 或 2.4 寸触摸屏
     随时增删、自定义任意中文词（如「灭霸」「塔菲」「星果」「小宝贝」「车机醒醒」等）或直接输入拼音；
  2. 在松果 CAM 板端自动加载内置 /root/models/melotts/melotts-lexicon.txt（含 20,888 个常用与生僻汉字），
     把任意用户自定义中文词精准编译为 MaixPy `nn.Speech.kws()` 所需的标准拼音声调串（如 "团子" -> "tuan2 zi3"）；
  3. 在 Mac/PC 开发测试环境自动使用内置高频汉字拼音兜底表，确保零外部依赖 100% 可单测；
  4. 持久化保存到 config/wake_words.json，维护递增版本号 version 供板端 NPU 唤醒守护进程 0.5 秒热重载！
"""

from __future__ import annotations

import copy
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

MELOTTS_LEXICON_PATH = Path("/root/models/melotts/melotts-lexicon.txt")

DEFAULT_WAKE_WORDS = ["团子", "小团子", "你好团子"]
PRESET_WAKE_WORDS = ["团子", "你好团子", "星果", "紫金灭霸", "永雏塔菲", "抽象奶蛙", "小果"]
VALID_VOICE_MODES = ("wake_word", "tap_talk", "always_on")

# Mac/PC 无板端词典时的内置高频唤醒词汉字拼音兜底表
_BUILTIN_HANZI_PINYIN: Dict[str, str] = {
    "团": "tuan2", "子": "zi3", "小": "xiao3", "你": "ni3", "好": "hao3",
    "星": "xing1", "果": "guo3", "松": "song1", "紫": "zi3", "金": "jin1",
    "灭": "mie4", "霸": "ba4", "永": "yong3", "雏": "chu2", "塔": "ta3",
    "菲": "fei1", "抽": "chou1", "象": "xiang4", "奶": "nai3", "蛙": "wa1",
    "哈": "ha1", "喽": "lou2", "嘿": "hei1", "嗨": "hai1", "宝": "bao3",
    "贝": "bei4", "老": "lao3", "铁": "tie3", "车": "che1", "机": "ji1",
    "醒": "xing3", "副": "fu4", "驾": "jia4", "助": "zhu4", "手": "shou3",
    "理": "li3", "呼": "hu1", "叫": "jiao4", "启": "qi3", "动": "dong4",
    "打": "da3", "开": "kai1", "语": "yu3", "音": "yin1", "敲": "qiao1",
    "木": "mu4", "鱼": "yu2", "发": "fa1", "出": "chu1", "大": "da4",
    "哥": "ge1", "姐": "jie3", "弟": "di4", "妹": "mei4", "阿": "a1",
    "呆": "dai1", "萌": "meng2", "豆": "dou4", "包": "bao1", "旺": "wang4",
    "财": "cai2", "贾": "jia3", "维": "wei2", "斯": "si1", "爱": "ai4",
    "同": "tong2", "学": "xue2", "天": "tian1", "猫": "mao1", "精": "jing1",
    "灵": "ling2", "度": "du4", "艺": "yi4", "智": "zhi4", "能": "neng2",
    "伙": "huo3", "伴": "ban4", "朋": "peng2", "友": "you3", "帅": "shuai4",
    "美": "mei3", "女": "nv3", "男": "nan2", "神": "shen2", "王": "wang2",
    "总": "zong3", "管": "guan3", "家": "jia1", "秘": "mi4", "书": "shu1",
    "安": "an1", "全": "quan2", "卫": "wei4", "士": "shi4", "护": "hu4",
    "航": "hang2", "员": "yuan2", "来": "lai2", "啦": "la1", "呀": "ya1",
    "喵": "miao1", "汪": "wang1", "咕": "gu1", "噜": "lu1", "胖": "pang4",
    "橘": "ju2", "糖": "tang2", "球": "qiu2", "圆": "yuan2", "滚": "gun3",
    "快": "kuai4", "乐": "le4", "开": "kai1", "心": "xin1", "请": "qing3",
    "帮": "bang1", "我": "wo3", "看": "kan4", "路": "lu4", "听": "ting1",
    "说": "shuo1", "话": "hua4", "回": "hui2", "答": "da2", "在": "zai4",
    "吗": "ma1", "呢": "ne1", "吧": "ba1", "一": "yi1", "二": "er4",
    "三": "san1", "四": "si4", "五": "wu3", "六": "liu4", "七": "qi1",
    "八": "ba1", "九": "jiu3", "十": "shi2", "零": "ling2",
}

_LEXICON_CACHE: Optional[Dict[str, str]] = None
_LEXICON_LOCK = threading.Lock()


def _convert_melotts_phoneme(ini: str, fin: str, tone: str) -> Optional[str]:
    """把 MeloTTS 词典里的声母+韵母+声调映射为 MaixPy nn.Speech 兼容的标准拼音+声调(1-4)."""
    t = tone if tone in ("1", "2", "3", "4") else "3"
    if ini in ("AA", "EE", "OO"):
        ini = ""

    if ini == "y" and fin == "E":
        syllable = "ye"
    elif ini == "y" and fin == "En":
        syllable = "yan"
    else:
        if fin in ("i0", "ir"):
            fin = "i"
        elif fin == "E":
            fin = "e"
        elif fin == "En":
            fin = "an"
        elif ini in ("j", "q", "x", "y") and fin in ("v", "van", "ve", "vn"):
            fin = "u" + fin[1:]
        syllable = ini + fin

    if not re.fullmatch(r"[a-z]+", syllable):
        return None
    return f"{syllable}{t}"


def _load_hanzi_lexicon() -> Dict[str, str]:
    global _LEXICON_CACHE
    with _LEXICON_LOCK:
        if _LEXICON_CACHE is not None:
            return _LEXICON_CACHE
        mapping: Dict[str, str] = dict(_BUILTIN_HANZI_PINYIN)
        if MELOTTS_LEXICON_PATH.exists():
            try:
                loaded = 0
                with MELOTTS_LEXICON_PATH.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        parts = line.strip().split()
                        if len(parts) == 5 and len(parts[0]) == 1 and "\u4e00" <= parts[0] <= "\u9fff":
                            ch = parts[0]
                            if ch in mapping and ch in _BUILTIN_HANZI_PINYIN:
                                # 保留内置高频多音字首选读音（如 子=zi3, 好=hao3, 乐=le4）
                                continue
                            py = _convert_melotts_phoneme(parts[1], parts[2], parts[3])
                            if py:
                                mapping[ch] = py
                                loaded += 1
                logger.info("已加载板端 MeloTTS 全量汉字拼音库: +%d 字（总计 %d 字）", loaded, len(mapping))
            except Exception as exc:
                logger.warning("加载 MeloTTS 汉字拼音库失败，使用内置兜底表: %s", exc)
        _LEXICON_CACHE = mapping
        return mapping


def phrase_to_kws_pinyin(phrase: str) -> Tuple[str, List[str]]:
    """将任意中文短语或拼音串编译为 nn.Speech.kws() 所需的空格分隔拼音串.

    返回 (compiled_pinyin, unsupported_chars)。
    例如：
      - "团子" -> ("tuan2 zi3", [])
      - "你好团子" -> ("ni3 hao3 tuan2 zi3", [])
      - "tuan2 zi3" -> ("tuan2 zi3", [])
      - "tuan zi" -> ("tuan1 zi1", [])   # auto_similar=True 会自动匹配全声调
    """
    cleaned = phrase.strip()
    if not cleaned:
        return "", []

    # 若用户直接输入拼音（字母 + 可选数字声调 + 空格）
    if re.fullmatch(r"[A-Za-z0-9\s]+", cleaned):
        tokens: List[str] = []
        for raw_tok in cleaned.lower().split():
            m = re.fullmatch(r"([a-z]+)([1-5])?", raw_tok)
            if m:
                base, tone = m.group(1), m.group(2)
                t = tone if tone in ("1", "2", "3", "4") else "1"
                tokens.append(f"{base}{t}")
        return " ".join(tokens), []

    lex = _load_hanzi_lexicon()
    tokens = []
    unsupported: List[str] = []
    for ch in cleaned:
        if ch.isspace() or ch in ",，。！？!?·-—_~()（）[]【】":
            continue
        if "\u4e00" <= ch <= "\u9fff":
            py = lex.get(ch)
            if py:
                tokens.append(py)
            else:
                unsupported.append(ch)
        elif ch.isascii() and ch.isalpha():
            # 忽略散落单字母，仅在纯拼音分支处理
            unsupported.append(ch)
    return " ".join(tokens), unsupported


class WakeWordManager:
    """持久化与热更新自定义语音触发词配置 + 实时唤醒状态同步."""

    def __init__(self, store_path: Path) -> None:
        self.store_path = store_path
        self._lock = threading.RLock()
        self.config: Dict[str, Any] = {
            "enabled": True,
            "mode": "wake_word",  # "wake_word" | "tap_talk" | "always_on"
            "words": list(DEFAULT_WAKE_WORDS),
            "threshold": 0.30,
            "session_timeout_sec": 24,
            "mic_sens": "mid",  # "near" | "mid" | "far"
            "version": 1,
        }
        self.runtime: Dict[str, Any] = {
            "wake_status": "standby",  # "standby" | "connecting" | "listening" | "tap_standby" | "always_on"
            "last_triggered_word": "",
            "last_triggered_score": 0.0,
            "last_triggered_at": 0.0,
            "listening_until_ts": 0.0,
            "manual_action": "",  # "wake" | "sleep" | "" (由守护进程消费)
            "manual_action_seq": 0,
            "kws_ready": False,
        }
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            self._save()
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                words = [str(w).strip() for w in raw.get("words", []) if str(w).strip()]
                if words:
                    self.config["words"] = words[:12]
                if raw.get("mode") in VALID_VOICE_MODES:
                    self.config["mode"] = raw["mode"]
                if "enabled" in raw:
                    self.config["enabled"] = bool(raw["enabled"])
                if "threshold" in raw:
                    self.config["threshold"] = max(0.10, min(0.80, float(raw["threshold"])))
                if "session_timeout_sec" in raw:
                    self.config["session_timeout_sec"] = max(10, min(90, int(raw["session_timeout_sec"])))
                if raw.get("mic_sens") in ("near", "mid", "far"):
                    self.config["mic_sens"] = raw["mic_sens"]
        except Exception as exc:
            logger.warning("读取 wake_words.json 失败，使用默认「团子」配置: %s", exc)

    def _save(self) -> None:
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            self.store_path.write_text(
                json.dumps(self.config, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.warning("保存 wake_words.json 失败: %s", exc)

    def compile_entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            words = list(self.config["words"])
        entries: List[Dict[str, Any]] = []
        for w in words:
            py, unsup = phrase_to_kws_pinyin(w)
            entries.append(
                {
                    "word": w,
                    "pinyin": py,
                    "syllable_count": len(py.split()) if py else 0,
                    "valid": bool(py) and len(py.split()) >= 2,
                    "unsupported_chars": unsup,
                }
            )
        return entries

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            now = time.time()
            rem = max(0, int(round(self.runtime["listening_until_ts"] - now))) if self.runtime["wake_status"] == "listening" else 0
            return {
                "ok": True,
                **copy.deepcopy(self.config),
                "compiled": self.compile_entries(),
                "presets": list(PRESET_WAKE_WORDS),
                "runtime": {
                    **copy.deepcopy(self.runtime),
                    "remaining_sec": rem,
                },
            }

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            changed = False
            action = str(patch.get("action", "")).strip().lower()

            if action == "reset_default":
                self.config["words"] = list(DEFAULT_WAKE_WORDS)
                self.config["threshold"] = 0.30
                self.config["mode"] = "wake_word"
                changed = True
            elif action == "add":
                raw_w = str(patch.get("word", "")).strip()
                if raw_w:
                    parts = [p.strip() for p in re.split(r"[,，、;\n]+", raw_w) if p.strip()]
                    for p in parts:
                        py, _ = phrase_to_kws_pinyin(p)
                        if not py or len(py.split()) < 2:
                            return {
                                "ok": False,
                                "error": f"唤醒词「{p}」需至少 2 个汉字或 2 个拼音音节（例如：团子、你好团子、灭霸）",
                                **self.get_state(),
                            }
                        if p not in self.config["words"]:
                            self.config["words"].append(p)
                            self.config["words"] = self.config["words"][:12]
                            changed = True
            elif action == "remove":
                raw_w = str(patch.get("word", "")).strip()
                if raw_w in self.config["words"]:
                    self.config["words"] = [w for w in self.config["words"] if w != raw_w]
                    if not self.config["words"]:
                        self.config["words"] = ["团子"]
                    changed = True
            elif action == "toggle":
                raw_w = str(patch.get("word", "")).strip()
                if raw_w:
                    if raw_w in self.config["words"]:
                        if len(self.config["words"]) > 1:
                            self.config["words"] = [w for w in self.config["words"] if w != raw_w]
                            changed = True
                    else:
                        py, _ = phrase_to_kws_pinyin(raw_w)
                        if py and len(py.split()) >= 2:
                            self.config["words"].append(raw_w)
                            self.config["words"] = self.config["words"][:12]
                            changed = True

            if "words" in patch and isinstance(patch["words"], list):
                cleaned_words: List[str] = []
                for item in patch["words"]:
                    w = str(item).strip()
                    if not w:
                        continue
                    py, _ = phrase_to_kws_pinyin(w)
                    if py and len(py.split()) >= 2 and w not in cleaned_words:
                        cleaned_words.append(w)
                if cleaned_words:
                    self.config["words"] = cleaned_words[:12]
                    changed = True

            if "mode" in patch and patch["mode"] in VALID_VOICE_MODES:
                if self.config["mode"] != patch["mode"]:
                    self.config["mode"] = patch["mode"]
                    changed = True

            if "enabled" in patch:
                self.config["enabled"] = bool(patch["enabled"])
                changed = True

            if "threshold" in patch:
                val = max(0.10, min(0.80, round(float(patch["threshold"]), 2)))
                if abs(self.config["threshold"] - val) >= 0.005:
                    self.config["threshold"] = val
                    changed = True

            if "session_timeout_sec" in patch:
                val_s = max(10, min(90, int(patch["session_timeout_sec"])))
                if self.config["session_timeout_sec"] != val_s:
                    self.config["session_timeout_sec"] = val_s
                    changed = True

            if "mic_sens" in patch and patch["mic_sens"] in ("near", "mid", "far"):
                if self.config["mic_sens"] != patch["mic_sens"]:
                    self.config["mic_sens"] = patch["mic_sens"]
                    changed = True

            if changed:
                self.config["version"] = int(self.config.get("version", 1)) + 1
                self._save()

            return self.get_state()

    def request_manual_action(self, action: str) -> Dict[str, Any]:
        """由触屏或网页请求立即唤醒(wake)或结束对话休眠(sleep)."""
        act = action.strip().lower()
        if act not in ("wake", "sleep", "reconnect"):
            return {"ok": False, "error": f"invalid_action:{act}"}
        with self._lock:
            self.runtime["manual_action"] = act
            self.runtime["manual_action_seq"] = int(self.runtime.get("manual_action_seq", 0)) + 1
            return self.get_state()

    def report_runtime(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        """由板端 starcone_voice_manager.py 实时回写当前唤醒/连接/聆听状态."""
        with self._lock:
            for key in (
                "wake_status",
                "last_triggered_word",
                "last_triggered_score",
                "last_triggered_at",
                "listening_until_ts",
                "kws_ready",
            ):
                if key in patch:
                    self.runtime[key] = patch[key]
            if patch.get("ack_manual_seq") == self.runtime.get("manual_action_seq"):
                self.runtime["manual_action"] = ""
            return self.get_state()
