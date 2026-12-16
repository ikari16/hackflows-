"""松果 CAM 屏幕动态表情 UI 与比赛现场备用演示控制台服务（对接 成员5：济宁下小雨）."""

from __future__ import annotations

import json
import logging
import threading
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

UI_HTML_PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>星果 StarCone - 松果 CAM 具身交互屏幕</title>
<style>
  :root {
    --glow: #00B4FF;
    --bg: #0B101B;
    --panel: rgba(18, 26, 44, 0.88);
  }
  * { box-sizing: border-box; margin: 0; padding: 0; user-select: none; }
  body {
    background: radial-gradient(circle at 50% 42%, #152238 0%, var(--bg) 72%);
    color: #EAF4FF;
    font-family: "Microsoft YaHei", "PingFang SC", system-ui, sans-serif;
    min-height: 100vh;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: space-between;
    padding: 18px;
    overflow-x: hidden;
  }
  .top-bar {
    width: 100%; max-width: 860px;
    display: flex; justify-content: space-between; align-items: center;
    font-size: 13px; color: #94ACC8;
  }
  .badge {
    padding: 4px 12px; border-radius: 999px;
    background: rgba(255,255,255,0.07);
    border: 1px solid rgba(255,255,255,0.14);
  }
  .face-stage {
    position: relative;
    width: 340px; height: 240px;
    border-radius: 48px;
    background: #090E18;
    border: 3px solid var(--glow);
    box-shadow: 0 0 42px var(--glow), inset 0 0 28px rgba(0, 180, 255, 0.18);
    display: flex; flex-direction: column;
    align-items: center; justify-content: center;
    cursor: pointer;
    transition: border-color 0.35s, box-shadow 0.35s, transform 0.25s;
  }
  .face-stage:active { transform: scale(0.97); }
  .face-stage.rainbow {
    animation: rainbowGlow 2.4s linear infinite;
  }
  .face-stage.blink {
    animation: blinkGlow 0.55s ease-in-out infinite alternate;
  }
  @keyframes rainbowGlow {
    0% { border-color: #ff3366; box-shadow: 0 0 44px #ff3366; }
    33% { border-color: #00ffcc; box-shadow: 0 0 44px #00ffcc; }
    66% { border-color: #7744ff; box-shadow: 0 0 44px #7744ff; }
    100% { border-color: #ff3366; box-shadow: 0 0 44px #ff3366; }
  }
  @keyframes blinkGlow {
    from { opacity: 1; } to { opacity: 0.45; }
  }
  .eyes-row {
    display: flex; gap: 68px; align-items: center; justify-content: center;
  }
  .eye {
    width: 58px; height: 68px;
    background: var(--glow);
    border-radius: 28px;
    box-shadow: 0 0 20px var(--glow);
    transition: all 0.28s cubic-bezier(0.34, 1.56, 0.64, 1);
    animation: idleBlink 4.6s infinite;
  }
  @keyframes idleBlink {
    0%, 93%, 100% { transform: scaleY(1); }
    96% { transform: scaleY(0.1); }
  }
  /* 表情形变 */
  .emo-happy .eye { height: 34px; border-radius: 34px 34px 10px 10px; transform: translateY(-4px); }
  .emo-shy .eye { height: 28px; border-radius: 30px 30px 8px 8px; background: #FF77BB; box-shadow: 0 0 22px #FF77BB; }
  .emo-curious .eye:first-child { height: 76px; width: 64px; }
  .emo-curious .eye:last-child { height: 54px; width: 52px; }
  .emo-thinking .eye { height: 22px; width: 56px; transform: translateX(8px); }
  .emo-sleepy .eye { height: 10px; border-radius: 8px; opacity: 0.55; animation: none; }
  .emo-dizzy .eye { border-radius: 12px; transform: rotate(25deg) scale(0.88); background: #FF5522; }
  .emo-proud .eye { height: 42px; border-radius: 40px 40px 12px 12px; }

  .blush-row {
    display: flex; gap: 155px; position: absolute; top: 142px; opacity: 0; transition: opacity 0.3s;
  }
  .emo-shy .blush-row, .emo-happy .blush-row { opacity: 0.8; }
  .blush { width: 30px; height: 14px; border-radius: 50%; background: #FF5E9E; filter: blur(4px); }

  .mouth {
    margin-top: 26px;
    width: 36px; height: 14px;
    border-bottom: 4px solid var(--glow);
    border-radius: 0 0 22px 22px;
    transition: all 0.22s;
  }
  .state-SPEAKING .mouth {
    height: 24px; width: 44px; background: rgba(0,220,255,0.22);
    border: 3px solid var(--glow); border-radius: 14px 14px 24px 24px;
    animation: talkMouth 0.26s infinite alternate;
  }
  @keyframes talkMouth {
    from { transform: scaleY(0.55); } to { transform: scaleY(1.15); }
  }

  .subtitles {
    text-align: center; max-width: 720px; margin: 12px 0; min-height: 68px;
  }
  .sub-user { font-size: 14px; color: #8BB4DC; margin-bottom: 6px; }
  .sub-ai { font-size: 20px; font-weight: 600; color: #FFFFFF; line-height: 1.45; }

  .telemetry-strip {
    display: flex; gap: 16px; flex-wrap: wrap; justify-content: center;
    font-size: 13px; color: #A6C2DF; margin-bottom: 10px;
  }
  .console-box {
    width: 100%; max-width: 860px;
    background: var(--panel);
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 18px;
    padding: 14px;
  }
  .input-row { display: flex; gap: 8px; margin-bottom: 10px; }
  input[type="text"] {
    flex: 1; padding: 10px 14px; border-radius: 10px;
    border: 1px solid rgba(255,255,255,0.2);
    background: rgba(8,13,24,0.85); color: #fff; font-size: 14px;
    user-select: text;
  }
  button {
    padding: 8px 13px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.16);
    background: #1B2B48; color: #EAF4FF; cursor: pointer; font-size: 13px;
    transition: background 0.2s;
  }
  button:hover { background: #27406B; }
  button.primary { background: #0077CC; border-color: #33AAFF; font-weight: 600; }
  .btn-groups { display: flex; flex-wrap: wrap; gap: 7px; }
  .group-label { font-size: 12px; color: #7B98B8; width: 100%; margin-top: 4px; }
</style>
</head>
<body>
  <div class="top-bar">
    <span class="badge" id="stateBadge">状态: IDLE</span>
    <span>点击机器人的脸可直接物理唤醒 · 松果 CAM × 华硕 GX10 × ESP32-S3</span>
    <span class="badge" id="engineBadge">引擎: init</span>
  </div>

  <div class="face-stage emo-neutral state-IDLE" id="faceStage" onclick="triggerWake()" title="点击唤醒星果">
    <div class="eyes-row">
      <div class="eye"></div>
      <div class="eye"></div>
    </div>
    <div class="blush-row"><div class="blush"></div><div class="blush"></div></div>
    <div class="mouth"></div>
  </div>

  <div class="subtitles">
    <div class="sub-user" id="subUser">等待语音唤醒：“你好小果”</div>
    <div class="sub-ai" id="subAi">你好，我是星果！点击我的脸或在下方输入指令即可体验交互。</div>
  </div>

  <div class="telemetry-strip">
    <span class="badge" id="gimbalInfo">MG90S 云台: Yaw 90° | Pitch 90°</span>
    <span class="badge" id="lightInfo">WS2812 灯光: breathe (#00B4FF)</span>
    <span class="badge" id="espLineInfo">最近硬件帧: 就绪</span>
  </div>

  <div class="console-box">
    <div class="input-row">
      <input type="text" id="cmdInput" placeholder="输入模拟语音指令，例如：把灯调成紫色并向右看 / 我今天有点累安慰我一下" onkeydown="if(event.key==='Enter')sendText()" />
      <button class="primary" onclick="sendText()">发送语音指令</button>
    </div>
    <div class="btn-groups">
      <div class="group-label">快捷测试指令 & 传感器事件模拟（联调成员3） & 比赛现场备用剧本（联调成员5）：</div>
      <button onclick="quickSay('把灯调成薄荷绿并向左看')">薄荷绿+左看(L0快反)</button>
      <button onclick="quickSay('开启彩虹灯然后点点头')">彩虹灯+点头</button>
      <button onclick="quickSay('云台向右转35度，抬头20度')">精确角度控制</button>
      <button onclick="quickSay('我今天比赛有点紧张，安慰我一下')">情感对话(LLM)</button>
      <button onclick="sendSensor('touch', {pressed:true})">模拟: 摸头(Touch)</button>
      <button onclick="sendSensor('proximity', {distance_mm:260})">模拟: 靠近(VL53L0X)</button>
      <button onclick="sendSensor('imu_alert', {roll:45, shake:true})">模拟: 摇晃(MPU6050)</button>
      <button onclick="triggerDemo('intro')">剧本: 评委自我介绍</button>
      <button onclick="triggerDemo('patrol')">剧本: 环视巡检</button>
      <button onclick="triggerDemo('dance')">剧本: 开心律动舞</button>
      <button onclick="quickSay('退下')">休眠退下</button>
    </div>
  </div>

<script>
const GX10_API = "__GX10_URL__";

function applyUI(data) {
  const ui = data.ui_state || data;
  if (!ui) return;
  const stage = document.getElementById("faceStage");
  const glow = ui.light_hex || "#00B4FF";
  document.documentElement.style.setProperty("--glow", glow);

  stage.className = `face-stage emo-${ui.emotion || 'neutral'} state-${ui.state || 'IDLE'}`;
  if (ui.light_mode === "rainbow") stage.classList.add("rainbow");
  if (ui.light_mode === "blink") stage.classList.add("blink");

  document.getElementById("stateBadge").textContent = `状态: ${ui.state} (${ui.emotion})`;
  document.getElementById("engineBadge").textContent = `引擎: ${ui.source_engine || '-'}`;
  if (ui.subtitle_user) document.getElementById("subUser").textContent = `用户: ${ui.subtitle_user}`;
  if (ui.subtitle_ai) document.getElementById("subAi").textContent = ui.subtitle_ai;

  const g = ui.gimbal || {yaw: 90, pitch: 90};
  document.getElementById("gimbalInfo").textContent = `MG90S 云台: Yaw ${g.yaw}° | Pitch ${g.pitch}°`;
  document.getElementById("lightInfo").textContent = `WS2812 灯光: ${ui.light_mode} (${glow})`;

  if (data.esp32_json_line) {
    document.getElementById("espLineInfo").textContent = `ESP32 帧: ${data.esp32_json_line.slice(0, 68)}...`;
  }
}

async function postJSON(path, payload) {
  const res = await fetch(GX10_API + path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload)
  });
  const data = await res.json();
  applyUI(data);
}

function triggerWake() { postJSON("/api/v1/interact/wake", {trigger: "screen_touch", synthesize_audio: false}); }
function quickSay(text) {
  document.getElementById("cmdInput").value = text;
  sendText();
}
function sendText() {
  const input = document.getElementById("cmdInput");
  const text = input.value.trim();
  if (!text) return;
  postJSON("/api/v1/interact/text", {text, synthesize_audio: false});
  input.value = "";
}
function sendSensor(event, data) {
  postJSON("/api/v1/sensor/event", {type: "event", event, data, synthesize_audio: false});
}
function triggerDemo(scene) {
  postJSON("/api/v1/demo/trigger", {scene, synthesize_audio: false});
}

async function pollState() {
  try {
    const res = await fetch(GX10_API + "/api/v1/state");
    const data = await res.json();
    applyUI(data);
  } catch (e) {}
}
setInterval(pollState, 900);
pollState();
</script>
</body>
</html>
"""


class PineconeUIServer:
    """运行于松果 CAM 的表情屏幕 Web 服务，可直接全屏显示在触摸屏上."""

    def __init__(
        self,
        gx10_url: str = "http://127.0.0.1:8080",
        host: str = "0.0.0.0",
        port: int = 8090,
    ) -> None:
        self.gx10_url = gx10_url.rstrip("/")
        self.host = host
        self.port = port
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        page_bytes = UI_HTML_PAGE.replace("__GX10_URL__", self.gx10_url).encode("utf-8")
        gx10_url = self.gx10_url

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                logger.debug("Pinecone UI HTTP: " + fmt, *args)

            def do_GET(self) -> None:  # noqa: N802
                if self.path in ("/", "/index.html"):
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(page_bytes)))
                    self.end_headers()
                    self.wfile.write(page_bytes)
                    return

                if self.path == "/api/ui_state":
                    try:
                        with urllib.request.urlopen(f"{gx10_url}/api/v1/state", timeout=2.0) as r:
                            raw = r.read()
                    except Exception as exc:
                        raw = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                self.send_response(HTTPStatus.NOT_FOUND)
                self.end_headers()

        return Handler

    def start_background(self) -> int:
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._make_handler())
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="PineconeUIServer",
            daemon=True,
        )
        self._thread.start()
        logger.info("松果 CAM 屏幕表情 UI 服务已启动: http://127.0.0.1:%d", self.port)
        return self.port

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
