"""松果 CAM 四页一体 Web UI 服务（全同源反代 /api/*，手机热点扫码零跨域）：
  1. / 或 /face     -> 松果触摸屏纯净全屏大眼睛（重力惯性眼神 + 远距路障高危警报条 + 驾驶负荷门控胶囊 + Muse 挥手确认条）
  2. /settings      -> 车主账号、可选模型商热切换、下车防遗忘清单自由编辑、Muse Webhook 与高德导航 Key 配置
  3. /director      -> 成员5 台下手机无线导演遥控台（远距路障预警 / Muse 安全门控 / 熄火遗忘 / 导航与传感联调）
  4. /journal       -> 《燃油车 AI 副驾 · 今日出行情绪与旅拍手账》（支持 GX10 一键总结）
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

from robot_ai.net_utils import urlopen_smart
from robot_ai.pinecone.debug_hub_html import DEBUG_HUB_HTML
from robot_ai.pinecone.mobile_app_html import MOBILE_APP_HTML

logger = logging.getLogger(__name__)

_ASSETS_DIR = Path(__file__).resolve().parent.parent.parent / "assets"

_TUANZI_LIVE_SYNC_SNIPPET = r"""
  /* === StarCone Live AI Backend Bridge (auto-injected) === */
  (function startStarConeLiveSync() {
    let _lastSkin = "";
    let _lastState = "";
    let _lastMoku = -1;
    async function _syncFromStarCone() {
      try {
        const res = await fetch("/api/v1/state");
        const data = await res.json();
        const ui = data && data.ui_state;
        if (!ui) return;
        if (ui.active_skin && ui.active_skin !== _lastSkin) {
          _lastSkin = ui.active_skin;
          if (typeof applySkin === "function") applySkin(ui.active_skin);
        }
        const st = ui.tuanzi_state || "idle";
        if (st !== _lastState) {
          _lastState = st;
          if (typeof face !== "undefined" && typeof face.setState === "function") {
            face.setState(st);
          }
        }
        if (typeof ui.moku_count === "number" && _lastMoku !== -1 && ui.moku_count > _lastMoku) {
          if (typeof face !== "undefined") {
            if (typeof face.setState === "function") face.setState("moku");
            if (typeof face.taffyTap === "function" && face.skin === "taffy") face.taffyTap();
          }
        }
        _lastMoku = typeof ui.moku_count === "number" ? ui.moku_count : _lastMoku;
      } catch (e) {}
    }
    setInterval(_syncFromStarCone, 350);
    _syncFromStarCone();
  })();
"""


def _load_tuanzi_live_html() -> Optional[bytes]:
    src = _ASSETS_DIR / "tuanzi_face.html"
    if not src.exists():
        return None
    raw = src.read_text(encoding="utf-8")
    anchor = "})();\n\n</script>"
    if anchor in raw:
        raw = raw.replace(anchor, _TUANZI_LIVE_SYNC_SNIPPET + "\n" + anchor, 1)
    elif "})();" in raw:
        idx = raw.rfind("})();")
        raw = raw[:idx] + _TUANZI_LIVE_SYNC_SNIPPET + "\n" + raw[idx:]
    return raw.encode("utf-8")

# ===== 页面 1：/face 松果触摸屏纯净全屏萌脸 =====
FACE_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no" />
<title>星果 StarCone · 燃油车 AI 行动副驾屏</title>
<style>
  :root { --glow: #00C8FF; --bg: #050810; --eye-tx: 0px; --eye-ty: 0px; --tilt: 0deg; }
  * { box-sizing: border-box; margin: 0; padding: 0; user-select: none; -webkit-tap-highlight-color: transparent; }
  html, body {
    width: 100%; height: 100%; overflow: hidden;
    background: radial-gradient(circle at 50% 44%, #101E34 0%, var(--bg) 74%);
    color: #EAF6FF; font-family: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
    display: flex; flex-direction: column; align-items: center; justify-content: space-between;
    padding: 12px 16px 14px;
  }
  .hud-top {
    width: 100%; display: flex; justify-content: space-between; align-items: center;
    font-size: 12px; color: rgba(205, 228, 255, 0.78); gap: 6px; flex-wrap: wrap;
  }
  .pill {
    padding: 4px 10px; border-radius: 999px;
    background: rgba(255,255,255,0.07); border: 1px solid rgba(255,255,255,0.13);
    text-decoration: none; color: inherit;
  }
  .pill.high-load { background: rgba(255,140,0,0.22); border-color: #FF9900; color: #FFD27D; font-weight: 600; }
  .pill.nav-pill { background: rgba(0,220,160,0.16); border-color: #00E5A8; color: #8BFFDC; }

  .banner {
    width: min(94vw, 560px); border-radius: 14px; padding: 8px 14px; text-align: center;
    font-size: 14px; font-weight: 600; display: none; margin: 4px 0;
  }
  .banner.hazard {
    display: block; background: rgba(255, 28, 0, 0.25); border: 2px solid #FF3311;
    color: #FFE4DF; box-shadow: 0 0 28px rgba(255, 45, 0, 0.55); animation: alertPulse 0.35s infinite alternate;
  }
  .banner.muse-wait {
    display: block; background: rgba(0, 200, 255, 0.16); border: 1px solid #00D8FF; color: #C5F4FF;
  }
  .banner.muse-defer {
    display: block; background: rgba(255, 160, 0, 0.18); border: 1px solid #FFA500; color: #FFE1A6;
  }

  .face-wrap { flex: 1; width: 100%; display: flex; align-items: center; justify-content: center; }
  .face-stage {
    position: relative; width: min(86vw, 430px); height: min(50vh, 250px);
    border-radius: 54px; background: #060A13; border: 3px solid var(--glow);
    box-shadow: 0 0 46px color-mix(in srgb, var(--glow) 60%, transparent), inset 0 0 34px color-mix(in srgb, var(--glow) 18%, transparent);
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    cursor: pointer; transition: border-color 0.3s, box-shadow 0.3s, transform 0.16s ease-out;
    transform: rotate(var(--tilt));
  }
  .face-stage.rainbow { animation: rainbowGlow 2.4s linear infinite; }
  .face-stage.blink, .face-stage.alert_brake, .face-stage.alert_hazard { animation: alertPulse 0.32s ease-in-out infinite alternate; }
  .face-stage.motion-nod { animation: animNod 0.55s ease-in-out 2; }
  .face-stage.motion-shake_head { animation: animShake 0.42s ease-in-out 2; }
  .face-stage.motion-happy_dance { animation: animDance 0.65s ease-in-out 2; }
  .face-stage.motion-brake_brace { animation: animBrace 0.3s ease-in-out 3; }

  @keyframes rainbowGlow {
    0% { border-color: #ff3366; box-shadow: 0 0 48px #ff3366; }
    33% { border-color: #00ffcc; box-shadow: 0 0 48px #00ffcc; }
    66% { border-color: #7755ff; box-shadow: 0 0 48px #7755ff; }
    100% { border-color: #ff3366; box-shadow: 0 0 48px #ff3366; }
  }
  @keyframes alertPulse { from { opacity: 1; } to { opacity: 0.45; } }
  @keyframes animNod { 0%,100%{transform:translateY(0) rotate(var(--tilt));} 50%{transform:translateY(14px) rotate(var(--tilt));} }
  @keyframes animShake { 0%,100%{transform:translateX(0);} 25%{transform:translateX(-14px);} 75%{transform:translateX(14px);} }
  @keyframes animDance { 0%,100%{transform:rotate(-5deg);} 50%{transform:rotate(5deg);} }
  @keyframes animBrace { 0%,100%{transform:scale(1);} 50%{transform:scale(0.92) translateY(8px);} }

  .eyes-row {
    display: flex; gap: 72px; align-items: center; justify-content: center;
    transform: translate(var(--eye-tx), var(--eye-ty));
    transition: transform 0.16s cubic-bezier(0.22, 1, 0.36, 1);
  }
  .eye {
    position: relative; width: 66px; height: 80px; background: var(--glow); border-radius: 33px;
    box-shadow: 0 0 24px var(--glow); transition: all 0.24s cubic-bezier(0.34, 1.56, 0.64, 1);
    animation: idleBlink 4.8s infinite; overflow: hidden;
  }
  .eye::after { content: ""; position: absolute; top: 12px; right: 12px; width: 15px; height: 15px; border-radius: 50%; background: rgba(255,255,255,0.85); }
  @keyframes idleBlink { 0%, 93%, 100% { transform: scaleY(1); } 96% { transform: scaleY(0.08); } }

  .emo-happy .eye { height: 36px; border-radius: 36px 36px 12px 12px; }
  .emo-shy .eye { height: 28px; border-radius: 30px 30px 10px 10px; background: #FF77BB; box-shadow: 0 0 24px #FF77BB; }
  .emo-curious .eye:first-child { height: 88px; width: 72px; }
  .emo-curious .eye:last-child { height: 62px; width: 58px; }
  .emo-thinking .eye { height: 24px; width: 62px; }
  .emo-sleepy .eye { height: 10px; border-radius: 8px; opacity: 0.5; animation: none; }
  .emo-dizzy .eye { border-radius: 16px; transform: rotate(28deg) scale(0.86); background: #FF6622; }
  .emo-alert .eye { height: 50px; border-radius: 14px; background: #FF2818; box-shadow: 0 0 32px #FF2818; transform: skewX(-8deg); }
  .emo-surprised .eye { height: 90px; width: 74px; border-radius: 37px; }
  .emo-proud .eye { height: 44px; border-radius: 38px 38px 14px 14px; }

  .blush-row { display: flex; gap: 175px; position: absolute; top: 61%; opacity: 0; transition: opacity 0.3s; }
  .emo-shy .blush-row, .emo-happy .blush-row { opacity: 0.85; }
  .blush { width: 32px; height: 14px; border-radius: 50%; background: #FF5E9E; filter: blur(5px); }

  .mouth { margin-top: 24px; width: 38px; height: 14px; border-bottom: 4px solid var(--glow); border-radius: 0 0 24px 24px; transition: all 0.2s; }
  .state-SPEAKING .mouth, .state-ALERT .mouth {
    height: 24px; width: 46px; background: color-mix(in srgb, var(--glow) 24%, transparent);
    border: 3px solid var(--glow); border-radius: 14px 14px 24px 24px; animation: talkMouth 0.24s infinite alternate;
  }
  @keyframes talkMouth { from { transform: scaleY(0.5); } to { transform: scaleY(1.16); } }

  .subtitle-bar { width: 100%; max-width: 680px; text-align: center; min-height: 50px; display: flex; flex-direction: column; gap: 3px; }
  .sub-ai { font-size: clamp(14px, 2.6vw, 20px); font-weight: 600; color: #FFFFFF; line-height: 1.38; }
  .sub-meta { font-size: 12px; color: rgba(168, 200, 232, 0.72); }
</style>
</head>
<body>
  <div class="hud-top">
    <div style="display:flex;gap:6px;flex-wrap:wrap;">
      <span class="pill" id="statePill">IDLE</span>
      <span class="pill" id="loadPill">驾驶平稳</span>
      <span class="pill nav-pill" id="navPill" style="display:none;"></span>
    </div>
    <div style="display:flex;gap:6px;">
      <a class="pill" href="/tuanzi">四皮肤动态屏</a>
      <a class="pill" href="/settings">设置/清单</a>
      <a class="pill" href="/journal">手账</a>
      <a class="pill" href="/director">遥控</a>
    </div>
  </div>

  <div class="banner" id="alertBanner"></div>

  <div class="face-wrap">
    <div class="face-stage emo-neutral state-IDLE" id="faceStage" onclick="tapWake()">
      <div class="eyes-row"><div class="eye"></div><div class="eye"></div></div>
      <div class="blush-row"><div class="blush"></div><div class="blush"></div></div>
      <div class="mouth"></div>
    </div>
  </div>

  <div class="subtitle-bar">
    <div class="sub-ai" id="subAi">你好，我是星果！替你盯前路、办杂事、熄火记物品。</div>
    <div class="sub-meta" id="subMeta">轻触屏面可唤醒 · 松果内置模型优先</div>
  </div>

<script>
function applyState(data) {
  const ui = data.ui_state || data;
  if (!ui) return;
  const root = document.documentElement.style;
  root.setProperty("--glow", ui.light_hex || "#00C8FF");

  const fm = ui.face_motion || {motion: "idle", eye_x: 0, eye_y: 0, tilt_deg: 0};
  const imu = ui.imu_physics || {eye_x: 0, eye_y: 0, tilt_deg: 0};
  const ex = Math.max(-1, Math.min(1, (fm.eye_x || 0) + (imu.eye_x || 0)));
  const ey = Math.max(-1, Math.min(1, (fm.eye_y || 0) + (imu.eye_y || 0)));
  root.setProperty("--eye-tx", `${(ex * 30).toFixed(1)}px`);
  root.setProperty("--eye-ty", `${(ey * 20).toFixed(1)}px`);
  root.setProperty("--tilt", `${((fm.tilt_deg || 0) + (imu.tilt_deg || 0)).toFixed(1)}deg`);

  const stage = document.getElementById("faceStage");
  const cls = ["face-stage", `emo-${ui.emotion || "neutral"}`, `state-${ui.state || "IDLE"}`];
  if (["rainbow", "blink", "alert_brake", "alert_hazard"].includes(ui.light_mode)) cls.push(ui.light_mode);
  if (fm.motion && fm.motion !== "idle") cls.push(`motion-${fm.motion}`);
  stage.className = cls.join(" ");

  document.getElementById("statePill").textContent = `${ui.state} · ${ui.active_provider_label || ui.active_provider}`;
  const loadEl = document.getElementById("loadPill");
  if (ui.driving_load === "high") {
    loadEl.textContent = `高负荷: ${ui.driving_load_reason || "暂缓打扰"}`;
    loadEl.className = "pill high-load";
  } else {
    loadEl.textContent = "驾驶平稳";
    loadEl.className = "pill";
  }

  const navEl = document.getElementById("navPill");
  if (ui.active_nav) {
    navEl.style.display = "inline-block";
    navEl.textContent = `导航: ${ui.active_nav.destination} · 预计 ${ui.active_nav.eta_str} 达`;
  } else {
    navEl.style.display = "none";
  }

  const banner = document.getElementById("alertBanner");
  if (ui.active_hazard) {
    banner.className = "banner hazard";
    banner.textContent = `⚠️ 远处突发路障预警：${ui.active_hazard.label_zh} (${ui.active_hazard.latency_ms}ms) · 请提前减速避让！`;
  } else if (ui.pending_muse) {
    if (ui.pending_muse.status === "deferred_high_load") {
      banner.className = "banner muse-defer";
      banner.textContent = `🛡️ 驾驶高负荷已暂缓打扰：${ui.pending_muse.title}（车稳后自动确认）`;
    } else {
      banner.className = "banner muse-wait";
      banner.textContent = `✋ Muse 待授权：${ui.pending_muse.title} —— 挥手或轻拍机身确认执行`;
    }
  } else {
    banner.className = "banner";
  }

  if (ui.subtitle_ai) document.getElementById("subAi").textContent = ui.subtitle_ai;
  document.getElementById("subMeta").textContent = ui.subtitle_user
    ? `${ui.subtitle_user}  |  引擎: ${ui.source_engine || "-"}`
    : `引擎: ${ui.source_engine || "就绪"} · 轻触屏面物理唤醒`;
}

async function tapWake() {
  const res = await fetch("/api/v1/interact/wake", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({trigger: "screen_touch", synthesize_audio: true})
  });
  applyState(await res.json());
}
async function poll() {
  try { applyState(await (await fetch("/api/v1/state")).json()); } catch (e) {}
}
setInterval(poll, 350);
poll();
</script>
</body>
</html>
"""

# ===== 页面 2：/settings 账号、多模型商、下车遗忘清单编辑、Muse Webhook 与高德导航 Key =====
SETTINGS_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>车主设置 · 模型商 / 下车清单 / Muse 与导航</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #0B1220; color: #EAF4FF; font-family: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif; padding: 16px; max-width: 860px; margin: 0 auto; line-height: 1.5; }
  .nav { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; flex-wrap: wrap; gap: 8px; }
  .nav a { color: #7CC7FF; text-decoration: none; padding: 6px 12px; background: #14223A; border-radius: 10px; font-size: 13px; }
  .card { background: #121D33; border: 1px solid rgba(255,255,255,0.1); border-radius: 16px; padding: 15px; margin-bottom: 14px; }
  h2 { font-size: 15px; margin-bottom: 10px; color: #8DD2FF; }
  label { display: block; font-size: 12px; color: #9BB4D0; margin: 6px 0 3px; }
  input, select { width: 100%; padding: 8px 11px; border-radius: 9px; border: 1px solid rgba(255,255,255,0.18); background: #0A101D; color: #fff; font-size: 13px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px; }
  .provider-item { border: 1px solid rgba(255,255,255,0.12); border-radius: 12px; padding: 11px; margin-bottom: 10px; background: rgba(8,14,26,0.6); }
  .provider-item.active { border-color: #00D4FF; box-shadow: 0 0 16px rgba(0,212,255,0.2); }
  .tag { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: #1B3354; color: #7EE3FF; }
  .tag.ok { background: #103D2E; color: #5BFFB0; }
  .btn-row { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
  button { padding: 7px 13px; border-radius: 9px; border: 1px solid rgba(255,255,255,0.18); background: #1B2E4E; color: #fff; cursor: pointer; font-size: 13px; }
  button.primary { background: #0080D8; border-color: #35B2FF; font-weight: 600; }
  .chip-row { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0; }
  .chip { display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px; border-radius: 999px; background: #162644; border: 1px solid rgba(255,255,255,0.14); font-size: 13px; }
  .chip.temp { background: #3A2C12; border-color: #FFB830; color: #FFE19C; }
  .toast { padding: 10px 14px; border-radius: 10px; background: #133A2E; color: #7CFFBF; margin-bottom: 12px; display: none; font-size: 13px; }
</style>
</head>
<body>
  <div class="nav">
    <h1 style="font-size:19px;">车主设置 · 唤醒词 / 模型商 / 下车清单 / Muse & 导航</h1>
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
      <a href="/debug" style="background:#0e4a4e;color:#9efffa;font-weight:600;">集成调试台</a>
      <a href="/tuanzi">四皮肤动态屏</a>
      <a href="/face">纯享副驾屏</a>
      <a href="/director">导演遥控台</a>
      <a href="/journal">出行手账</a>
      <button style="background:#8F1D24;color:#FFF;border:1px solid #E64A4E;font-weight:600;padding:6px 12px;border-radius:10px;" onclick="exitToLauncher()">退出回松果开机桌面</button>
    </div>
  </div>
  <div class="toast" id="toast"></div>

  <div class="card" style="border-color:rgba(0,225,210,0.35);">
    <h2>0. 🎙 自定义语音唤醒词（默认「团子」· 板端 NPU 离线防旁人闲聊误触发）</h2>
    <div style="font-size:12px;color:#93B7DB;margin-bottom:8px;" id="wakeRuntimeBar">状态加载中...</div>
    <div class="grid">
      <div>
        <label>语音触发模式</label>
        <select id="wakeMode" onchange="saveWakeConfig()">
          <option value="wake_word">语音词唤醒（推荐 · 离线 NPU 听「团子」，旁人闲聊 0 误触）</option>
          <option value="tap_talk">点按对讲（待机硬件静音，点松果屏幕说话）</option>
          <option value="always_on">常开对话（安静车内连续收音）</option>
        </select>
      </div>
      <div>
        <label>唤醒词判定灵敏度（越低越灵敏，越高越防误触）</label>
        <select id="wakeThreshold" onchange="saveWakeConfig()">
          <option value="0.20">极灵敏 (0.20 · 轻声即可唤醒)</option>
          <option value="0.30">标准推荐 (0.30 · 展厅/车内均衡)</option>
          <option value="0.45">严格防误触 (0.45 · 极吵环境推荐)</option>
          <option value="0.60">超严格 (0.60 · 需近距离清晰吐字)</option>
        </select>
      </div>
      <div>
        <label>单次唤醒静默休眠时间</label>
        <select id="wakeTimeout" onchange="saveWakeConfig()">
          <option value="15">15 秒无人说话自动休眠</option>
          <option value="24">24 秒（推荐 · 对话自动续期）</option>
          <option value="45">45 秒长对话窗口</option>
        </select>
      </div>
      <div>
        <label>自定义添加任意中文触发词（支持多个词用逗号隔开，至少2字）</label>
        <div style="display:flex;gap:6px;">
          <input id="newWakeWordInput" placeholder="如：团子、灭霸、塔菲、小宝贝、车机醒醒" onkeydown="if(event.key==='Enter')addWakeWord()" />
          <button class="primary" onclick="addWakeWord()">添加</button>
        </div>
      </div>
    </div>
    <label style="margin-top:10px;">当前生效的语音触发词（已自动编译为 NPU 拼音，点击 × 删除）：</label>
    <div class="chip-row" id="wakeWordsList"></div>
    <label>一键快捷添加常用词：</label>
    <div class="chip-row" id="wakePresetRow"></div>
    <div class="btn-row">
      <button class="primary" onclick="wakeManualAction('wake')">🎙 立即手动唤醒说话</button>
      <button onclick="wakeManualAction('sleep')">🔇 结束对话回待机</button>
      <button onclick="resetWakeWords()">恢复默认（团子）</button>
    </div>
  </div>

  <div class="card">
    <h2>1. 下车防遗忘物品清单 & 待办事项（默认常带自由编辑 + 对话自动记临时物品）</h2>
    <div class="grid">
      <div>
        <label>熄火语音提醒风格</label>
        <select id="remindStyle" onchange="saveReminders()">
          <option value="warm">温柔贴心（默认）</option>
          <option value="concise">极简干练</option>
          <option value="strict">强安全核对（含拉手刹锁车门）</option>
        </select>
      </div>
      <div>
        <label>新增固定常带物品</label>
        <div style="display:flex;gap:6px;"><input id="newPermInput" placeholder="如：门禁卡 / 折叠伞" /><button class="primary" onclick="addPerm()">添加</button></div>
      </div>
      <div>
        <label>手动记一条待办事项</label>
        <div style="display:flex;gap:6px;"><input id="newTodoInput" placeholder="如：下车去快递驿站拿包裹" /><button onclick="addTodo()">加待办</button></div>
      </div>
    </div>
    <label style="margin-top:10px;">固定下车必带清单（点击可勾选启用或删除）：</label>
    <div class="chip-row" id="permList"></div>
    <label>本次行程临时物品（支持随口说“把合同放后备箱了”自动捕捉，熄火提醒后自动清空）：</label>
    <div class="chip-row" id="tempList"></div>
    <label>驻车待办事项：</label>
    <div class="chip-row" id="todoList"></div>
  </div>

  <div class="card">
    <h2>2. 云端无线 MCP / 多平台机器人账号 & 联网导航（高德 Web API）</h2>
    <div style="font-size:12.5px;color:#9BB4D0;margin-bottom:8px;">
      已升级支持接入任意标准 <strong>Cloud MCP Server</strong>（高德/飞书/Notion/Zapier/n8n/GX10）及 <strong>10 大平台机器人账号</strong>（飞书加签/企微/钉钉/Server酱微信/PushPlus/Bark/Telegram/Home Assistant），推荐前往 <a href="/debug" style="color:#7EE3FF;">/debug → Muse 手机联动</a> 或 <a href="/app" style="color:#7EE3FF;">/app 车主伴侣页</a> 可视化管理与一键实测。
    </div>
    <div class="grid">
      <div>
        <label>兼容快捷单通道 Webhook URL（可选）</label>
        <input id="webhookUrl" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/... 或 https://api.day.app/你的Key" />
      </div>
      <div>
        <label>高德地图 Web API Key（留空则使用内置高速路网估算兜底）</label>
        <input id="amapKey" type="password" placeholder="填入高德 Web 服务 Key" />
      </div>
      <div>
        <label>出发城市（导航默认城市）</label>
        <input id="originCity" placeholder="杭州" />
      </div>
    </div>
    <div class="btn-row">
      <button class="primary" onclick="saveIntegrations()">保存导航与快捷通道</button>
      <button onclick="location.href='/debug'">前往云端 MCP & 多平台机器人中心 →</button>
    </div>
  </div>

  <div class="card">
    <h2>3. 远距路障识别引擎（松果本机内嵌离线模型 ↔ 联网微调 MiniCPM-V 自由切换）</h2>
    <div id="hazardLocalBadge" style="font-size:12.5px;color:#7CFFBF;margin-bottom:10px;">正在检测松果本机内嵌路障模型状态...</div>
    <div class="grid">
      <div>
        <label>路障视觉识别运行模式</label>
        <select id="hazardEngineMode">
          <option value="local_first">松果本机离线优先（推荐 · 断网/无超算独立预警）</option>
          <option value="local_only">纯本机离线模式（零流量 · 仅用松果内嵌模型）</option>
          <option value="hybrid">双引擎协同（松果本机初筛 + 联网微调 MiniCPM-V 复核）</option>
          <option value="vlm_first">联网微调 MiniCPM-V 优先（断网自动回退松果本机）</option>
        </select>
      </div>
    </div>
    <div class="btn-row">
      <button class="primary" onclick="saveHazardVision()">保存路障引擎模式</button>
      <button onclick="testHazardScanNow()">📷 立即真镜头实测一次</button>
    </div>
  </div>

  <div class="card" style="border-color:rgba(126,227,255,0.28);">
    <h2>4. 声音情绪实时感知引擎（7 类车载情绪 · 8.49MB 端侧离线 ONNX）</h2>
    <div id="veLocalBadge" style="font-size:12.5px;color:#7CFFBF;margin-bottom:10px;">正在检测端侧语音情绪 ONNX 模型状态...</div>
    <div class="grid">
      <div>
        <label>声音情绪推理引擎</label>
        <select id="veEngine">
          <option value="edge">松果本机离线 ONNX 优先（8.49MB · 断网可用）</option>
          <option value="gx10">华硕 GX10 WavLM GPU（局域网超算高精度）</option>
          <option value="auto">自动协同（GX10 优先 · 离线 ONNX 自动兜底）</option>
        </select>
      </div>
      <div>
        <label>华硕 GX10 语音情绪服务地址</label>
        <input id="veGx10Url" placeholder="http://172.20.10.5:8088/v1/voice/emotion" />
      </div>
    </div>
    <div class="chip-row" style="margin-top:10px;">
      <label class="chip" style="margin:0;cursor:pointer;color:#EAF4FF;">
        <input type="checkbox" id="veEnabled" style="width:auto;" checked />
        <span>启用声音情绪感知</span>
      </label>
      <label class="chip" style="margin:0;cursor:pointer;color:#EAF4FF;">
        <input type="checkbox" id="veAutoReact" style="width:auto;" checked />
        <span>自动联动团子表情与木鱼/提神灯</span>
      </label>
      <label class="chip" style="margin:0;cursor:pointer;color:#EAF4FF;">
        <input type="checkbox" id="veSpeakReply" style="width:auto;" checked />
        <span>松果喇叭自动播报团子温暖回应</span>
      </label>
    </div>
    <div class="btn-row">
      <button class="primary" onclick="saveVoiceEmotionSettings()">保存声音情绪配置</button>
      <button onclick="testVoiceEmotionDemo('angry_stress')">🎙 快速实测：烦躁路怒 → 木鱼安抚</button>
    </div>
  </div>

  <div class="card">
    <h2>5. 车主账号与优先大模型（默认松果内置 MiniCPM 优先，热切换不重启）</h2>
    <div class="grid">
      <div><label>车主账号</label><input id="username" /></div>
      <div><label>绑定车型</label><input id="carModel" /></div>
      <div><label>当前优先引擎</label><select id="activeProvider"></select></div>
    </div>
    <div class="btn-row"><button class="primary" onclick="saveAccount()">保存账号与优先模型</button></div>
  </div>

  <div class="card">
    <h2>6. 可选模型商 API 接入（松果内置 / 华硕 GX10 私有大脑 / 通义 / DeepSeek / 豆包 / 智谱）</h2>
    <div id="providersList">加载中...</div>
  </div>

  <div class="card" style="border-color:rgba(230,74,78,0.4);">
    <h2 style="color:#FF9494;">7. 退出星果副驾 · 返回松果 CAM 默认开机桌面</h2>
    <p style="font-size:13px;color:#9BB3CE;margin:0 0 12px 0;">
      点击下方按钮将安全关闭星果副驾全部后台服务并释放屏幕、摄像头与麦克风，约 2 秒后回到松果原厂开机桌面（之后点桌面「星果副驾」或「O5 Harness」即可再次进入）。
    </p>
    <div class="btn-row">
      <button style="background:#8F1D24;color:#FFF;border:1px solid #E64A4E;" onclick="exitToLauncher()">退出星果副驾，返回原厂开机桌面</button>
    </div>
  </div>

<script>
let settingsData = null;

function showToast(msg, isErr=false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.background = isErr ? "#48191D" : "#133A2E";
  el.style.color = isErr ? "#FF9494" : "#7CFFBF";
  el.style.display = "block";
  setTimeout(() => { el.style.display = "none"; }, 3200);
}

async function exitToLauncher() {
  if (!confirm("确认退出星果副驾并返回松果默认开机桌面？")) return;
  try {
    const r = await (await fetch("/api/v1/system/exit_to_launcher", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    })).json();
    showToast(r.message || "正在返回松果原厂开机桌面...");
  } catch (e) {
    showToast("已发送退出指令，松果正在返回原厂桌面");
  }
}

function renderReminders(r) {
  document.getElementById("remindStyle").value = r.remind_style || "warm";
  document.getElementById("permList").innerHTML = (r.permanent_items || []).map((it, idx) => `
    <span class="chip">
      <input type="checkbox" style="width:auto;" ${it.enabled ? "checked" : ""} onchange="togglePerm(${idx}, this.checked)" />
      <span>${it.name}</span>
      <a href="javascript:void(0)" style="color:#FF8C8C;text-decoration:none;" onclick="delRem('${it.id}')">×</a>
    </span>
  `).join("");
  document.getElementById("tempList").innerHTML = (r.temp_items || []).length
    ? r.temp_items.map(it => `<span class="chip temp">📦 ${it.name} <a href="javascript:void(0)" style="color:#FF9E9E;text-decoration:none;" onclick="delRem('${it.id}')">×</a></span>`).join("")
    : `<span style="font-size:12px;color:#7C97B5;">暂无临时物品（试着说“我把伴手礼放后备箱了”）</span>`;
  document.getElementById("todoList").innerHTML = (r.todos || []).length
    ? r.todos.map(td => `<span class="chip"><input type="checkbox" style="width:auto;" ${td.done?"checked":""} onchange="toggleTodo('${td.id}')" /> <span style="${td.done?'text-decoration:line-through;opacity:0.5;':''}">${td.text}</span> <a href="javascript:void(0)" style="color:#FF8C8C;text-decoration:none;" onclick="delRem('${td.id}')">×</a></span>`).join("")
    : `<span style="font-size:12px;color:#7C97B5;">暂无待办事项</span>`;
}

async function loadAll() {
  settingsData = await (await fetch("/api/v1/settings")).json();
  document.getElementById("username").value = settingsData.account.username || "";
  document.getElementById("carModel").value = settingsData.account.car_model || "";
  document.getElementById("webhookUrl").value = settingsData.muse_agent?.webhook_url || "";
  document.getElementById("originCity").value = settingsData.navigation?.origin_city || "杭州";
  if (settingsData.reminders) renderReminders(settingsData.reminders);
  if (settingsData.wake_words) renderWakeWords(settingsData.wake_words);
  if (settingsData.hazard_vision) {
    const hv = settingsData.hazard_vision;
    const selHz = document.getElementById("hazardEngineMode");
    if (selHz && hv.engine_mode) selHz.value = hv.engine_mode;
    const badge = document.getElementById("hazardLocalBadge");
    const lm = hv.local_model || {};
    if (badge) {
      if (lm.installed) {
        const acc = lm.accuracy_7class ? ` · 7类精度 ${(lm.accuracy_7class*100).toFixed(1)}%` : "";
        const rec = lm.danger_recall ? ` · 危险召回 ${(lm.danger_recall*100).toFixed(1)}%` : "";
        badge.style.color = "#7CFFBF";
        badge.textContent = `✅ 已内嵌松果本机离线模型：${lm.arch || "ONNX"} (${lm.size_mb || 0} MB · ${lm.img_size || 288}px${acc}${rec})`;
      } else {
        badge.style.color = "#FFD166";
        badge.textContent = "⚠️ 尚未检测到松果本机内嵌路障模型（assets/edge_models/hazard_edge_v1.onnx），当前将尝试联网 VLM";
      }
    }
  }
  if (settingsData.voice_emotion) {
    renderVoiceEmotionSettings(settingsData.voice_emotion);
  }

  const sel = document.getElementById("activeProvider");
  sel.innerHTML = "";
  for (const p of settingsData.providers) {
    const o = document.createElement("option");
    o.value = p.id; o.textContent = p.label;
    if (p.id === settingsData.active_provider) o.selected = true;
    sel.appendChild(o);
  }
  const off = document.createElement("option");
  off.value = "offline"; off.textContent = "纯离线车载兜底模式（隧道/断网测试）";
  if (settingsData.active_provider === "offline") off.selected = true;
  sel.appendChild(off);

  const list = document.getElementById("providersList");
  list.innerHTML = "";
  for (const p of settingsData.providers) {
    const div = document.createElement("div");
    div.className = "provider-item" + (p.active ? " active" : "");
    div.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
        <strong>${p.label}</strong>
        <div style="display:flex;gap:6px;">
          ${p.active ? '<span class="tag ok">使用中</span>' : ''}
          ${p.supports_vision ? '<span class="tag">支持 VLM 路障/前视</span>' : '<span class="tag">纯文本</span>'}
          <span class="tag ${p.configured ? 'ok' : ''}">${p.configured ? '已就绪' : '待填 Key'}</span>
        </div>
      </div>
      <div class="grid" style="margin-top:6px;">
        <div><label>Base URL</label><input id="url_${p.id}" value="${p.base_url || ''}" /></div>
        <div><label>对话模型</label><input id="model_${p.id}" value="${p.model || ''}" /></div>
        <div><label>视觉模型 (VLM)</label><input id="vmodel_${p.id}" value="${p.vision_model || ''}" /></div>
        <div><label>API Key (${p.api_key_masked || '未设置'})</label><input type="password" id="key_${p.id}" placeholder="留空不修改" /></div>
      </div>
      <div class="btn-row">
        <button class="primary" onclick="saveProvider('${p.id}', true)">保存并设为优先</button>
        <button onclick="saveProvider('${p.id}', false)">仅保存</button>
        <button onclick="testProvider('${p.id}')">测试连通性</button>
      </div>`;
    list.appendChild(div);
  }
}

async function saveReminders() {
  const res = await fetch("/api/v1/reminders", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      action: "update_permanent",
      permanent_items: settingsData.reminders.permanent_items,
      remind_style: document.getElementById("remindStyle").value
    })
  });
  settingsData.reminders = await res.json();
  renderReminders(settingsData.reminders);
  showToast("下车防遗忘清单已更新！");
}
function togglePerm(idx, checked) { settingsData.reminders.permanent_items[idx].enabled = checked; saveReminders(); }
function addPerm() {
  const inp = document.getElementById("newPermInput");
  if (!inp.value.trim()) return;
  settingsData.reminders.permanent_items.push({name: inp.value.trim(), enabled: true});
  inp.value = ""; saveReminders();
}
async function addTodo() {
  const inp = document.getElementById("newTodoInput");
  if (!inp.value.trim()) return;
  const res = await fetch("/api/v1/reminders", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "add_todo", text: inp.value.trim()})
  });
  inp.value = ""; settingsData.reminders = await res.json(); renderReminders(settingsData.reminders);
  showToast("已添加待办！");
}
async function toggleTodo(id) {
  settingsData.reminders = await (await fetch("/api/v1/reminders", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({action: "toggle_todo", id})
  })).json();
  renderReminders(settingsData.reminders);
}
async function delRem(id) {
  settingsData.reminders = await (await fetch("/api/v1/reminders", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({action: "delete", id})
  })).json();
  renderReminders(settingsData.reminders);
}
async function saveIntegrations() {
  await fetch("/api/v1/settings", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      muse_agent: {webhook_url: document.getElementById("webhookUrl").value.trim()},
      navigation: {amap_key: document.getElementById("amapKey").value.trim(), origin_city: document.getElementById("originCity").value.trim()}
    })
  });
  showToast("导航与 Muse 真发消息通道已保存！");
}
async function saveHazardVision() {
  const mode = document.getElementById("hazardEngineMode").value;
  await fetch("/api/v1/settings", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({hazard_vision: {engine_mode: mode}})
  });
  showToast(`已切换路障视觉引擎模式为 [${mode}]！`);
  loadAll();
}
async function testHazardScanNow() {
  showToast("正在通过松果后置镜头实测扫描...");
  try {
    const res = await (await fetch("/api/v1/hazard/scan", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"
    })).json();
    const hr = res.hazard_result || {};
    showToast(`实测完成：${hr.label_zh || hr.hazard} (${hr.latency_ms || 0}ms · ${hr.engine || "unknown"})`);
  } catch (e) {
    showToast("扫描失败：" + e, true);
  }
}
function renderVoiceEmotionSettings(ve) {
  if (!ve) return;
  const eng = document.getElementById("veEngine");
  if (eng && ve.engine) eng.value = ve.engine;
  const gx = document.getElementById("veGx10Url");
  if (gx && ve.gx10_url !== undefined) gx.value = ve.gx10_url || "";
  const en = document.getElementById("veEnabled");
  if (en && ve.enabled !== undefined) en.checked = Boolean(ve.enabled);
  const ar = document.getElementById("veAutoReact");
  if (ar && ve.auto_react !== undefined) ar.checked = Boolean(ve.auto_react);
  const sp = document.getElementById("veSpeakReply");
  if (sp && ve.speak_reply !== undefined) sp.checked = Boolean(ve.speak_reply);
  const badge = document.getElementById("veLocalBadge");
  if (badge) {
    const mm = ve.model_meta || {};
    if (ve.edge_ready) {
      const sz = mm.size_mb ? `${Number(mm.size_mb).toFixed(2)} MB` : "8.49 MB";
      const acc = mm.accuracy ? ` · ${(Number(mm.accuracy) * 100).toFixed(1)}% acc` : " · 76.3% acc";
      const ms = mm.avg_ms ? ` · ~${Math.round(Number(mm.avg_ms))}ms offline` : " · ~313ms offline";
      badge.style.color = "#7CFFBF";
      badge.textContent = `✅ 端侧离线 ONNX 就绪：${mm.model_file || "voice_emotion_edge_v1.onnx"} (${sz}${acc}${ms})`;
    } else {
      badge.style.color = "#FFD166";
      badge.textContent = "⚠️ 尚未检测到端侧语音情绪 ONNX 模型（voice_emotion_edge_v1.onnx），可切换 GX10 或检查模型路径";
    }
  }
}
async function saveVoiceEmotionSettings() {
  try {
    const payload = {
      enabled: document.getElementById("veEnabled").checked,
      engine: document.getElementById("veEngine").value,
      gx10_url: document.getElementById("veGx10Url").value.trim(),
      auto_react: document.getElementById("veAutoReact").checked,
      speak_reply: document.getElementById("veSpeakReply").checked,
    };
    const res = await (await fetch("/api/v1/voice_emotion/config", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload)
    })).json();
    if (res && res.ok === false) {
      showToast("保存失败：" + (res.error || "未知错误"), true);
      return;
    }
    if (res && (res.voice_emotion || res.engine)) {
      renderVoiceEmotionSettings(res.voice_emotion || res);
    }
    showToast(`声音情绪配置已保存（引擎: ${payload.engine}）！`);
    loadAll();
  } catch (e) {
    showToast("保存声音情绪配置失败：" + e, true);
  }
}
async function testVoiceEmotionDemo(sample) {
  showToast(`正在使用真声样本 [${sample}] 测试声音情绪感知...`);
  try {
    const speak = document.getElementById("veSpeakReply") ? document.getElementById("veSpeakReply").checked : true;
    const res = await (await fetch("/api/v1/voice_emotion/demo", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({sample: sample || "angry_stress", speak})
    })).json();
    const r = (res && (res.result || res.last_result)) || res || {};
    if (res && res.ok === false) {
      showToast("测试失败：" + (res.error || "未知错误"), true);
      return;
    }
    const pct = r.confidence !== undefined ? `${(Number(r.confidence) * 100).toFixed(0)}%` : "";
    const ms = r.latency_ms !== undefined ? ` · ${Math.round(Number(r.latency_ms))}ms` : "";
    const rep = r.reply_text ? ` — 「${r.reply_text}」` : "";
    showToast(`识别完成：${r.zh_label || r.emotion || sample} ${pct}${ms}${rep}`);
  } catch (e) {
    showToast("声音情绪测试失败：" + e, true);
  }
}
async function saveAccount() {
  await fetch("/api/v1/settings", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      account: {logged_in: true, username: document.getElementById("username").value.trim(), car_model: document.getElementById("carModel").value.trim()},
      active_provider: document.getElementById("activeProvider").value
    })
  });
  showToast("账号与优先大脑已切换！"); loadAll();
}
async function saveProvider(pid, setActive) {
  const payload = {
    providers: {[pid]: {
      base_url: document.getElementById(`url_${pid}`).value.trim(),
      model: document.getElementById(`model_${pid}`).value.trim(),
      vision_model: document.getElementById(`vmodel_${pid}`).value.trim(),
      api_key: document.getElementById(`key_${pid}`).value.trim()
    }}
  };
  if (setActive) payload.active_provider = pid;
  await fetch("/api/v1/settings", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
  showToast(setActive ? `已切换至 [${pid}]！` : `已保存 [${pid}]！`); loadAll();
}
async function testProvider(pid) {
  showToast(`正在测试 [${pid}]...`);
  const data = await (await fetch("/api/v1/settings/test", {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({provider_id: pid})
  })).json();
  showToast(data.ok ? `连通成功 (${data.model})：${data.sample}` : `失败：${data.error}`, !data.ok);
}

function renderWakeWords(w) {
  if (!w) return;
  document.getElementById("wakeMode").value = w.mode || "wake_word";
  const thr = Number(w.threshold || 0.30);
  const thrSel = document.getElementById("wakeThreshold");
  let bestOpt = "0.30", bestDiff = 99;
  for (const o of thrSel.options) {
    const d = Math.abs(Number(o.value) - thr);
    if (d < bestDiff) { bestDiff = d; bestOpt = o.value; }
  }
  thrSel.value = bestOpt;
  document.getElementById("wakeTimeout").value = String(w.session_timeout_sec || 24);

  const rt = w.runtime || {};
  const stMap = {
    standby: rt.kws_ready ? "🟢 NPU 离线唤醒词监听中（旁人闲聊 0 误触）" : "🟡 NPU 唤醒引擎启动中...",
    connecting: "🟠 唤醒词已命中！正在连接 MiniCPM-o 5 实时语音...",
    listening: `🟢 正在实时聆听对话中（剩余 ${rt.remaining_sec || 0} 秒，说话自动续期）`,
    tap_standby: "🔇 点按对讲静音待机中（点松果屏幕左上角说话）",
    always_on: "🎙 常开对话模式在线中",
  };
  const lastTxt = rt.last_triggered_word ? ` | 上次触发：「${rt.last_triggered_word}」` : "";
  document.getElementById("wakeRuntimeBar").textContent = (stMap[rt.wake_status] || "待机中") + lastTxt;

  const compiled = w.compiled || [];
  document.getElementById("wakeWordsList").innerHTML = compiled.map(it => `
    <span class="chip" style="border-color:${it.valid ? '#00D8C8' : '#FF5A5A'};">
      <strong>${it.word}</strong>
      <span style="font-size:11px;color:#7EDBFF;">(${it.pinyin || '无法编译'})</span>
      <a href="javascript:void(0)" style="color:#FF8C8C;text-decoration:none;margin-left:2px;" onclick="removeWakeWord('${it.word}')">×</a>
    </span>
  `).join("");

  const activeSet = new Set(w.words || []);
  document.getElementById("wakePresetRow").innerHTML = (w.presets || []).map(p => `
    <button style="padding:4px 10px;font-size:12px;${activeSet.has(p) ? 'background:#11463A;border-color:#2BE595;' : ''}" onclick="togglePresetWake('${p}')">${activeSet.has(p) ? '✓ ' : '+ '}${p}</button>
  `).join("");
}

async function saveWakeConfig() {
  const res = await fetch("/api/v1/wake_words", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      mode: document.getElementById("wakeMode").value,
      threshold: Number(document.getElementById("wakeThreshold").value),
      session_timeout_sec: Number(document.getElementById("wakeTimeout").value)
    })
  });
  const data = await res.json();
  renderWakeWords(data);
  showToast("语音唤醒配置已热更新，松果板端 0.5 秒内自动生效！");
}

async function addWakeWord() {
  const inp = document.getElementById("newWakeWordInput");
  const word = inp.value.trim();
  if (!word) return;
  const res = await fetch("/api/v1/wake_words", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "add", word})
  });
  const data = await res.json();
  if (!data.ok && data.error) { showToast(data.error, true); return; }
  inp.value = "";
  renderWakeWords(data);
  showToast(`已添加自定义触发词「${word}」，NPU 正在热重载！`);
}

async function removeWakeWord(word) {
  const data = await (await fetch("/api/v1/wake_words", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "remove", word})
  })).json();
  renderWakeWords(data);
  showToast(`已移除触发词「${word}」`);
}

async function togglePresetWake(word) {
  const data = await (await fetch("/api/v1/wake_words", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "toggle", word})
  })).json();
  renderWakeWords(data);
  showToast(`已更新唤醒词「${word}」`);
}

async function resetWakeWords() {
  const data = await (await fetch("/api/v1/wake_words", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "reset_default"})
  })).json();
  renderWakeWords(data);
  showToast("已恢复默认唤醒词「团子」！", false);
}

async function wakeManualAction(action) {
  const data = await (await fetch("/api/v1/wake_words/action", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action})
  })).json();
  renderWakeWords(data);
  showToast(action === "wake" ? "已发送立即唤醒指令，请听松果提示音！" : "已结束对话，回到唤醒词待机");
}

setInterval(async () => {
  try {
    const w = await (await fetch("/api/v1/wake_words")).json();
    if (w && w.ok) renderWakeWords(w);
  } catch (e) {}
}, 2500);

loadAll();
</script>
</body>
</html>
"""

# ===== 页面 3：/director 成员5 台下手机无线导演遥控台 =====
DIRECTOR_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>导演遥控台 · 远距路障 / Muse 门控 / 熄火防遗忘</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #0B1220; color: #EAF4FF; font-family: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif; padding: 15px; max-width: 880px; margin: 0 auto; }
  .nav { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; flex-wrap: wrap; gap: 8px; }
  .nav a { color: #7CC7FF; text-decoration: none; padding: 6px 12px; background: #14223A; border-radius: 10px; font-size: 13px; }
  .card { background: #121D33; border: 1px solid rgba(255,255,255,0.1); border-radius: 15px; padding: 13px; margin-bottom: 11px; }
  h2 { font-size: 14px; color: #8DD2FF; margin-bottom: 9px; }
  .row { display: flex; gap: 8px; margin-bottom: 9px; }
  input[type="text"] { flex: 1; padding: 9px 12px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.18); background: #080E1A; color: #fff; font-size: 14px; }
  .btns { display: flex; flex-wrap: wrap; gap: 7px; }
  button { padding: 8px 12px; border-radius: 9px; border: 1px solid rgba(255,255,255,0.16); background: #1B2E4E; color: #EAF4FF; cursor: pointer; font-size: 13px; }
  button.primary { background: #007FD8; border-color: #3BB3FF; font-weight: 600; }
  button.danger { background: #7D1B1B; border-color: #FF4D38; font-weight: 600; }
  button.ok { background: #135A3B; border-color: #2BE595; font-weight: 600; }
  .log { font-family: ui-monospace, monospace; font-size: 12px; background: #070C16; padding: 10px; border-radius: 10px; color: #9ED6FF; white-space: pre-wrap; max-height: 220px; overflow-y: auto; }
  .slider-row { display: flex; align-items: center; gap: 10px; font-size: 13px; margin-top: 8px; }
</style>
</head>
<body>
  <div class="nav">
    <h1 style="font-size:18px;">星果 · 路演导演遥控与全能力演示台</h1>
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      <a href="/app" style="background:#143628;color:#9effd4;font-weight:600;">车主手机页</a>
      <a href="/debug" style="background:#0e4a4e;color:#9efffa;font-weight:600;">集成调试台</a>
      <a href="/tuanzi">四皮肤动态屏</a>
      <a href="/face">纯享副驾屏</a>
      <a href="/settings">设置/清单</a>
      <a href="/journal">出行手账</a>
    </div>
  </div>

  <div class="card">
    <h2>1. 自由语音指令输入 & 联网导航协作</h2>
    <div class="row">
      <input type="text" id="cmdInput" placeholder="输入任意指令，如：导航去杭州 / 我把给客户的合同放后备箱了 / 帮我给老婆发消息说堵车晚到" onkeydown="if(event.key==='Enter')sendText()" />
      <button class="primary" onclick="sendText()">发送</button>
    </div>
    <div class="btns">
      <button onclick="quick('导航去杭州')">导航去杭州 (ETA)</button>
      <button onclick="quick('查一下前面最近的加油站服务区')">长途查服务区/加油</button>
      <button onclick="quick('我把给客户的样品放后备箱了')">隐式记下车物品</button>
      <button onclick="quick('帮我记个待办：到公司先给客户回电话')">语音记待办</button>
      <button class="ok" onclick="post('/api/v1/parking/engine_off', {trigger:'director', synthesize_audio:true})">🚗 模拟燃油车熄火下车提醒</button>
    </div>
  </div>

  <div class="card">
    <h2>2. 远距离非标突发路障低延迟预警（未录入导航的野外/山区长尾风险）</h2>
    <div class="btns">
      <button class="primary" onclick="post('/api/v1/hazard/scan', {synthesize_audio:true})">📷 后置镜头实时扫描远处路障 (VLM)</button>
      <button class="ok" onclick="post('/api/v1/hazard/patrol', {enabled:true, interval_sec:2})">🔁 开启高频自动巡检 (每 2s)</button>
      <button onclick="post('/api/v1/hazard/patrol', {enabled:true, interval_sec:1})">⚡ 极速巡检 (每 1s)</button>
      <button onclick="post('/api/v1/hazard/patrol', {enabled:false})">⏹ 关闭自动巡检</button>
      <button class="danger" onclick="post('/api/v1/hazard/scan', {simulated_hazard:'landslide', synthesize_audio:true})">⚠️ 模拟预警：前方山体滑坡</button>
      <button class="danger" onclick="post('/api/v1/hazard/scan', {simulated_hazard:'fallen_tree', synthesize_audio:true})">🌳 模拟预警：横倒路面树木</button>
      <button class="danger" onclick="post('/api/v1/hazard/scan', {simulated_hazard:'rockfall', synthesize_audio:true})">🪨 模拟预警：塌方落石</button>
      <button onclick="post('/api/v1/hazard/scan', {simulated_hazard:'flooded_road', synthesize_audio:true})">🌊 模拟预警：深积水断路</button>
    </div>
  </div>

  <div class="card">
    <h2>3. 类 Muse 安全门控 × 云端无线 MCP & 多平台机器人账号（专利 1：高负荷挂起 -> 挥手授权真执行）</h2>
    <div class="btns">
      <button class="primary" onclick="quick('帮我给老婆发个消息说前方堵车晚到20分钟')">💬 报平安发消息 (群机器人/微信)</button>
      <button class="primary" onclick="quick('帮我写个待办：明天上午9点给客户发项目报价')">📝 写云端日程/待办 (MCP)</button>
      <button class="primary" onclick="quick('快到家了帮我提前打开家里客厅空调')">🏠 车家互联开空调 (HA/MCP)</button>
      <button class="primary" onclick="quick('帮我在目的地附近订个湘菜馆两人位')">🍽️ 联动ETA订餐厅</button>
      <button class="primary" onclick="quick('帮我顺路自提点一杯冰美式')">☕ 顺路咖啡自提</button>
      <button class="ok" onclick="sensor('wave', {distance_mm:95})">✋ 模拟挥手盲操确认 (VL53L0X)</button>
      <button onclick="post('/api/v1/muse/cancel', {synthesize_audio:true})">✖ 取消待办事务</button>
    </div>
  </div>

  <div class="card">
    <h2>4. ESP32-S3 驾驶动态传感器 & 重力大眼睛 / 负荷门控联调</h2>
    <div class="btns">
      <button onclick="sensor('proximity', {distance_mm:260})">上车迎宾 (VL53L0X)</button>
      <button onclick="sensor('touch', {pressed:true})">摸头解压 / 轻拍授权 (Touch)</button>
      <button class="danger" onclick="sensor('hard_brake', {accel_x:-0.88, roll:2})">急刹车警示 (MPU6050)</button>
      <button onclick="sensor('rough_bump', {roll:40, shake:true})">减速带颠簸</button>
      <button onclick="demo('intro')">剧本: 评委开场</button>
      <button onclick="demo('comfort')">剧本: 堵车落日橙安慰</button>
    </div>
    <div class="btns" style="margin-top:8px;">
      <button onclick="post('/api/v1/skin', {skin:'tuanzi', synthesize_audio:true})">⚪ 皮肤: 团子原版</button>
      <button onclick="post('/api/v1/skin', {skin:'thanos', synthesize_audio:true})">🟣 皮肤: 紫金灭霸</button>
      <button onclick="post('/api/v1/skin', {skin:'naiwa', synthesize_audio:true})">🟡 皮肤: 抽象奶蛙</button>
      <button onclick="post('/api/v1/skin', {skin:'taffy', synthesize_audio:true})">🩷 皮肤: 永雏塔菲</button>
      <button class="ok" onclick="post('/api/v1/moku', {synthesize_audio:true})">🪵 敲木鱼 (功德+1)</button>
      <button class="danger" onclick="post('/api/v1/drowsy', {synthesize_audio:true})">⚡ 长途防困 (醒醒!)</button>
    </div>
    <div class="slider-row">
      <span>过弯倾角模拟 (≥16° 进入高负荷门控): <strong id="rollVal">0°</strong></span>
      <input type="range" min="-35" max="35" value="0" style="flex:1;" oninput="sendRoll(this.value)" />
      <button onclick="sendRoll(0)">恢复平稳 (0°)</button>
    </div>
  </div>

  <div class="card">
    <h2>5. 最新网关回执与 ESP32 V2 控制帧</h2>
    <div class="log" id="logBox">就绪...</div>
  </div>

<script>
async function post(path, payload) {
  const data = await (await fetch(path, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
  })).json();
  document.getElementById("logBox").textContent = JSON.stringify({
    state: data.ui_state?.state,
    driving_load: data.ui_state?.driving_load,
    engine: data.ui_state?.source_engine,
    reply: data.ui_state?.subtitle_ai,
    muse_task: data.muse_task,
    hazard: data.hazard_result,
    esp32_json_line: data.esp32_json_line
  }, null, 2);
}
function sendText() {
  const el = document.getElementById("cmdInput");
  if (!el.value.trim()) return;
  post("/api/v1/interact/text", {text: el.value.trim(), synthesize_audio: true});
  el.value = "";
}
function quick(t) { post("/api/v1/interact/text", {text: t, synthesize_audio: true}); }
function demo(scene) { post("/api/v1/demo/trigger", {scene, synthesize_audio: true}); }
function sensor(event, data) { post("/api/v1/sensor/event", {type: "event", event, data, synthesize_audio: true}); }
function sendRoll(roll) {
  document.getElementById("rollVal").textContent = roll + "°";
  fetch("/api/v1/sensor/event", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({type: "telemetry", data: {roll: Number(roll), accel_x: 0, accel_y: Number(roll)/42.0, accel_z: 1.0, distance_mm: 700, vbat: 5.0}, synthesize_audio: true})
  });
}
</script>
</body>
</html>
"""

# ===== 页面 4：/journal 行车手账 =====
JOURNAL_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>今日出行情绪与旅拍手账 · 星果 × 华硕 GX10</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #0B1220; color: #EAF4FF; font-family: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif; padding: 18px; max-width: 860px; margin: 0 auto; line-height: 1.55; }
  .nav { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; flex-wrap: wrap; gap: 8px; }
  .nav a { color: #7CC7FF; text-decoration: none; padding: 6px 12px; background: #14223A; border-radius: 10px; font-size: 13px; }
  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; margin-bottom: 14px; }
  .stat { background: #121D33; border: 1px solid rgba(255,255,255,0.1); border-radius: 14px; padding: 12px; text-align: center; }
  .stat .num { font-size: 26px; font-weight: 700; color: #4BE3FF; }
  .stat .lbl { font-size: 12px; color: #90ABC9; }
  .card { background: #121D33; border: 1px solid rgba(255,255,255,0.1); border-radius: 16px; padding: 15px; margin-bottom: 14px; }
  button, .btn-a { padding: 8px 14px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.18); background: #1B2E4E; color: #EAF4FF; font-weight: 500; cursor: pointer; font-size: 13px; text-decoration: none; display: inline-flex; align-items: center; gap: 6px; }
  button.primary, .btn-a.primary { border-color: #35B2FF; background: #007FD8; color: #fff; font-weight: 600; }
  button.ok, .btn-a.ok { border-color: #2BE595; background: #114A34; color: #A6FFD9; font-weight: 600; }
  .path-box { font-family: ui-monospace, monospace; font-size: 11.5px; color: #9BB4D0; background: #09101E; border: 1px solid rgba(255,255,255,0.08); border-radius: 9px; padding: 7px 10px; margin: 8px 0 10px; word-break: break-all; }
  .media-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(168px, 1fr)); gap: 10px; margin-top: 10px; }
  .photo-card { background: #0A1120; border: 1px solid rgba(255,255,255,0.12); border-radius: 11px; overflow: hidden; display: flex; flex-direction: column; }
  .photo-card a.p-img { display: block; aspect-ratio: 4 / 3; background: #000; overflow: hidden; }
  .photo-card img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .photo-card .p-info { padding: 7px 9px; display: flex; flex-direction: column; gap: 5px; }
  .dash-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; background: #0A1120; border: 1px solid rgba(255,255,255,0.1); border-radius: 10px; padding: 8px 11px; margin-top: 8px; }
  .event-item { border-bottom: 1px solid rgba(255,255,255,0.08); padding: 10px 0; display: flex; gap: 12px; align-items: flex-start; }
  .event-item:last-child { border-bottom: none; }
  .thumb { width: 96px; height: 72px; object-fit: cover; border-radius: 10px; border: 1px solid rgba(255,255,255,0.2); }
</style>
</head>
<body>
  <div class="nav">
    <h1 style="font-size:20px;">今日出行情绪、路障记录与旅拍手账</h1>
    <div style="display:flex;gap:8px;">
      <a href="/debug" style="background:#0e4a4e;color:#9efffa;font-weight:600;">集成调试台</a>
      <a href="/face">纯享副驾屏</a>
      <a href="/settings">设置/清单</a>
      <a href="/director">遥控台</a>
    </div>
  </div>
  <div class="stats" id="statsGrid"></div>

  <div class="card" style="border-color:rgba(43,229,149,0.32);">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
      <strong style="color:#8DD2FF;">旅拍相册 &amp; 行车录像一键导出</strong>
      <span id="journalMediaCount" style="font-size:12px;color:#8BFFDC;font-family:ui-monospace,monospace;">0 张照片 · 0 段录像</span>
    </div>
    <div class="path-box" id="journalStoragePath">
      照片存储路径：/root/starcone/cache/snapshots/ &nbsp;|&nbsp; 行车录像路径：/root/starcone/cache/dashcam/
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      <button class="primary" id="journalSnapBtn" onclick="takeJournalPhoto()">立刻拍一张旅拍</button>
      <button onclick="loadJournalMedia(true)">刷新相册</button>
      <a class="btn-a ok" href="/api/v1/media/export_zip" download="starcone_media_export.zip">一键打包导出全部 (ZIP)</a>
    </div>
    <div id="journalMediaMsg" style="font-size:12px;color:#7CFFBF;margin-top:6px;display:none;"></div>
    <div class="media-grid" id="journalPhotoGrid">
      <div style="color:#7E9AB8;font-size:13px;grid-column:1/-1;">正在加载旅拍相册...</div>
    </div>
    <div id="journalDashList" style="margin-top:10px;"></div>
  </div>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px;">
      <strong style="color:#8DD2FF;">华硕 GX10 私有大脑 · 行程复盘摘要</strong>
      <button class="primary" onclick="genSummary()">一键生成今日手账总结</button>
    </div>
    <div id="summaryBox" style="color:#E8F4FF;font-size:15px;">点击上方按钮，由华硕 GX10 私有超算或当前选定模型汇总今日驾驶平稳度、路障留影、Muse 代办与沿途旅拍。</div>
    <div id="summaryEngine" style="font-size:12px;color:#7EA0C4;margin-top:6px;"></div>
  </div>
  <div class="card">
    <strong style="color:#8DD2FF;display:block;margin-bottom:8px;">行车事件与后置镜头抓拍流水</strong>
    <div id="eventsList">暂无记录</div>
  </div>
<script>
function render(j) {
  document.getElementById("statsGrid").innerHTML = `
    <div class="stat"><div class="num">${j.smoothness_score}</div><div class="lbl">驾驶平稳度评分</div></div>
    <div class="stat"><div class="num">${j.stats.snapshots}</div><div class="lbl">后置前视抓拍</div></div>
    <div class="stat"><div class="num">${j.stats.interactions}</div><div class="lbl">AI 互动次数</div></div>
    <div class="stat"><div class="num">${j.stats.hard_brakes}</div><div class="lbl">高危预警/急刹</div></div>
    <div class="stat"><div class="num">${j.stats.touches}</div><div class="lbl">摸头解压</div></div>
  `;
  if (j.last_summary) {
    document.getElementById("summaryBox").textContent = j.last_summary.summary;
    document.getElementById("summaryEngine").textContent = `复盘引擎: ${j.last_summary.engine}`;
  }
  const el = document.getElementById("eventsList");
  el.innerHTML = (j.events && j.events.length)
    ? j.events.map(ev => `<div class="event-item">${ev.snapshot_url ? `<img class="thumb" src="${ev.snapshot_url}" />` : ''}<div style="flex:1;"><div style="font-size:13px;color:#7CC7FF;">[${ev.time_str}] ${ev.title} (${ev.emotion})</div><div style="font-size:14px;margin-top:3px;">${ev.detail}</div></div></div>`).join("")
    : "<div style='color:#7E9AB8;font-size:13px;'>暂无记录</div>";
}
async function loadJournal() { render(await (await fetch("/api/v1/journal")).json()); }
async function genSummary() {
  document.getElementById("summaryBox").textContent = "正在复盘...";
  const data = await (await fetch("/api/v1/journal/summarize", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"})).json();
  if (data.journal) render(data.journal);
}
function escJHtml(s) {
  return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function showJournalMsg(txt) {
  const el = document.getElementById("journalMediaMsg");
  if (!el) return;
  el.textContent = txt;
  el.style.display = "block";
  clearTimeout(window._jmt);
  window._jmt = setTimeout(() => { el.style.display = "none"; }, 3000);
}
async function takeJournalPhoto() {
  const btn = document.getElementById("journalSnapBtn");
  if (btn) { btn.disabled = true; btn.textContent = "正在抓拍旅拍..."; }
  try {
    const res = await (await fetch("/api/v1/journal/photo", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({note: "出行手账旅拍"})
    })).json();
    if (res && res.ok && res.photo) {
      showJournalMsg(`已拍摄旅拍：${res.photo.filename} (${res.photo.size_kb || 0}KB)`);
      await loadJournalMedia(false);
      await loadJournal();
    } else {
      showJournalMsg((res && res.error) || "拍照失败，请检查松果镜头");
    }
  } catch (e) {
    showJournalMsg("拍照请求失败");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "立刻拍一张旅拍"; }
  }
}
async function loadJournalMedia(showNotice) {
  try {
    const data = await (await fetch("/api/v1/media/photos")).json();
    if (!data || !data.ok) return;
    const photos = data.photos || [];
    const clips = data.dashcam_clips || [];
    const dirs = data.storage_dirs || {};
    const pDir = dirs.photos || "/root/starcone/cache/snapshots";
    const dDir = dirs.dashcam || "/root/starcone/cache/dashcam";

    const cntEl = document.getElementById("journalMediaCount");
    if (cntEl) cntEl.textContent = `${photos.length} 张照片 · ${clips.length} 段录像`;
    const spEl = document.getElementById("journalStoragePath");
    if (spEl) spEl.textContent = `照片存储路径：${pDir}/  |  行车录像路径：${dDir}/`;

    const grid = document.getElementById("journalPhotoGrid");
    if (grid) {
      grid.innerHTML = photos.length ? photos.map(p => {
        const kb = p.size_kb !== undefined ? p.size_kb : Math.round((p.bytes || 0) / 1024);
        const cap = p.category || p.filename || "旅拍";
        const dl = p.download_url || (`/api/v1/media/download/photo/${encodeURIComponent(p.filename || "")}`);
        return `
          <div class="photo-card">
            <a class="p-img" href="${escJHtml(p.url)}" target="_blank" title="点击查看大图">
              <img src="${escJHtml(p.url)}" loading="lazy" alt="${escJHtml(cap)}" />
            </a>
            <div class="p-info">
              <div style="font-size:12px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escJHtml(cap)}</div>
              <div style="font-size:11px;color:#8CA6C5;font-family:ui-monospace,monospace;">${escJHtml(p.time_str || "--:--")} · ${kb}KB</div>
              <a class="btn-a ok" style="padding:5px 9px;font-size:12px;justify-content:center;" href="${escJHtml(dl)}" download="${escJHtml(p.filename || "photo.jpg")}">下载原图</a>
            </div>
          </div>`;
      }).join("") : "<div style='color:#7E9AB8;font-size:13px;grid-column:1/-1;'>暂无旅拍照片，点击上方「立刻拍一张旅拍」即可留影。</div>";
    }

    const dcEl = document.getElementById("journalDashList");
    if (dcEl) {
      dcEl.innerHTML = clips.length ? (`<div style="font-size:12.5px;color:#8DD2FF;font-weight:600;margin-top:6px;">行车记录仪录像 (${clips.length} 段)</div>` + clips.map(c => {
        const dl = c.download_url || (`/api/v1/dashcam/download/${encodeURIComponent(c.id || "")}`);
        const play = `/api/v1/dashcam/play/${encodeURIComponent(c.id || "")}`;
        const mb = c.size_bytes ? (c.size_bytes / 1024 / 1024).toFixed(2) + "MB" : "";
        return `
          <div class="dash-row">
            <div>
              <div style="font-size:13px;font-weight:600;">${c.locked ? "🔒 " : ""}${escJHtml(c.time_str || c.id)}</div>
              <div style="font-size:11.5px;color:#8CA6C5;font-family:ui-monospace,monospace;">${c.duration_sec || 0}s ${mb ? "· " + mb : ""}</div>
            </div>
            <div style="display:flex;gap:6px;">
              <a class="btn-a" style="padding:5px 10px;font-size:12px;" href="${escJHtml(play)}" target="_blank">▶ 回放</a>
              <a class="btn-a ok" style="padding:5px 10px;font-size:12px;" href="${escJHtml(dl)}" download>⬇ 导出 MP4</a>
            </div>
          </div>`;
      }).join("")) : "";
    }
    if (showNotice) showJournalMsg(`已刷新：${photos.length} 张照片 · ${clips.length} 段录像`);
  } catch (e) {}
}
loadJournal();
loadJournalMedia(false);
setInterval(loadJournal, 2000);
</script>
</body>
</html>
"""


class PineconeUIServer:
    """松果 CAM 四页 Web UI 与同源反向代理服务."""

    def __init__(self, gx10_url: str = "http://127.0.0.1:8080", host: str = "0.0.0.0", port: int = 8090) -> None:
        self.brain_url = gx10_url.rstrip("/")
        self.host = host
        self.port = port
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        brain_url = self.brain_url
        tuanzi_bytes = _load_tuanzi_live_html()
        pages = {
            "/": FACE_HTML.encode("utf-8"),
            "/index.html": FACE_HTML.encode("utf-8"),
            "/face": FACE_HTML.encode("utf-8"),
            "/tuanzi": tuanzi_bytes if tuanzi_bytes is not None else FACE_HTML.encode("utf-8"),
            "/debug": DEBUG_HUB_HTML.encode("utf-8"),
            "/console": DEBUG_HUB_HTML.encode("utf-8"),
            "/app": MOBILE_APP_HTML.encode("utf-8"),
            "/mobile": MOBILE_APP_HTML.encode("utf-8"),
            "/settings": SETTINGS_HTML.encode("utf-8"),
            "/director": DIRECTOR_HTML.encode("utf-8"),
            "/journal": JOURNAL_HTML.encode("utf-8"),
        }

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                logger.debug("Pinecone UI HTTP: " + fmt, *args)

            def _proxy(self, method: str, target_path: str) -> None:
                body = b""
                if method == "POST":
                    length = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(length) if length > 0 else b""
                req = urllib.request.Request(
                    f"{brain_url}{target_path}",
                    data=body if method == "POST" else None,
                    headers={"Content-Type": "application/json"} if method == "POST" else {},
                    method=method,
                )
                timeout_sec = 60.0 if ("export_zip" in target_path or "/download/" in target_path) else 16.0
                try:
                    with urlopen_smart(req, timeout=timeout_sec) as r:
                        raw = r.read()
                        ctype = r.headers.get("Content-Type", "application/json; charset=utf-8")
                        self.send_response(r.status)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(raw)))
                        cd = r.headers.get("Content-Disposition")
                        if cd:
                            self.send_header("Content-Disposition", cd)
                        cc = r.headers.get("Cache-Control")
                        if cc:
                            self.send_header("Cache-Control", cc)
                        self.end_headers()
                        self.wfile.write(raw)
                except urllib.error.HTTPError as he:
                    raw = he.read()
                    self.send_response(he.code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except Exception as exc:
                    raw = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                    self.send_response(HTTPStatus.BAD_GATEWAY)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

            def _proxy_stream(self, target_path: str) -> None:
                req = urllib.request.Request(f"{brain_url}{target_path}", method="GET")
                try:
                    with urlopen_smart(req, timeout=20.0) as r:
                        self.send_response(r.status)
                        self.send_header(
                            "Content-Type",
                            r.headers.get("Content-Type", "multipart/x-mixed-replace; boundary=frame"),
                        )
                        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.end_headers()
                        while True:
                            chunk = r.read(8192)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                except Exception as exc:
                    logger.debug("UI 流代理断开: %s", exc)

            def do_GET(self) -> None:  # noqa: N802
                if self.path in pages:
                    raw = pages[self.path]
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                if self.path.startswith("/assets/skins/"):
                    rel = self.path.split("/assets/skins/", 1)[1]
                    parts = [p for p in Path(rel).parts if p not in ("..", ".")]
                    if len(parts) == 2:
                        target = _ASSETS_DIR / "skins" / parts[0] / parts[1]
                        if target.exists() and target.is_file():
                            raw = target.read_bytes()
                            self.send_response(HTTPStatus.OK)
                            self.send_header("Content-Type", "image/png")
                            self.send_header("Content-Length", str(len(raw)))
                            self.end_headers()
                            self.wfile.write(raw)
                            return
                if self.path in ("/demo-hazards", "/demo-hazards/", "/hazards"):
                    self.send_response(HTTPStatus.FOUND)
                    self.send_header("Location", "/assets/demo_hazards/play.html")
                    self.end_headers()
                    return
                if self.path.startswith("/assets/demo_hazards/"):
                    rel = self.path.split("/assets/demo_hazards/", 1)[1].split("?", 1)[0]
                    parts = [p for p in Path(rel).parts if p not in ("..", ".")]
                    if len(parts) == 1:
                        target = _ASSETS_DIR / "demo_hazards" / parts[0]
                        if target.exists() and target.is_file():
                            raw = target.read_bytes()
                            ctype = (
                                "text/html; charset=utf-8"
                                if target.suffix.lower() == ".html"
                                else ("image/png" if target.suffix.lower() == ".png" else "image/jpeg")
                            )
                            self.send_response(HTTPStatus.OK)
                            self.send_header("Content-Type", ctype)
                            self.send_header("Content-Length", str(len(raw)))
                            self.end_headers()
                            self.wfile.write(raw)
                            return
                if self.path == "/api/ui_state":
                    self._proxy("GET", "/api/v1/state")
                    return
                if self.path.startswith("/api/v1/camera/stream") or self.path.startswith("/api/v1/dashcam/play/"):
                    self._proxy_stream(self.path)
                    return
                if self.path.startswith("/api/v1/") or self.path == "/health":
                    self._proxy("GET", self.path)
                    return
                self.send_response(HTTPStatus.NOT_FOUND)
                self.end_headers()

            def do_POST(self) -> None:  # noqa: N802
                if self.path.startswith("/api/v1/") or self.path.startswith("/v1/"):
                    self._proxy("POST", self.path)
                    return
                self.send_response(HTTPStatus.NOT_FOUND)
                self.end_headers()

        return Handler

    def start_background(self) -> int:
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="PineconeUIServer", daemon=True
        )
        self._thread.start()
        logger.info("松果 CAM 四页 Web UI 已启动: http://127.0.0.1:%d", self.port)
        return self.port

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
