#!/usr/bin/env python3
"""在华硕 GX10 上构建 7 类车载驾驶员声音情绪与声学感知数据集 (voice_dataset_v1).

数据来源（真实人声 + 声学事件 + 中文车载韵律补强，无标签捷径）：
1. 中科院自动化所 CASIA 真实中文情绪语音 (1200 条: angry/fear/happy/neutral/sad/surprise)
2. RAVDESS 真实专业演员情感语音 (1440 条, 24 位说话人, 严格按说话人 1-20/21-24 划分)
3. ESC-50 真实声学事件与环境噪声 (laughing/snoring/breathing/coughing/car_horn/siren/glass_breaking + 车内引擎/风雨底噪池)
4. 8 音色车载中文情绪与疑问/困倦韵律集 (覆盖全部 7 类，严格按音色+句子切分验证集，杜绝 TTS 音色捷径)
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import random
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple

import edge_tts
import librosa
import numpy as np
import pyarrow.parquet as pq
import soundfile as sf
from huggingface_hub import hf_hub_download, snapshot_download

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from robot_ai.brain.voice_emotion_schema import SAMPLE_RATE, VOICE_EMOTION_CLASSES  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("build_voice_dataset")

OUT_DIR = ROOT / "training" / "voice_dataset_v1"
WAV_DIR = OUT_DIR / "wavs"
NOISE_DIR = OUT_DIR / "noise_bank"

RAVDESS_FILES = [
    "data/train-00000-of-00002-94d632c9f1f51bbe.parquet",
    "data/train-00001-of-00002-bcaf733d4b46d6b2.parquet",
]
ESC50_FILES = [
    "data/train-00000-of-00002-2f1ab7b824ec751f.parquet",
    "data/train-00001-of-00002-27425e5c1846b494.parquet",
]

CASIA_MAP = {
    "happy": "happy",
    "angry": "angry_stress",
    "sad": "sad",
    "surprise": "surprised_alert",
    "fear": "surprised_alert",
    "neutral": "neutral_ambient",
}

RAVDESS_MAP = {
    "happy": "happy",
    "angry": "angry_stress",
    "disgust": "angry_stress",
    "sad": "sad",
    "surprised": "surprised_alert",
    "fearful": "surprised_alert",
    "neutral": "neutral_ambient",
    "calm": "neutral_ambient",
}

ESC50_TARGET_MAP = {
    "laughing": "happy",
    "snoring": "tired_yawn",
    "breathing": "tired_yawn",
    "coughing": "tired_yawn",
    "car_horn": "surprised_alert",
    "siren": "surprised_alert",
    "glass_breaking": "surprised_alert",
}

ESC50_AMBIENT_CATEGORIES = {
    "engine",
    "rain",
    "wind",
    "airplane",
    "train",
    "vacuum_cleaner",
    "washing_machine",
    "clock_tick",
}

# 8 位不同性别/年龄/口音中文神经发音人：前 6 位训练，后 2 位严格留出验证
TRAIN_VOICES = [
    "zh-CN-XiaoxiaoNeural",
    "zh-CN-YunxiNeural",
    "zh-CN-YunjianNeural",
    "zh-CN-XiaoyiNeural",
    "zh-CN-liaoning-XiaobeiNeural",
    "zh-TW-HsiaoChenNeural",
]
VAL_VOICES = [
    "zh-CN-YunyangNeural",
    "zh-CN-shaanxi-XiaoniNeural",
]

# 每类 30 条真实车载场景中文短句（训练与验证句子也完全拆分！）
ZH_PROMPTS: Dict[str, List[str]] = {
    "happy": [
        "哈哈哈，今天路上太顺畅啦，一路绿灯心情真好！",
        "太棒了！终于下班回家了，开心死了！",
        "哈哈，团子你真逗，笑死我了！",
        "哇塞，今天的晚霞也太美了吧，好开心呀！",
        "耶！抢到周末出游的票了，太爽啦！",
        "哈哈不错不错，这次导航选的路一点都不堵！",
        "心情超级好，放首欢快的歌一起唱吧！",
        "太好了，客户刚刚通过了方案，今天必须庆祝一下！",
        "哇哈哈，终于买到心仪好久的东西啦！",
        "今天运气爆棚，刚出停车场就有空位！",
        "开心开心，马上就能见到家人吃顿大餐了！",
        "哈哈，这首歌太好听了，越开越精神！",
        "真顺利啊，比预计早到了二十分钟，太棒了！",
        "嘻嘻，团子你这个表情也太可爱了吧！",
        "爽啊！高速上车少风景好，开起来太舒服了！",
        "太开心啦，朋友说今晚请客吃火锅！",
        "哈哈，刚刚那个笑话把我笑得停不下来！",
        "好耶，明天放假不用早起，可以睡到自然醒啦！",
        "真不错，洗完车亮晶晶的，看着心情就舒畅！",
        "哇，孩子这次考试拿了第一名，太骄傲了！",
        "嘿嘿，刚收到发奖金的通知，今晚加鸡腿！",
        "太赞了，雨停了还出了大太阳，空气真清新！",
        "哈哈，我就知道这条近路肯定快，省了半小时！",
        "美滋滋，周末去海边自驾游想想就激动！",
        "太好玩了，团子再来个搞笑的段子吧！",
        "哈哈哈，今天一切都顺顺利利的，太幸福了！",
        "真棒，终于把这周最难的项目搞定啦！",
        "哇，好久没这么轻松惬意地开车兜风了！",
        "太惊喜了，居然偶遇老同学了，聊得超开心！",
        "哈哈，油价降了加满一箱省了好多钱呢！",
    ],
    "angry_stress": [
        "怎么又强行加塞啊，有没有点规矩，真服了！",
        "前面那辆车磨磨蹭蹭的到底走不走啊，气死我了！",
        "烦死了！这破路天天修天天堵，一动不动！",
        "打个转向灯会死吗！差点蹭上我，太气人了！",
        "什么鬼导航啊，专门往最堵的巷子里带，烦透了！",
        "别一直按喇叭了行不行，前面红灯我能飞过去吗！",
        "真倒霉，连续吃了五个红灯，急死人了！",
        "远光灯能不能关一下，晃得根本看不清路，太缺德了！",
        "受不了了！开了四十分钟才挪了一公里，快崩溃了！",
        "谁这么停车啊，占两个车位让别人怎么进！",
        "别催别催了，都在堵车我有什么办法啊！",
        "气炸了，刚变道就被人恶意别车，真没素质！",
        "这早高峰简直让人抓狂，天天迟到烦死了！",
        "前面那个大货车占着快车道慢慢爬，急死我了！",
        "真是够了，会议又要延误，路上还堵成停车场！",
        "什么破天气，大雨下得雨刷都来不及刮，烦死人！",
        "刚才那人闯红灯吓死人，开车能不能长点心啊！",
        "又走错匝道了，绕一大圈得多花二十分钟，气死了！",
        "怎么哪哪都在施工围挡，一点提示都没有，服了！",
        "后面那车贴这么近干嘛，闪什么灯啊，烦死了！",
        "真让人上火，停车场转了三圈连个空位都没有！",
        "别磨叽了快起步啊，绿灯都亮五秒了还玩手机！",
        "心态崩了，今天干什么都不顺，路上还老被加塞！",
        "这收费站怎么只开一个窗口，排这么长队气死人！",
        "烦躁死了，空调吹得头疼，外面还堵得水泄不通！",
        "真是离谱，实线强行变道也不看看后视镜！",
        "催什么催，没看见前面有行人过马路吗，真没耐性！",
        "火大得很，这一路遇到三个龟速占道的，太窝火了！",
        "气死我了，刚洗的车又被旁边洒水车溅了一身泥！",
        "太让人抓狂了，这路口信号灯设计得简直反人类！",
    ],
    "sad": [
        "唉，今天被批评了一顿，心里好难受啊。",
        "算了，不想说了，感觉最近干什么都提不起劲。",
        "好累啊，忙了一整天却什么结果都没有，真委屈。",
        "唉，一个人开夜车回家，突然觉得好孤单。",
        "心里闷闷的，刚刚和家里人吵架了，好难过。",
        "真失望，准备了那么久的机会还是没通过。",
        "唉，怎么感觉压力越来越大，快撑不住了。",
        "有点想哭，今天真的太糟糕了，一件顺心事都没有。",
        "好失落啊，原本约好见面的朋友又放鸽子了。",
        "唉，看着窗外下雨，心情也跟着阴沉沉的。",
        "感觉自己好没用，这么简单的事都办砸了。",
        "好疲惫，不只是身体累，心里也空落落的。",
        "唉，又要离开家乡去外地打拼了，真舍不得。",
        "难过死了，养了好久的小猫今天生病住院了。",
        "不想回家面对一堆烦心事，在车里多待会儿吧。",
        "唉，努力了这么久还是被人误解，真的很心寒。",
        "今天丢了很重要的东西，找遍了也没找到，好懊恼。",
        "声音都有点哽咽了，其实我真的很委屈。",
        "唉，不知道以后该怎么办，越想越迷茫难过。",
        "真遗憾，最后还是错过了最想看的那场演出。",
        "好想找个人说说话，可翻遍通讯录却不知道打给谁。",
        "唉，老爸身体不太好，我却常年不在身边，好愧疚。",
        "心里堵得慌，车里安静得让人更难受。",
        "算了吧，也许我真的不适合干这份工作，太打击人了。",
        "唉，这一年过得磕磕绊绊的，挺心酸的。",
        "好难受，感觉付出这么多根本没人看在眼里。",
        "真低落，连平时最爱听的歌现在也听不进去。",
        "唉，雨越下越大，心里的委屈也压不住了。",
        "有点崩溃，每天连轴转却看不到尽头。",
        "难过啊，最好的同事要离职去别的城市了。",
    ],
    "tired_yawn": [
        "哈啊……好困啊，已经连续开了三个小时了。",
        "嗯……眼皮好沉，感觉快睁不开了。",
        "呼……真累啊，昨晚没睡好，现在哈欠连天。",
        "哈啊……前面还有多远才能到服务区歇会儿啊。",
        "唔……头好晕好困，中午饭吃饱了就想打瞌睡。",
        "哈啊……腰酸背痛的，精神实在集中不起来了。",
        "呼……熬夜加班到现在，开车都有点发懵了。",
        "哈啊……好想找个地方靠边眯十分钟啊。",
        "嗯……视线有点模糊了，眼睛干涩得厉害。",
        "哈啊……夜里跑高速太单调了，困得要命。",
        "呼……打了好几个大哈欠，真的顶不住了。",
        "唔……脑子转不动了，浑身乏力想睡觉。",
        "哈啊……这笔直的路开得我都快睡着了。",
        "呼……困死我了，能不能来点提神的办法。",
        "嗯……脖子僵硬得很，眼皮一直在打架。",
        "哈啊……凌晨两点还在赶路，真的太困了。",
        "唔……好累好困，连说话的力气都快没了。",
        "哈啊……感觉反应变慢了，得赶紧歇一歇。",
        "呼……昨天只睡了四个小时，现在困得发抖。",
        "嗯……车里暖风吹得我直犯迷糊，好想睡。",
        "哈啊……真撑不住了，帮我看看前面有休息区吗。",
        "呼……眼泪都打哈欠打出来了，实在太困了。",
        "唔……开了四百公里了，整个人都透支了。",
        "哈啊……脑袋昏昏沉沉的，怎么眨眼都醒不过来。",
        "嗯……好困呀，讲个笑话帮我提提神吧。",
        "呼……午后开车最容易犯困了，哈欠停不下来。",
        "哈啊……感觉眼皮重得像挂了铅一样。",
        "唔……真想立刻停下车躺平睡一觉。",
        "哈啊……太乏了，连握方向盘都觉得手沉。",
        "呼……困意一阵一阵往上涌，实在熬不住了。",
    ],
    "surprised_alert": [
        "哎呀！小心！前面那辆车突然急刹车了！",
        "卧槽！路中间怎么横倒了一棵大树！",
        "天哪！快看右边突然窜出来一只狗！",
        "哎哟！吓死我了，旁边那车差点撞上来！",
        "小心小心！前面好像滑坡落石了，快减速！",
        "啊！什么声音！是不是轮胎扎钉子爆胎了！",
        "哇！吓我一跳，这弯道盲区突然冒出个电动车！",
        "糟了！前面积水太深了，千万别冲过去！",
        "啊呀！这货车上掉下来一个大箱子，快躲开！",
        "天呐！前面三辆车追尾了，赶紧打双闪！",
        "卧槽！怎么突然窜出个人横穿马路，吓出冷汗！",
        "小心啊！右侧盲区有摩托车超车！",
        "哎呀妈呀！刚才差点打滑失控，心都提到嗓子眼了！",
        "啊！快刹车！前面临时施工没有摆警示牌！",
        "吓死人了！大风把广告牌吹到路中央了！",
        "什么情况！前面怎么突然浓烟滚滚的！",
        "哎呀！仪表盘突然亮红灯报警了，怎么回事！",
        "天哪！山坡上正在往下滚石头，赶紧停下！",
        "哇塞！这车逆行冲过来了，快往右边避让！",
        "啊！好险啊！就差十厘米就撞上了！",
        "小心！前面路面塌陷了一个大坑！",
        "哎哟喂！突然一个闪电打在前面，吓我一大跳！",
        "糟了糟了！刹车好像有点发软，注意车距！",
        "卧槽！前面那车门突然打开了，赶紧打方向！",
        "啊！快看左前方有牛群横穿公路！",
        "天啊！雨幕里突然出现一辆没开尾灯的货车！",
        "小心！隧道出口横风太大车子飘了一下！",
        "哎呀！前挡风玻璃被飞石砸出声响了！",
        "哇！警笛声怎么这么近，赶紧靠边让行！",
        "吓死我了！这老头乐突然左转不看路！",
    ],
    "confused_question": [
        "咦？前面这个路口到底是左转还是直行啊？",
        "嗯？刚刚导航说的是第二个出口还是第三个出口？",
        "奇怪，这个时间点怎么会突然这么堵呢？",
        "啥情况呀，前面为什么那么多车在掉头？",
        "哎？我刚才是不是把手机落在家里没带呀？",
        "诶？这个仪表盘上黄色的图标是什么意思来着？",
        "嗯？附近哪里有最近的加油站啊，能帮我查查吗？",
        "奇怪了，这条高架桥怎么突然封闭不让上了？",
        "咦？这是什么声音，是从后备箱传出来的吗？",
        "请问前面那个服务区能充电还是只能加油啊？",
        "嗯？我们现在开到哪儿了，离目的地还有几公里？",
        "诶？这条道是公交专用道吗，现在能不能走啊？",
        "奇怪，怎么导航突然重新规划路线了，前面出事了吗？",
        "咦？今天是不是限号来着，我这尾号能进城区吗？",
        "团子，你知不知道附近有没有口碑好一点的餐厅？",
        "嗯？刚才手机响了一下，是谁发来的消息呀？",
        "诶？前面那个蓝色的牌子上写的是限速八十还是六十？",
        "奇怪呀，空调明明调了二十二度怎么吹出来是热风？",
        "咦？这条隧道怎么这么长，到底还有几公里出去啊？",
        "啥意思呀，前面路口那个指示灯闪黄灯该不该停？",
        "嗯？今天下午目的地那边会不会下雨呀？",
        "诶？我记得上次走的是右边那条路，怎么这次不一样？",
        "奇怪，油表显示还能跑五十公里，够不够到下个出口？",
        "咦？车门刚才好像没关紧吧，怎么风声这么大？",
        "团子，帮我看看去机场走高速快还是走地面快？",
        "嗯？前面收费站走人工通道还是走电子通道啊？",
        "诶？我是不是错过刚才那个匝道口了？",
        "奇怪，这片区域怎么手机信号突然没了？",
        "咦？停车场入口是在大楼东边还是西边来着？",
        "请问现在走三环会不会比走绕城高速更省时间？",
    ],
    "neutral_ambient": [
        "现在车速保持在六十公里每小时，路况正常。",
        "前面直行两公里后右转进入主干道。",
        "今天天气多云，气温大约二十二度。",
        "一会儿顺路去超市买点水果和牛奶。",
        "我把文件放在副驾驶的背包里了。",
        "距离目的地还有十五公里，预计二十分钟到达。",
        "这条路平时车流量比较平稳，按正常速度开就行。",
        "刚加满油，表显续航还有六百公里。",
        "下午三点在会议室有一个常规项目同步会。",
        "把空调温度调到二十四度，风量设为两档。",
        "前面红绿灯排队大概需要等一个周期。",
        "我们按原定计划先去取快递再回家。",
        "当前胎压正常，四个轮子都在标准范围内。",
        "过完这座大桥之后沿着右侧车道行驶。",
        "明天的日程已经同步到日历里了。",
        "这条林荫大道两边的树长得挺整齐的。",
        "我先喝口水，等会儿绿灯了继续走。",
        "车机时间现在是上午十点十五分。",
        "把后备箱里的雨伞拿出来放门口就行。",
        "这段高速限速一百二，保持在中间车道开。",
        "刚才给同事回过电话了，东西明天寄出。",
        "油箱还剩一半，等明天上班顺路再加。",
        "目前路线畅通，不需要切换备选路线。",
        "下个路口直行穿过商业区就到了。",
        "这附近有个公园，平时散步的人挺多的。",
        "收到，我知道了，按正常节奏开过去就行。",
        "把音乐声音稍微调小一点，这样听导航更清楚。",
        "今晚大概七点半左右能到家吃晚饭。",
        "前方的路标写着距离下一个出口三公里。",
        "好的，先保持巡航状态，不用其他操作。",
    ],
}

PROSODY_STYLES: Dict[str, List[Tuple[str, str, str]]] = {
    "happy": [("+10%", "+8Hz", "+5%"), ("+16%", "+14Hz", "+8%"), ("+6%", "+5Hz", "+0%")],
    "angry_stress": [("+16%", "+6Hz", "+15%"), ("+24%", "+12Hz", "+20%"), ("+12%", "-4Hz", "+18%")],
    "sad": [("-22%", "-10Hz", "-12%"), ("-28%", "-16Hz", "-18%"), ("-16%", "-8Hz", "-10%")],
    "tired_yawn": [("-30%", "-14Hz", "-18%"), ("-38%", "-20Hz", "-22%"), ("-24%", "-12Hz", "-15%")],
    "surprised_alert": [("+22%", "+16Hz", "+18%"), ("+30%", "+22Hz", "+20%"), ("+15%", "+12Hz", "+15%")],
    "confused_question": [("+0%", "+4Hz", "+0%"), ("-6%", "+8Hz", "+0%"), ("+8%", "+6Hz", "+0%")],
    "neutral_ambient": [("+0%", "+0Hz", "+0%"), ("-4%", "-2Hz", "+0%"), ("+4%", "+2Hz", "+0%")],
}


def save_wav_16k(arr: np.ndarray, sr: int, dst: Path) -> float:
    if dst.exists() and dst.stat().st_size > 1000:
        return round(sf.info(str(dst)).duration, 3)
    arr = np.asarray(arr, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    if sr != SAMPLE_RATE:
        arr = librosa.resample(arr, orig_sr=sr, target_sr=SAMPLE_RATE)
    arr = arr - float(np.mean(arr))
    peak = float(np.max(np.abs(arr))) if len(arr) else 0.0
    if peak > 0.99:
        arr = arr / peak * 0.98
    dst.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(dst), arr.astype(np.float32), SAMPLE_RATE, subtype="PCM_16")
    return round(len(arr) / float(SAMPLE_RATE), 3)


def ingest_casia(records: List[Dict[str, Any]]) -> None:
    logger.info("[1/4] Downloading CASIA Chinese real emotional speech dataset...")
    local_dir = Path(
        snapshot_download(
            repo_id="BillyLin/CASIA_speech_emotion_recognition",
            repo_type="dataset",
        )
    )
    wavs = sorted((local_dir / "CASIA").rglob("*.wav"))
    logger.info("CASIA found %d wav files", len(wavs))
    rng = random.Random(42)
    by_cls: Dict[str, List[Path]] = {}
    for p in wavs:
        raw_cls = p.parent.name.lower()
        target = CASIA_MAP.get(raw_cls)
        if not target:
            continue
        by_cls.setdefault(target, []).append(p)

    count = 0
    for target, paths in sorted(by_cls.items()):
        by_sent: Dict[str, List[Path]] = {}
        for p in paths:
            parts = p.stem.split("-")
            sent_id = parts[0] if parts else p.stem
            by_sent.setdefault(sent_id, []).append(p)
        sent_ids = sorted(by_sent.keys())
        rng.shuffle(sent_ids)
        n_val_sents = max(1, int(round(len(sent_ids) * 0.2)))
        val_sents = set(sent_ids[:n_val_sents])

        for sent_id, spaths in by_sent.items():
            split = "val" if sent_id in val_sents else "train"
            for p in spaths:
                parts = p.stem.split("-")
                speaker = parts[-1] if len(parts) >= 3 else "unknown"
                data, sr = sf.read(str(p), dtype="float32")
                rel = f"wavs/{target}/casia_{p.parent.name}_{p.stem}.wav"
                dur = save_wav_16k(data, sr, OUT_DIR / rel)
                records.append({
                    "path": rel,
                    "label": target,
                    "split": split,
                    "source": "casia_zh_real",
                    "is_real_human": True,
                    "speaker": f"casia_{speaker}",
                    "orig_label": p.parent.name,
                    "duration": dur,
                })
                count += 1
    logger.info("CASIA ingested: %d clips", count)


def ingest_ravdess(records: List[Dict[str, Any]]) -> None:
    logger.info("[2/4] Downloading RAVDESS real speech emotion dataset...")
    count = 0
    for idx, fname in enumerate(RAVDESS_FILES):
        p = hf_hub_download(repo_id="xbgoose/ravdess", filename=fname, repo_type="dataset")
        t = pq.read_table(p)
        for i in range(t.num_rows):
            emo = str(t["emotion"][i].as_py()).lower()
            target = RAVDESS_MAP.get(emo)
            if not target:
                continue
            actor = int(t["actor"][i].as_py())
            split = "val" if actor >= 21 else "train"
            audio_dict = t["audio"][i].as_py()
            raw_bytes = audio_dict["bytes"]
            data, sr = sf.read(io.BytesIO(raw_bytes), dtype="float32")
            rel = f"wavs/{target}/ravdess_p{idx}_{i:04d}_a{actor:02d}_{emo}.wav"
            dur = save_wav_16k(data, sr, OUT_DIR / rel)
            records.append({
                "path": rel,
                "label": target,
                "split": split,
                "source": "ravdess_real",
                "is_real_human": True,
                "speaker": f"ravdess_actor_{actor:02d}",
                "orig_label": emo,
                "duration": dur,
            })
            count += 1
    logger.info("RAVDESS ingested: %d clips", count)


def ingest_esc50(records: List[Dict[str, Any]]) -> int:
    logger.info("[3/4] Downloading ESC-50 real acoustic events & cabin noise bank...")
    count = 0
    noise_count = 0
    for idx, fname in enumerate(ESC50_FILES):
        p = hf_hub_download(repo_id="ashraq/esc50", filename=fname, repo_type="dataset")
        t = pq.read_table(p)
        for i in range(t.num_rows):
            cat = str(t["category"][i].as_py()).lower()
            fold = int(t["fold"][i].as_py())
            audio_dict = t["audio"][i].as_py()
            raw_bytes = audio_dict["bytes"]

            if cat in ESC50_TARGET_MAP:
                target = ESC50_TARGET_MAP[cat]
                split = "val" if fold == 5 else "train"
                data, sr = sf.read(io.BytesIO(raw_bytes), dtype="float32")
                rel = f"wavs/{target}/esc50_f{fold}_{cat}_{idx}_{i:04d}.wav"
                dur = save_wav_16k(data, sr, OUT_DIR / rel)
                records.append({
                    "path": rel,
                    "label": target,
                    "split": split,
                    "source": "esc50_real",
                    "is_real_human": True,
                    "speaker": f"esc50_fold_{fold}",
                    "orig_label": cat,
                    "duration": dur,
                })
                count += 1
            elif cat in ESC50_AMBIENT_CATEGORIES:
                data, sr = sf.read(io.BytesIO(raw_bytes), dtype="float32")
                noise_rel = f"noise_bank/esc50_f{fold}_{cat}_{idx}_{i:04d}.wav"
                dur = save_wav_16k(data, sr, OUT_DIR / noise_rel)
                noise_count += 1
                if i % 2 == 0:
                    split = "val" if fold == 5 else "train"
                    rel = f"wavs/neutral_ambient/esc50_amb_f{fold}_{cat}_{idx}_{i:04d}.wav"
                    save_wav_16k(data, sr, OUT_DIR / rel)
                    records.append({
                        "path": rel,
                        "label": "neutral_ambient",
                        "split": split,
                        "source": "esc50_ambient_real",
                        "is_real_human": True,
                        "speaker": f"esc50_fold_{fold}",
                        "orig_label": cat,
                        "duration": dur,
                    })
                    count += 1

    rng = np.random.default_rng(123)
    for k in range(40):
        split = "val" if k >= 32 else "train"
        amp = float(rng.uniform(0.0005, 0.008))
        white = rng.normal(0.0, amp, size=SAMPLE_RATE * 3).astype(np.float32)
        kernel = np.ones(9, dtype=np.float32) / 9.0
        cabin_floor = np.convolve(white, kernel, mode="same")
        rel = f"wavs/neutral_ambient/cabin_quiet_{k:03d}.wav"
        dur = save_wav_16k(cabin_floor, SAMPLE_RATE, OUT_DIR / rel)
        records.append({
            "path": rel,
            "label": "neutral_ambient",
            "split": split,
            "source": "cabin_quiet_synth",
            "is_real_human": False,
            "speaker": "cabin_floor",
            "orig_label": "quiet",
            "duration": dur,
        })
        count += 1

    logger.info("ESC-50 ingested: %d clips + %d noise_bank clips", count, noise_count)
    return noise_count


async def generate_zh_prosodic_clips(records: List[Dict[str, Any]]) -> None:
    logger.info("[4/4] Generating balanced 8-voice Chinese driving prosodic clips across all 7 classes (fast balanced mode)...")
    sem = asyncio.Semaphore(16)
    tts_proxy = os.environ.get("EDGE_TTS_PROXY") or os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
    specs = []

    for cls in VOICE_EMOTION_CLASSES:
        prompts = ZH_PROMPTS[cls]
        styles = PROSODY_STYLES[cls]
        # 精选均衡配比：confused_question & tired_yawn 18句x6音色=108训练，其余5类已有海量真实语音，10句x6音色=60训练；全部7类统一4未见句x2未见音色=16验证
        n_train_p = 18 if cls in ("confused_question", "tired_yawn") else 10
        train_prompts = prompts[:n_train_p]
        val_prompts = prompts[24:28]

        for p_idx, text in enumerate(train_prompts):
            for v_idx, voice in enumerate(TRAIN_VOICES):
                rate, pitch, volume = styles[(p_idx + v_idx) % len(styles)]
                rel = f"wavs/{cls}/zh_tr_{v_idx}_{p_idx:02d}_0.wav"
                specs.append((cls, "train", voice, text, rate, pitch, volume, rel))

        for p_idx, text in enumerate(val_prompts):
            for v_idx, voice in enumerate(VAL_VOICES):
                style_list = [styles[(p_idx + v_idx) % len(styles)], styles[(p_idx + v_idx + 1) % len(styles)]]
                for s_i, (rate, pitch, volume) in enumerate(style_list):
                    rel = f"wavs/{cls}/zh_va_{v_idx}_{p_idx:02d}_{s_i}.wav"
                    specs.append((cls, "val", voice, text, rate, pitch, volume, rel))

    logger.info("Total Chinese prosodic clips scheduled: %d", len(specs))

    async def worker(spec):
        cls, split, voice, text, rate, pitch, volume, rel = spec
        dst = OUT_DIR / rel
        if dst.exists() and dst.stat().st_size > 1000:
            data, sr = sf.read(str(dst), dtype="float32")
            return {
                "path": rel,
                "label": cls,
                "split": split,
                "source": "zh_driving_prosodic",
                "is_real_human": False,
                "speaker": voice,
                "orig_label": cls,
                "duration": round(len(data) / float(sr), 3),
            }
        async with sem:
            for attempt in range(3):
                tmp_path = None
                try:
                    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
                        tmp_path = tf.name
                    comm = edge_tts.Communicate(
                        text,
                        voice=voice,
                        rate=rate,
                        pitch=pitch,
                        volume=volume,
                        proxy=tts_proxy,
                    )
                    await comm.save(tmp_path)
                    data, sr = sf.read(tmp_path, dtype="float32")
                    dur = save_wav_16k(data, sr, dst)
                    return {
                        "path": rel,
                        "label": cls,
                        "split": split,
                        "source": "zh_driving_prosodic",
                        "is_real_human": False,
                        "speaker": voice,
                        "orig_label": cls,
                        "duration": dur,
                    }
                except Exception as e:
                    if attempt == 2:
                        logger.warning("TTS failed %s: %s", rel, e)
                        return None
                    await asyncio.sleep(0.6 * (attempt + 1))
                finally:
                    if tmp_path and os.path.exists(tmp_path):
                        os.unlink(tmp_path)
        return None

    t0 = time.time()
    results = await asyncio.gather(*(worker(s) for s in specs))
    ok = [r for r in results if r is not None]
    records.extend(ok)
    logger.info("Chinese prosodic clips generated: %d/%d in %.1fs", len(ok), len(specs), time.time() - t0)


def main() -> None:
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    WAV_DIR.mkdir(parents=True, exist_ok=True)
    NOISE_DIR.mkdir(parents=True, exist_ok=True)

    records: List[Dict[str, Any]] = []
    ingest_casia(records)
    ingest_ravdess(records)
    noise_count = ingest_esc50(records)
    asyncio.run(generate_zh_prosodic_clips(records))

    train_rows = [r for r in records if r["split"] == "train"]
    val_rows = [r for r in records if r["split"] == "val"]

    rng = random.Random(42)
    rng.shuffle(train_rows)
    rng.shuffle(val_rows)

    for fname, rows in [("train.jsonl", train_rows), ("val.jsonl", val_rows)]:
        with open(OUT_DIR / fname, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    stats = {
        "total": len(records),
        "train": len(train_rows),
        "val": len(val_rows),
        "noise_bank": noise_count,
        "train_by_class": dict(Counter(r["label"] for r in train_rows)),
        "val_by_class": dict(Counter(r["label"] for r in val_rows)),
        "by_source": dict(Counter(r["source"] for r in records)),
        "real_human_train": sum(1 for r in train_rows if r["is_real_human"]),
        "real_human_val": sum(1 for r in val_rows if r["is_real_human"]),
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (OUT_DIR / "dataset_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("=== DATASET BUILD COMPLETE ===\n%s", json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
