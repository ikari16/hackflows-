"""集成化极简调试与控制中心页面（/debug & /console，手机单手底部导航 + 电脑宽屏双列 Bento 自适应）."""

DEBUG_HUB_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, viewport-fit=cover" />
<title>星果 · 集成调试台</title>
<style>
  :root {
    --bg: #080d17;
    --surface: #111827;
    --surface2: #182336;
    --border: rgba(255,255,255,0.09);
    --text: #edf4ff;
    --muted: #8ea4c2;
    --accent: #00d8c8;
    --blue: #2d9cff;
    --amber: #f5b335;
    --red: #ff5647;
    --green: #2ee59d;
    --radius: 14px;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
  html, body {
    background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
    font-size: 14px; line-height: 1.45;
  }
  /* 顶部吸顶状态栏 */
  .topbar {
    position: sticky; top: 0; z-index: 30;
    background: rgba(8, 13, 23, 0.88); backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border);
    padding: 10px 14px;
  }
  .topbar-inner {
    max-width: 1120px; margin: 0 auto;
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  }
  .brand { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 15px; }
  .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--green); box-shadow: 0 0 8px var(--green); }
  .dot.off { background: var(--red); box-shadow: none; }
  .pills { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .pill {
    font-size: 12px; padding: 3px 9px; border-radius: 999px;
    background: var(--surface2); border: 1px solid var(--border); color: #cde2ff; white-space: nowrap;
  }
  .pill.live { border-color: rgba(46,229,157,0.5); color: var(--green); background: rgba(46,229,157,0.12); }
  .pill.warn { border-color: rgba(255,86,71,0.55); color: #ffaba3; background: rgba(255,86,71,0.16); }
  .pill.amber { border-color: rgba(245,179,53,0.5); color: #ffd985; background: rgba(245,179,53,0.14); }
  .nav-links { display: flex; gap: 6px; }
  .nav-links a {
    font-size: 12px; text-decoration: none; color: #9ad8ff;
    padding: 5px 10px; border-radius: 8px; background: var(--surface2); border: 1px solid var(--border);
  }
  .nav-links a:hover { border-color: var(--accent); color: #fff; }

  /* 全局紧急/待授权动态横幅 */
  .alert-strip {
    max-width: 1120px; margin: 10px auto 0; padding: 0 14px; display: none;
  }
  .alert-box {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    padding: 10px 14px; border-radius: 12px; font-size: 13px; font-weight: 600;
  }
  .alert-box.hazard { background: rgba(255,60,40,0.2); border: 1px solid var(--red); color: #ffd8d3; }
  .alert-box.muse { background: rgba(0,216,200,0.14); border: 1px solid var(--accent); color: #c8fff9; }

  /* 桌面双列 Bento / 手机单列分页 */
  .main {
    max-width: 1120px; margin: 0 auto; padding: 12px 14px 24px;
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px;
  }
  .card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 14px;
    display: flex; flex-direction: column; gap: 12px;
  }
  .card-hd {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
  }
  .card-title { font-size: 14px; font-weight: 700; color: #a7dcff; letter-spacing: 0.2px; }
  .card-sub { font-size: 11px; color: var(--muted); }

  .sec-lbl { font-size: 12px; color: var(--muted); margin-bottom: 6px; display: block; }
  .row { display: flex; gap: 8px; align-items: center; }
  .grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; }
  .grid-3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px; }
  .grid-4 { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 7px; }
  .flex-wrap { display: flex; flex-wrap: wrap; gap: 7px; }

  button {
    appearance: none; border: 1px solid var(--border); background: var(--surface2);
    color: var(--text); border-radius: 10px; padding: 8px 11px; min-height: 38px;
    font-size: 13px; font-weight: 500; cursor: pointer; transition: 0.14s ease;
    display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  }
  button:active { transform: scale(0.97); }
  button:hover { border-color: rgba(255,255,255,0.28); }
  button.primary { background: #0b6ec7; border-color: #36a3ff; color: #fff; font-weight: 600; }
  button.accent { background: rgba(0,216,200,0.16); border-color: var(--accent); color: #b8fff8; font-weight: 600; }
  button.ok { background: rgba(46,229,157,0.15); border-color: var(--green); color: #b8ffdf; font-weight: 600; }
  button.amber { background: rgba(245,179,53,0.15); border-color: var(--amber); color: #ffe3a3; font-weight: 600; }
  button.danger { background: rgba(255,86,71,0.18); border-color: var(--red); color: #ffc5bf; font-weight: 600; }
  button.active { background: rgba(0,216,200,0.22); border-color: var(--accent); color: #fff; box-shadow: 0 0 0 1px rgba(0,216,200,0.35); }
  button.sm { min-height: 32px; padding: 5px 9px; font-size: 12px; }

  input[type="text"], input[type="password"], select {
    width: 100%; min-height: 38px; padding: 7px 11px; border-radius: 10px;
    border: 1px solid var(--border); background: #0a101d; color: var(--text);
    font-size: 13px; outline: none;
  }
  input:focus, select:focus { border-color: var(--accent); }
  input[type="range"] { width: 100%; accent-color: var(--accent); height: 26px; cursor: pointer; }

  .chip {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 5px 10px; border-radius: 999px; font-size: 12px;
    background: #142237; border: 1px solid rgba(0,216,200,0.4); color: #e2fbff;
  }
  .chip .py { font-size: 11px; color: #7ed4ff; }
  .chip a { color: #ff8e85; text-decoration: none; font-weight: 700; padding-left: 2px; }

  .slider-box {
    background: #0c1322; border: 1px solid var(--border); border-radius: 11px; padding: 9px 12px;
  }
  .slider-hd { display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); margin-bottom: 4px; }
  .slider-hd strong { color: var(--accent); }

  .log-list {
    background: #090e19; border: 1px solid var(--border); border-radius: 10px;
    padding: 8px 10px; max-height: 195px; overflow-y: auto;
    font-size: 12px; display: flex; flex-direction: column; gap: 6px;
  }
  .log-item { border-bottom: 1px solid rgba(255,255,255,0.05); padding-bottom: 5px; }
  .log-item:last-child { border-bottom: none; padding-bottom: 0; }
  .log-t { color: #6f94ba; font-family: ui-monospace, monospace; margin-right: 6px; }
  .raw-pre {
    display: none; background: #070b14; border: 1px solid var(--border); border-radius: 10px;
    padding: 9px; font-family: ui-monospace, monospace; font-size: 11px; color: #9ad2ff;
    max-height: 195px; overflow: auto; white-space: pre-wrap; word-break: break-all;
  }

  /* 轻提示 Toast */
  .toast {
    position: fixed; top: 58px; left: 50%; transform: translateX(-50%); z-index: 60;
    padding: 8px 15px; border-radius: 999px; font-size: 13px; font-weight: 600;
    background: #103b2f; border: 1px solid var(--green); color: #c5ffe6;
    box-shadow: 0 8px 24px rgba(0,0,0,0.45); display: none; max-width: 90vw; text-align: center;
  }
  .toast.err { background: #4a171b; border-color: var(--red); color: #ffc7c2; }

  /* 手机端底部 4 标签栏（桌面端隐藏） */
  .tabbar {
    display: none; position: fixed; left: 0; right: 0; bottom: 0; z-index: 40;
    background: rgba(11, 17, 30, 0.96); backdrop-filter: blur(14px);
    border-top: 1px solid var(--border);
    padding: 6px 8px calc(6px + env(safe-area-inset-bottom));
  }
  .tabbar-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
  .tab-btn {
    flex-direction: column; gap: 2px; min-height: 46px; padding: 5px 4px;
    background: transparent; border: 1px solid transparent; color: var(--muted); font-size: 11px;
  }
  .tab-btn .ico { font-size: 16px; line-height: 1; }
  .tab-btn.active { background: rgba(0,216,200,0.14); border-color: rgba(0,216,200,0.4); color: var(--accent); }

  /* 手机响应式 (< 820px) */
  @media (max-width: 820px) {
    .main {
      grid-template-columns: 1fr;
      padding: 10px 10px calc(74px + env(safe-area-inset-bottom));
    }
    .tabbar { display: block; }
    .card[data-tab] { display: none; }
    .card[data-tab].mob-show { display: flex; }
    .topbar { padding: 8px 10px; }
    .grid-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    button { min-height: 42px; }
  }
</style>
</head>
<body>

<div class="toast" id="toast"></div>

<header class="topbar">
  <div class="topbar-inner">
    <div class="brand">
      <span class="dot" id="connDot"></span>
      <span>星果 · 集成调试台</span>
    </div>
    <div class="pills">
      <span class="pill" id="pSkin">团子</span>
      <span class="pill" id="pState">待机</span>
      <span class="pill live" id="pWake">喊「团子」</span>
      <span class="pill" id="pLoad">负荷: 低</span>
    </div>
    <div class="nav-links">
      <a href="/tuanzi">四皮肤大屏</a>
      <a href="/settings">详细设置</a>
      <a href="/journal">手账</a>
    </div>
  </div>
</header>

<div class="alert-strip" id="alertStrip"></div>

<main class="main">
  <!-- 卡片 1：表情 · 音量 · 快捷指令 -->
  <section class="card mob-show" data-tab="ctrl">
    <div class="card-hd">
      <span class="card-title">1. 表情 · 音量 · 快捷控制</span>
      <span class="card-sub" id="mokuSub">功德 +0</span>
    </div>

    <div>
      <span class="sec-lbl">四套皮肤直选（实时同步松果 2.4 寸屏与 /tuanzi）</span>
      <div class="grid-4" id="skinBtns">
        <button data-skin="tuanzi" onclick="setSkin('tuanzi')">⚪ 团子</button>
        <button data-skin="thanos" onclick="setSkin('thanos')">🟣 灭霸</button>
        <button data-skin="naiwa" onclick="setSkin('naiwa')">🟡 奶蛙</button>
        <button data-skin="taffy" onclick="setSkin('taffy')">🩷 塔菲</button>
      </div>
    </div>

    <div>
      <span class="sec-lbl">常用互动</span>
      <div class="flex-wrap">
        <button class="amber" id="btnMoku" onclick="doPost('/api/v1/moku', {synthesize_audio:false}, '功德 +1')">🪵 敲木鱼</button>
        <button onclick="doPost('/api/v1/moku/exit', {synthesize_audio:false}, '已退出木鱼')">退出木鱼</button>
        <button onclick="sensor('touch', {pressed:true}, '摸头害羞')">👋 摸头杀</button>
        <button onclick="doPost('/api/v1/drowsy', {synthesize_audio:false}, '防困提醒')">☕ 防困醒醒</button>
        <button class="ok" onclick="doPost('/api/v1/hazard/clear', {}, '警报已解除')">🧹 清警报</button>
      </div>
    </div>

    <div class="slider-box">
      <div class="slider-hd">
        <span>🔊 松果硬件扬声器音量（实时生效，免重启）</span>
        <strong id="volVal">80%</strong>
      </div>
      <div class="row">
        <button class="sm" onclick="stepVol(-10)">-10</button>
        <input type="range" id="volRange" min="0" max="100" step="5" value="80" oninput="onVolInput(this.value)" onchange="applyVol(this.value)" />
        <button class="sm" onclick="stepVol(10)">+10</button>
      </div>
    </div>

    <div>
      <span class="sec-lbl">车内氛围灯（同步模拟器 / ESP32-S3）</span>
      <div class="grid-4">
        <button class="sm" onclick="setLight('breathe','落日橙',72)">🟠 落日橙</button>
        <button class="sm" onclick="setLight('solid','冰蓝',82)">🔵 冰蓝</button>
        <button class="sm" onclick="setLight('breathe','薄荷绿',65)">🟢 薄荷绿</button>
        <button class="sm" onclick="setLight('off','#000000',0)">⚫ 关灯</button>
      </div>
    </div>

    <div>
      <span class="sec-lbl">直接发送文本指令测试大脑与工具</span>
      <div class="row">
        <input type="text" id="cmdInput" placeholder="如：帮我给老婆发消息说晚到十分钟 / 导航去杭州" onkeydown="if(event.key==='Enter')sendCmd()" />
        <button class="primary" onclick="sendCmd()">发送</button>
      </div>
    </div>
  </section>

  <!-- 卡片 2：自定义语音唤醒词与防误触 -->
  <section class="card" data-tab="wake">
    <div class="card-hd">
      <span class="card-title">2. 语音唤醒词（默认「团子」· NPU 离线）</span>
      <span class="card-sub" id="wakeMini">待机</span>
    </div>

    <div class="grid-2">
      <button class="ok" onclick="wakeAct('wake')">🎙 立即手动唤醒</button>
      <button onclick="wakeAct('sleep')">🔇 结束对话回待机</button>
    </div>

    <div>
      <span class="sec-lbl">语音触发模式（旁人闲聊防误触）</span>
      <div class="grid-3" id="modeBtns">
        <button data-mode="wake_word" onclick="setWakePatch({mode:'wake_word'})">喊词唤醒</button>
        <button data-mode="tap_talk" onclick="setWakePatch({mode:'tap_talk'})">点按对讲</button>
        <button data-mode="always_on" onclick="setWakePatch({mode:'always_on'})">常开对话</button>
      </div>
    </div>

    <div>
      <span class="sec-lbl">唤醒词灵敏度（越低越灵敏，越高越防误触）</span>
      <div class="grid-3" id="thrBtns">
        <button class="sm" data-thr="0.2" onclick="setWakePatch({threshold:0.20})">极灵敏 0.20</button>
        <button class="sm" data-thr="0.3" onclick="setWakePatch({threshold:0.30})">标准 0.30</button>
        <button class="sm" data-thr="0.45" onclick="setWakePatch({threshold:0.45})">严格 0.45</button>
      </div>
    </div>

    <div>
      <span class="sec-lbl">自定义添加触发词（任意 ≥2 字中文，逗号分隔，0.5s 热重载 NPU）</span>
      <div class="row">
        <input type="text" id="wakeInput" placeholder="如：灭霸、塔菲、小宝贝、车机醒醒" onkeydown="if(event.key==='Enter')addWake()" />
        <button class="primary" onclick="addWake()">添加</button>
      </div>
    </div>

    <div>
      <div class="row" style="justify-content:space-between;margin-bottom:6px;">
        <span class="sec-lbl" style="margin:0;">当前生效触发词</span>
        <button class="sm" onclick="setWakePatch({action:'reset_default'})">恢复默认团子</button>
      </div>
      <div class="flex-wrap" id="wakeChips"></div>
    </div>
  </section>

  <!-- 卡片 3：车载核心场景一键演练 -->
  <section class="card" data-tab="demo">
    <div class="card-hd">
      <span class="card-title">3. 车载核心场景演练</span>
      <span class="card-sub">路障 · Muse · 熄火 · 传感</span>
    </div>

    <div>
      <span class="sec-lbl">远距非标路障低延迟预警（最高优先级锁定）</span>
      <div class="grid-2">
        <button class="danger" onclick="doPost('/api/v1/hazard/scan', {simulated_hazard:'landslide', synthesize_audio:false}, '山体滑坡预警')">⛰ 山体滑坡</button>
        <button class="danger" onclick="doPost('/api/v1/hazard/scan', {simulated_hazard:'fallen_tree', synthesize_audio:false}, '路面倒树预警')">🌳 路面倒树</button>
        <button class="amber" onclick="doPost('/api/v1/hazard/scan', {simulated_hazard:'rockfall', synthesize_audio:false}, '落石塌方预警')">🪨 塌方落石</button>
        <button onclick="doPost('/api/v1/hazard/scan', {simulated_hazard:'flooded_road', synthesize_audio:false}, '深积水预警')">💧 深积水断路</button>
      </div>
    </div>

    <div>
      <span class="sec-lbl">类 Muse 安全门控助理（起草 → 挥手/轻拍免视授权）</span>
      <div class="flex-wrap">
        <button class="accent" onclick="quickText('帮我给老婆发个消息说前方堵车晚到20分钟')">💬 发消息</button>
        <button class="accent" onclick="quickText('帮我在目的地附近订个湘菜馆两人位')">🍽 订餐厅</button>
        <button class="accent" onclick="quickText('帮我点一杯热美式外卖')">🧋 点外卖</button>
        <button class="ok" onclick="sensor('wave', {distance_mm:95}, '挥手盲操授权')">✋ 挥手授权</button>
        <button onclick="doPost('/api/v1/muse/cancel', {synthesize_audio:false}, '已取消待办')">✖ 取消</button>
      </div>
    </div>

    <div>
      <span class="sec-lbl">燃油车熄火防遗忘 · 导航 · 行车传感模拟</span>
      <div class="flex-wrap">
        <button class="amber" onclick="doPost('/api/v1/parking/engine_off', {trigger:'debug', synthesize_audio:false}, '熄火防遗忘提醒')">🚗 模拟熄火下车</button>
        <button onclick="quickText('查一下前面最近的加油站服务区')">⛽ 查加油站</button>
        <button class="danger" onclick="sensor('hard_brake', {accel_x:-0.88, roll:2}, '急刹感知')">💥 模拟急刹</button>
        <button onclick="sensor('rough_bump', {roll:38, shake:true}, '路面颠簸')">〰 颠簸高负荷</button>
      </div>
    </div>

    <div class="slider-box">
      <div class="slider-hd">
        <span>MPU6050 过弯倾角模拟（≥16° 触发驾驶高负荷门控）</span>
        <strong id="rollVal">0°</strong>
      </div>
      <div class="row">
        <input type="range" id="rollRange" min="-35" max="35" value="0" oninput="sendRoll(this.value)" />
        <button class="sm" onclick="sendRoll(0)">归零</button>
      </div>
    </div>
  </section>

  <!-- 卡片 4：快捷配置与精简实时日志 -->
  <section class="card" data-tab="cfg">
    <div class="card-hd">
      <span class="card-title">4. 快捷配置与实时日志</span>
      <button class="sm" id="rawToggleBtn" onclick="toggleRaw()">原始 JSON</button>
    </div>

    <div class="grid-2">
      <div>
        <span class="sec-lbl">当前优先大模型商</span>
        <select id="providerSel" onchange="saveQuickProvider()"></select>
      </div>
      <div>
        <span class="sec-lbl">快速记一条下车物品</span>
        <div class="row">
          <input type="text" id="tempItemInput" placeholder="如：后备箱伴手礼" onkeydown="if(event.key==='Enter')addTempItem()" />
          <button class="sm primary" onclick="addTempItem()">记</button>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div>
        <span class="sec-lbl">Muse 发消息 Webhook（飞书/企微/Bark）</span>
        <input type="text" id="hookInput" placeholder="填入 URL 即可真推手机" />
      </div>
      <div>
        <span class="sec-lbl">高德地图 Web Key（可选）</span>
        <div class="row">
          <input type="password" id="amapInput" placeholder="留空不修改" />
          <button class="sm primary" onclick="saveChannels()">保存</button>
        </div>
      </div>
    </div>

    <div>
      <div class="row" style="justify-content:space-between;margin-bottom:6px;">
        <span class="sec-lbl" style="margin:0;">实时调试事件流</span>
        <button class="sm" onclick="clearLogs()">清空</button>
      </div>
      <div class="log-list" id="logList"><div class="log-item"><span class="log-t">--:--:--</span>调试台已就绪，正在同步松果状态...</div></div>
      <pre class="raw-pre" id="rawPre">{}</pre>
    </div>
  </section>
</main>

<!-- 手机端底部导航栏 -->
<nav class="tabbar">
  <div class="tabbar-grid">
    <button class="tab-btn active" data-go="ctrl" onclick="switchMobTab('ctrl')"><span class="ico">🎛</span><span>控屏</span></button>
    <button class="tab-btn" data-go="wake" onclick="switchMobTab('wake')"><span class="ico">🎙</span><span>唤醒</span></button>
    <button class="tab-btn" data-go="demo" onclick="switchMobTab('demo')"><span class="ico">🚗</span><span>演练</span></button>
    <button class="tab-btn" data-go="cfg" onclick="switchMobTab('cfg')"><span class="ico">⚙</span><span>配置</span></button>
  </div>
</nav>

<script>
const SKIN_ZH = {tuanzi:"团子", thanos:"紫金灭霸", naiwa:"抽象奶蛙", taffy:"永雏塔菲"};
const STATE_ZH = {idle:"待机", happy:"开心", shy:"害羞", moku:"敲木鱼", obstacle:"路障警报", drowsy:"防困", thinking:"思考", listening:"聆听", speaking:"播报", sleeping:"休眠"};
let logs = [];
let showRaw = false;
let latestSnapshot = {};
let volDragging = false;

function toast(msg, isErr=false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = "toast" + (isErr ? " err" : "");
  el.style.display = "block";
  clearTimeout(window._tt);
  window._tt = setTimeout(() => { el.style.display = "none"; }, 2600);
}

function addLog(msg) {
  const now = new Date();
  const t = now.toTimeString().slice(0,8);
  logs.unshift({t, msg});
  if (logs.length > 18) logs.pop();
  document.getElementById("logList").innerHTML = logs.map(x => `<div class="log-item"><span class="log-t">${x.t}</span>${x.msg}</div>`).join("");
}

function clearLogs() { logs = []; document.getElementById("logList").innerHTML = ""; }
function toggleRaw() {
  showRaw = !showRaw;
  document.getElementById("logList").style.display = showRaw ? "none" : "flex";
  document.getElementById("rawPre").style.display = showRaw ? "block" : "none";
  document.getElementById("rawToggleBtn").textContent = showRaw ? "精简日志" : "原始 JSON";
}

function switchMobTab(tab) {
  document.querySelectorAll(".card[data-tab]").forEach(c => c.classList.toggle("mob-show", c.dataset.tab === tab));
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.go === tab));
}

async function doPost(path, payload, label="") {
  try {
    const res = await fetch(path, {
      method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(payload)
    });
    const data = await res.json();
    const reply = data.ui_state?.subtitle_ai || data.spoken_reply || data.parking_reminder?.speech || (data.ok ? (label || "已执行") : (data.error || "失败"));
    addLog((label ? `[${label}] ` : "") + reply);
    toast(label || reply, data.ok === false);
    if (data.ok === false && data.error) return data;
    refreshState();
    return data;
  } catch (e) {
    toast("请求失败: " + e.message, true);
  }
}

function setSkin(skin) { doPost("/api/v1/skin", {skin, synthesize_audio:false}, "切皮肤:" + SKIN_ZH[skin]); }
function sensor(event, data, label) { doPost("/api/v1/sensor/event", {type:"event", event, data, synthesize_audio:false}, label); }
function quickText(text) { doPost("/api/v1/interact/text", {text, synthesize_audio:false}, "指令"); }
function sendCmd() {
  const el = document.getElementById("cmdInput");
  const txt = el.value.trim();
  if (!txt) return;
  el.value = "";
  quickText(txt);
}
function setLight(mode, color, brightness) {
  doPost("/api/v1/harness/tool/control_cabin_light", {mode, color, brightness}, "氛围灯");
}

function onVolInput(v) {
  volDragging = true;
  document.getElementById("volVal").textContent = v + "%";
}
async function applyVol(v) {
  volDragging = false;
  const val = Math.max(0, Math.min(100, Number(v)));
  document.getElementById("volRange").value = val;
  document.getElementById("volVal").textContent = val + "%";
  await doPost("/api/v1/hardware/volume", {volume: val}, `音量 ${val}%`);
}
function stepVol(delta) {
  const cur = Number(document.getElementById("volRange").value || 80);
  applyVol(cur + delta);
}

function sendRoll(v) {
  document.getElementById("rollRange").value = v;
  document.getElementById("rollVal").textContent = v + "°";
  fetch("/api/v1/sensor/event", {
    method: "POST", headers: {"Content-Type":"application/json"},
    body: JSON.stringify({type:"telemetry", data:{roll:Number(v), accel_x:0, accel_y:Number(v)/42, accel_z:1.0, distance_mm:700, vbat:5.0}, synthesize_audio:false})
  }).then(() => refreshState());
}

async function setWakePatch(patch) {
  const data = await doPost("/api/v1/wake_words", patch, "更新唤醒词");
  if (data && data.ok) renderWake(data);
}
async function addWake() {
  const el = document.getElementById("wakeInput");
  const word = el.value.trim();
  if (!word) return;
  const data = await doPost("/api/v1/wake_words", {action:"add", word}, "添加唤醒词:" + word);
  if (data && data.ok) { el.value = ""; renderWake(data); }
}
async function delWake(word) {
  const data = await doPost("/api/v1/wake_words", {action:"remove", word}, "移除:" + word);
  if (data && data.ok) renderWake(data);
}
async function wakeAct(action) {
  const data = await doPost("/api/v1/wake_words/action", {action}, action === "wake" ? "手动唤醒" : "结束对话");
  if (data && data.ok) renderWake(data);
}

async function loadSettingsOnce() {
  try {
    const s = await (await fetch("/api/v1/settings")).json();
    const sel = document.getElementById("providerSel");
    sel.innerHTML = "";
    for (const p of (s.providers || [])) {
      const o = document.createElement("option");
      o.value = p.id; o.textContent = p.label + (p.configured ? " ✓" : "");
      if (p.id === s.active_provider) o.selected = true;
      sel.appendChild(o);
    }
    const off = document.createElement("option");
    off.value = "offline"; off.textContent = "纯离线兜底模式";
    if (s.active_provider === "offline") off.selected = true;
    sel.appendChild(off);
    document.getElementById("hookInput").value = s.muse_agent?.webhook_url || "";
  } catch (e) {}
  try {
    const v = await (await fetch("/api/v1/hardware/volume")).json();
    if (v && v.ok && !volDragging) {
      document.getElementById("volRange").value = v.volume;
      document.getElementById("volVal").textContent = v.volume + "%";
    }
  } catch (e) {}
}

async function saveQuickProvider() {
  const pid = document.getElementById("providerSel").value;
  await doPost("/api/v1/settings", {active_provider: pid}, "切换模型商:" + pid);
}
async function addTempItem() {
  const el = document.getElementById("tempItemInput");
  const name = el.value.trim();
  if (!name) return;
  el.value = "";
  await doPost("/api/v1/reminders", {action:"add_temp", name, location:""}, "已记下车物品:" + name);
}
async function saveChannels() {
  const webhook_url = document.getElementById("hookInput").value.trim();
  const amap_key = document.getElementById("amapInput").value.trim();
  const patch = {muse_agent:{webhook_url}};
  if (amap_key) patch.navigation = {amap_key};
  await doPost("/api/v1/settings", patch, "通道配置已保存");
}

function renderWake(w) {
  if (!w) return;
  const rt = w.runtime || {};
  const words = w.words || ["团子"];
  const mainW = words[0] || "团子";
  const stPill = document.getElementById("pWake");
  const mini = document.getElementById("wakeMini");

  if (rt.wake_status === "listening") {
    stPill.className = "pill live"; stPill.textContent = `🎙 聆听中 ${rt.remaining_sec || 0}s`;
    mini.textContent = `聆听中 (${rt.remaining_sec || 0}s)`;
  } else if (rt.wake_status === "connecting") {
    stPill.className = "pill amber"; stPill.textContent = `⚡ 已唤醒·接通中`;
    mini.textContent = `唤醒词「${rt.last_triggered_word || mainW}」接通中`;
  } else if (w.mode === "tap_talk") {
    stPill.className = "pill"; stPill.textContent = `🔇 点按对讲`;
    mini.textContent = "待机静音";
  } else if (w.mode === "always_on") {
    stPill.className = "pill live"; stPill.textContent = `🎙 常开对话`;
    mini.textContent = "常开收音";
  } else {
    stPill.className = rt.kws_ready ? "pill live" : "pill amber";
    stPill.textContent = rt.kws_ready ? `喊「${mainW}」` : "唤醒启动中";
    mini.textContent = rt.kws_ready ? `NPU 监听中` : "加载 NPU 中";
  }

  document.querySelectorAll("#modeBtns button").forEach(b => b.classList.toggle("active", b.dataset.mode === w.mode));
  const thr = Number(w.threshold || 0.30);
  document.querySelectorAll("#thrBtns button").forEach(b => b.classList.toggle("active", Math.abs(Number(b.dataset.thr) - thr) < 0.06));

  document.getElementById("wakeChips").innerHTML = (w.compiled || []).map(it => `
    <span class="chip">
      <strong>${it.word}</strong>
      <span class="py">${it.pinyin || "?"}</span>
      <a href="javascript:void(0)" onclick="delWake('${it.word}')">×</a>
    </span>
  `).join("");
}

async function refreshState() {
  try {
    const data = await (await fetch("/api/v1/state")).json();
    latestSnapshot = data;
    document.getElementById("connDot").className = "dot";

    const ui = data.ui_state || {};
    const skin = ui.active_skin || "tuanzi";
    const st = ui.tuanzi_state || "idle";
    document.getElementById("pSkin").textContent = SKIN_ZH[skin] || skin;
    document.getElementById("pState").textContent = STATE_ZH[st] || st;
    const pLoad = document.getElementById("pLoad");
    pLoad.textContent = ui.driving_load === "high" ? "负荷: 高" : "负荷: 低";
    pLoad.className = "pill" + (ui.driving_load === "high" ? " warn" : "");

    document.getElementById("mokuSub").textContent = `功德 +${ui.moku_count || 0}`;
    document.getElementById("btnMoku").textContent = `🪵 敲木鱼 (${ui.moku_count || 0})`;
    document.querySelectorAll("#skinBtns button").forEach(b => b.classList.toggle("active", b.dataset.skin === skin));

    if (data.wake_words) renderWake(data.wake_words);

    // 顶部紧急路障或待确认 Muse 快捷操作条
    const strip = document.getElementById("alertStrip");
    if (ui.active_hazard) {
      strip.style.display = "block";
      strip.innerHTML = `<div class="alert-box hazard"><span>⚠ 高危路障警报：${ui.active_hazard.label_zh || ui.active_hazard.hazard}</span><button class="sm danger" onclick="doPost('/api/v1/hazard/clear',{},'警报已解除')">立即解除</button></div>`;
    } else if (ui.pending_muse) {
      const m = ui.pending_muse;
      strip.style.display = "block";
      strip.innerHTML = `<div class="alert-box muse"><span>💬 Muse 待确认：${m.title}（${m.status === 'awaiting_approval' ? '可立即授权' : '驾驶高负荷暂缓中'}）</span><div class="row"><button class="sm ok" onclick="doPost('/api/v1/muse/approve',{method:'debug_web',synthesize_audio:false},'Muse 已授权')">✅ 授权执行</button><button class="sm" onclick="doPost('/api/v1/muse/cancel',{synthesize_audio:false},'已取消')">取消</button></div></div>`;
    } else {
      strip.style.display = "none";
    }

    if (showRaw) {
      document.getElementById("rawPre").textContent = JSON.stringify({
        skin, state: st, driving_load: ui.driving_load,
        subtitle_ai: ui.subtitle_ai,
        wake: data.wake_words?.runtime,
        esp32: data.last_esp32_frame,
      }, null, 2);
    }
  } catch (e) {
    document.getElementById("connDot").className = "dot off";
  }
}

loadSettingsOnce();
refreshState();
setInterval(refreshState, 1400);
</script>
</body>
</html>
"""
