"""星果 StarCone · 车主手机伴侣主控页 (/app)
面向普通燃油车车主与现场体验者设计：极简哑光黑曜石移动优先 UI。
核心能力：
  1. 一键场景模式（长途护航 / 堵车解压 / 展厅演示 / 夜间护眼）
  2. 实时 Muse 手机消息接收桥（车端语音起草授权后，手机页即时叮咚提示，1 键拉起系统发短信 / 一键复制发微信 / 高德导航 / 美团外卖，并支持 Bark/飞书/企微 Webhook）
  3. 松果后置真镜头实拍路况扫描 + 自动巡检开关 + 实拍画面预览
  4. 音量、敲木鱼、熄火下车清单快记
"""

MOBILE_APP_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover" />
<title>星果 StarCone · 车主手机伴侣</title>
<style>
  :root {
    --bg: #0B0C0E;
    --panel: #14171C;
    --panel-2: #1B1F26;
    --line: rgba(255,255,255,0.08);
    --line-hi: rgba(255,255,255,0.16);
    --text: #F3F5F8;
    --text-2: #A5AEBC;
    --text-3: #6C7585;
    --inv-bg: #F3F5F8;
    --inv-text: #0B0C0E;
    --ok: #30C48D;
    --amber: #E5A037;
    --danger: #E5484D;
    --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
    --sans: "Inter", "PingFang SC", -apple-system, BlinkMacSystemFont, "Microsoft YaHei", sans-serif;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
  html, body {
    background: var(--bg); color: var(--text); font-family: var(--sans);
    font-size: 14px; line-height: 1.45; min-height: 100%;
    -webkit-font-smoothing: antialiased;
  }
  .wrap {
    max-width: 520px; margin: 0 auto;
    padding: 14px 14px calc(28px + env(safe-area-inset-bottom));
    display: flex; flex-direction: column; gap: 12px;
  }
  .topbar {
    display: flex; align-items: center; justify-content: space-between;
    padding: 4px 2px 6px;
  }
  .brand { display: flex; align-items: center; gap: 9px; }
  .logo {
    width: 26px; height: 26px; border-radius: 7px;
    background: var(--inv-bg); color: var(--inv-text);
    display: grid; place-items: center; font-weight: 800; font-size: 11px; letter-spacing: -0.02em;
  }
  .brand-name { font-weight: 700; font-size: 15px; letter-spacing: 0.02em; }
  .top-links { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .pill-link {
    font-size: 12px; color: var(--text-2); text-decoration: none;
    border: 1px solid var(--line-hi); border-radius: 8px; padding: 5px 9px;
    background: var(--panel); white-space: nowrap;
  }
  .pill-exit {
    min-height: auto; padding: 5px 10px; border-radius: 8px; font-size: 12px; font-weight: 600;
    background: rgba(229,72,77,0.22); border: 1px solid rgba(229,72,77,0.68); color: #FFD0D2;
    white-space: nowrap;
  }
  .pill-exit:active { opacity: 0.78; }

  /* 旅拍相册 & 导出网格 */
  .storage-path {
    font-family: var(--mono); font-size: 11px; color: var(--text-3);
    background: var(--bg); border: 1px solid var(--line); border-radius: 8px;
    padding: 7px 10px; word-break: break-all; line-height: 1.5;
  }
  .photo-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }
  .photo-tile {
    background: var(--bg); border: 1px solid var(--line-hi); border-radius: 10px;
    overflow: hidden; display: flex; flex-direction: column;
  }
  .photo-tile a.thumb-a { display: block; aspect-ratio: 4 / 3; background: #000; overflow: hidden; }
  .photo-tile img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .photo-meta { padding: 7px 8px; display: flex; flex-direction: column; gap: 5px; }
  .photo-cap { font-size: 11.5px; color: var(--text-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .photo-sub { font-size: 10.5px; color: var(--text-3); font-family: var(--mono); }
  .dash-item {
    display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
    background: var(--bg); border: 1px solid var(--line); border-radius: 9px; padding: 8px 10px;
  }

  .card {
    background: var(--panel); border: 1px solid var(--line);
    border-radius: 14px; padding: 14px;
    display: flex; flex-direction: column; gap: 11px;
  }
  .card.alert-red { border-color: rgba(229,72,77,0.65); background: rgba(229,72,77,0.10); }
  .card.alert-amber { border-color: rgba(229,160,55,0.60); background: rgba(229,160,55,0.08); }
  .card.alert-ok { border-color: rgba(48,196,141,0.50); background: rgba(48,196,141,0.07); }

  .hd { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .title { font-size: 13px; font-weight: 600; color: var(--text); letter-spacing: 0.01em; }
  .sub { font-size: 12px; color: var(--text-3); }
  .mono { font-family: var(--mono); }

  /* 顶部实时状态英雄卡 */
  .hero { display: flex; align-items: center; gap: 12px; }
  .avatar-box {
    width: 64px; height: 64px; border-radius: 14px; overflow: hidden; flex-shrink: 0;
    background: #000; border: 1px solid var(--line-hi);
    display: grid; place-items: center;
  }
  .avatar-box img { width: 100%; height: 100%; object-fit: contain; }
  .hero-info { flex: 1; min-width: 0; }
  .hero-row { display: flex; align-items: center; gap: 7px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); flex-shrink: 0; }
  .dot.amber { background: var(--amber); }
  .dot.red { background: var(--danger); }
  .dot.muted { background: var(--text-3); }
  .hero-name { font-size: 15px; font-weight: 700; }
  .hero-sub {
    font-size: 12.5px; color: var(--text-2); margin-top: 3px;
    overflow: hidden; text-overflow: ellipsis; display: -webkit-box;
    -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  }

  /* 通用按钮 */
  button, .btn-a {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    min-height: 40px; padding: 0 13px; border-radius: 10px;
    border: 1px solid var(--line-hi); background: var(--panel-2); color: var(--text);
    font-family: inherit; font-size: 13px; font-weight: 500; cursor: pointer;
    text-decoration: none; transition: opacity 0.14s, background 0.14s, border-color 0.14s;
  }
  button:active, .btn-a:active { opacity: 0.78; }
  button.primary, .btn-a.primary { background: var(--inv-bg); color: var(--inv-text); border-color: var(--inv-bg); font-weight: 600; }
  button.ok, .btn-a.ok { background: rgba(48,196,141,0.16); border-color: rgba(48,196,141,0.5); color: #A6F4D5; }
  button.amber, .btn-a.amber { background: rgba(229,160,55,0.16); border-color: rgba(229,160,55,0.5); color: #F9D99A; }
  button.danger, .btn-a.danger { background: rgba(229,72,77,0.18); border-color: rgba(229,72,77,0.55); color: #FFC0C2; }
  button.sm { min-height: 34px; padding: 0 11px; font-size: 12.5px; border-radius: 8px; }

  .g2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }
  .row { display: flex; align-items: center; gap: 8px; }
  .wrap-row { display: flex; flex-wrap: wrap; gap: 8px; }

  /* 4 大一键场景模式 */
  .mode-btn {
    flex-direction: column; align-items: flex-start; justify-content: center;
    padding: 11px 12px; min-height: 66px; gap: 3px; text-align: left;
  }
  .mode-btn .m-t { font-size: 13.5px; font-weight: 600; }
  .mode-btn .m-d { font-size: 11.5px; color: var(--text-3); font-weight: 400; }
  .mode-btn.active {
    background: var(--inv-bg); color: var(--inv-text); border-color: var(--inv-bg);
  }
  .mode-btn.active .m-d { color: #4A515E; }

  /* 后置实拍画面 */
  .cam-frame {
    width: 100%; aspect-ratio: 4 / 3; border-radius: 10px; overflow: hidden;
    background: #060709; border: 1px solid var(--line);
    position: relative; display: grid; place-items: center;
  }
  .cam-frame img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .cam-badge {
    position: absolute; left: 8px; top: 8px;
    padding: 3px 8px; border-radius: 6px; font-size: 11px;
    background: rgba(11,12,14,0.78); border: 1px solid var(--line-hi);
    color: var(--text); backdrop-filter: blur(6px);
  }
  .cam-empty { color: var(--text-3); font-size: 12.5px; padding: 16px; text-align: center; }
  .freq-row {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding-top: 2px;
  }
  .freq-seg {
    display: inline-flex; background: var(--bg); border: 1px solid var(--line);
    border-radius: 8px; padding: 2px; gap: 2px;
  }
  .freq-seg button {
    min-height: 26px; padding: 0 11px; border: none; border-radius: 6px;
    background: transparent; color: var(--text-3); font-size: 11.5px; font-family: var(--mono);
  }
  .freq-seg button.active {
    background: var(--inv-bg); color: var(--inv-text); font-weight: 600;
  }

  /* Muse 消息体 */
  .msg-bubble {
    background: var(--bg); border: 1px solid var(--line-hi);
    border-radius: 10px; padding: 10px 12px; font-size: 13px; color: var(--text);
    word-break: break-word;
  }

  /* 输入与滑条 */
  input[type="text"] {
    flex: 1; min-width: 0; min-height: 38px; padding: 0 11px; border-radius: 9px;
    border: 1px solid var(--line-hi); background: var(--bg); color: var(--text);
    font-size: 13px; font-family: inherit;
  }
  input[type="range"] { width: 100%; accent-color: var(--inv-bg); }
  .chip {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 4px 10px; border-radius: 999px; font-size: 12px;
    background: var(--bg); border: 1px solid var(--line-hi); color: var(--text-2);
  }
  .chip.temp { border-color: rgba(229,160,55,0.45); color: #F9D99A; }

  /* 声音情绪感知卡片 */
  .emo-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .emo-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: var(--panel-2); border: 1px solid var(--line-hi); color: var(--text);
  }
  .emo-pill.is-danger { background: rgba(229,72,77,0.18); border-color: rgba(229,72,77,0.52); color: #FFC0C2; }
  .emo-pill.is-amber { background: rgba(229,160,55,0.16); border-color: rgba(229,160,55,0.50); color: #F9D99A; }
  .emo-pill.is-ok { background: rgba(48,196,141,0.16); border-color: rgba(48,196,141,0.50); color: #A6F4D5; }
  .emo-pill.is-cool { background: rgba(96,165,250,0.15); border-color: rgba(96,165,250,0.45); color: #BFDBFE; }
  .emo-chips { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px; }
  .emo-chips button { min-height: 32px; padding: 0 8px; font-size: 12px; border-radius: 8px; }

  .toast {
    position: fixed; left: 50%; bottom: calc(20px + env(safe-area-inset-bottom));
    transform: translate(-50%, 10px); opacity: 0; pointer-events: none; z-index: 99;
    padding: 9px 15px; border-radius: 9px; font-size: 12.5px; font-weight: 500;
    background: var(--inv-bg); color: var(--inv-text); transition: all 0.18s ease;
    box-shadow: 0 8px 24px rgba(0,0,0,0.45);
  }
  .toast.show { opacity: 1; transform: translate(-50%, 0); }
</style>
</head>
<body>
<div class="toast" id="toast"></div>

<div class="wrap">
  <header class="topbar">
    <div class="brand">
      <div class="logo">SC</div>
      <span class="brand-name">星果车主伴侣</span>
    </div>
    <div class="top-links">
      <a class="pill-link" href="/debug">专业控制台</a>
      <a class="pill-link" href="/tuanzi">大屏</a>
      <button class="pill-exit" onclick="exitToLauncher()">退出桌面</button>
    </div>
  </header>

  <!-- 1. 高危警报置顶条（有险情时自动弹出） -->
  <section class="card alert-red" id="hazardCard" style="display:none;">
    <div class="hd">
      <span class="title" id="hazardTitle">前方突发路障高危预警</span>
      <button class="sm danger" onclick="postApi('/api/v1/hazard/clear',{},'解除警报')">解除警报</button>
    </div>
    <div style="font-size:13px;color:#FFD8D9;" id="hazardDetail"></div>
  </section>

  <!-- 2. 实时设备状态 + 语音唤醒 -->
  <section class="card">
    <div class="hero">
      <div class="avatar-box" onclick="tapAvatar()">
        <img id="heroAvatar" src="/assets/skins/tuanzi/idle.png" alt="星果" />
      </div>
      <div class="hero-info">
        <div class="hero-row">
          <span class="dot" id="wakeDot"></span>
          <span class="hero-name" id="heroName">团子 · 待机</span>
        </div>
        <div class="hero-sub" id="heroSub">喊「团子」唤醒语音，或直接点击下方一键场景模式。</div>
        <div class="sub mono" id="heroHwLine" style="margin-top:4px;font-size:11px;">单机一体 · 离线 MobileNetV2 就绪</div>
      </div>
    </div>
    <div class="g2">
      <button class="primary" id="wakeBtn" onclick="toggleWake()">唤醒说话</button>
      <button class="amber" id="mokuBtn" onclick="postApi('/api/v1/moku',{synthesize_audio:false},'敲木鱼')">敲木鱼 · 0</button>
    </div>
  </section>

  <!-- 2.5 声音情绪实时感知（7 类车载情绪 · 8.49MB 端侧离线 ONNX） -->
  <section class="card" id="appVeCard">
    <div class="hd">
      <span class="title">声音情绪实时感知</span>
      <span class="sub mono" id="appVeModelStat">离线 ONNX 就绪</span>
    </div>
    <div class="emo-row">
      <span class="emo-pill" id="appVeBadge">平静待机 · --%</span>
      <span class="sub mono" id="appVeMeta">7 类车载情绪 · 端侧离线</span>
    </div>
    <div class="msg-bubble" id="appVeQuote">「喊一声或点下方听 3 秒，团子实时感知你的语气情绪并温柔回应。」</div>
    <div class="g2">
      <button class="primary" id="appVeBoardBtn" onclick="runAppBoardMicEmotion()">松果麦听 3 秒</button>
      <button id="appVePhoneBtn" onclick="toggleAppPhoneMicEmotion()">手机麦监听</button>
    </div>
    <div class="emo-chips">
      <button class="danger" onclick="runAppEmotionDemo('angry_stress')">路怒→木鱼</button>
      <button class="amber" onclick="runAppEmotionDemo('tired_yawn')">犯困→提神</button>
      <button class="ok" onclick="runAppEmotionDemo('happy')">开心</button>
      <button onclick="runAppEmotionDemo('sad')">难过</button>
      <button class="danger" onclick="runAppEmotionDemo('surprised_alert')">惊呼</button>
      <button onclick="runAppEmotionDemo('confused_question')">疑惑</button>
    </div>
  </section>

  <!-- 3. 实时手机消息接收桥（Muse 手机联动核心！） -->
  <section class="card" id="museCard">
    <div class="hd">
      <span class="title">手机消息与代办桥 (Muse)</span>
      <span class="sub mono" id="museBadge">待命中</span>
    </div>

    <!-- 待授权确认区 -->
    <div id="musePendingBox" style="display:none;flex-direction:column;gap:9px;">
      <div class="msg-bubble" id="musePendingTxt"></div>
      <div class="g2">
        <button class="ok" onclick="postApi('/api/v1/muse/approve',{method:'phone_app',synthesize_audio:false},'已授权执行')">授权并推到本手机</button>
        <button onclick="postApi('/api/v1/muse/cancel',{synthesize_audio:false},'已取消代办')">取消</button>
      </div>
    </div>

    <!-- 已授权真机执行卡片 -->
    <div id="museExecBox" style="display:none;flex-direction:column;gap:9px;">
      <div class="msg-bubble" id="museExecTxt"></div>
      <div class="g2">
        <a class="btn-a primary" id="appSmsLink" href="sms:?body=">拉起发短信</a>
        <button id="copyMsgBtn" onclick="copyMuseMsg()">一键复制发微信</button>
      </div>
      <div class="g2">
        <a class="btn-a" id="appAmapLink" href="https://uri.amap.com/search?keyword=%E9%A4%90%E5%8E%85" target="_blank">打开高德地图</a>
        <a class="btn-a" id="appFoodLink" href="https://h5.waimai.meituan.com/waimai/mindex/home" target="_blank">打开美团外卖</a>
      </div>
    </div>

    <!-- 快速试发一行按钮（5大现实高频车载任务） -->
    <div id="museQuickRow" class="wrap-row">
      <button class="sm" onclick="draftMuse('帮我给家人发个消息说前方路况良好正在回家')">报平安消息</button>
      <button class="sm" onclick="draftMuse('帮我写个待办：到公司后发项目报价')">写日程待办</button>
      <button class="sm" onclick="draftMuse('快到家了帮我提前打开家里客厅空调')">开家里空调</button>
      <button class="sm" onclick="draftMuse('帮我在目的地附近订个餐厅两人位')">订附近餐厅</button>
    </div>

    <div class="sub mono" id="cloudCountRow">已连云端通道：0 MCP · 0 机器人账号（可在专业控制台 /debug 管理全部工具）</div>

    <details style="margin-top:2px;">
      <summary style="font-size:12px;color:var(--text-3);cursor:pointer;">快速添加机器人账号（飞书 / 企微 / Server酱微信 / Bark / 车家互联）</summary>
      <div style="display:flex;flex-direction:column;gap:8px;margin-top:8px;">
        <div class="g2">
          <select id="appBotPlat" style="min-height:38px;border-radius:9px;border:1px solid var(--line-hi);background:var(--bg);color:var(--text);padding:0 10px;font-size:12.5px;">
            <option value="feishu">飞书群机器人</option>
            <option value="wecom">企业微信机器人</option>
            <option value="serverchan">Server酱(直推微信)</option>
            <option value="bark">Bark(iPhone弹窗)</option>
            <option value="dingtalk">钉钉群机器人</option>
            <option value="home_assistant">Home Assistant</option>
            <option value="generic">通用 Webhook</option>
          </select>
          <input type="text" id="appBotName" placeholder="备注名，如：家庭群" />
        </div>
        <div class="row">
          <input type="text" id="hookUrl" placeholder="粘贴机器人 Webhook URL 或 SendKey" />
          <button class="sm primary" onclick="saveHook()">接入</button>
        </div>
      </div>
    </details>

    <details style="margin-top:2px;">
      <summary style="font-size:12px;color:var(--text-3);cursor:pointer;">快速接入云端无线 MCP Server（高德 / 飞书 / Zapier / GX10）</summary>
      <div style="display:flex;flex-direction:column;gap:8px;margin-top:8px;">
        <div class="g2">
          <input type="text" id="appMcpName" placeholder="名称，如：高德地图 MCP" />
          <input type="text" id="appMcpTok" placeholder="Bearer Token（可选）" />
        </div>
        <div class="row">
          <input type="text" id="appMcpUrl" placeholder="标准 MCP URL，如 https://mcp.amap.com/mcp?key=..." />
          <button class="sm primary" onclick="saveAppMcp()">接入</button>
        </div>
      </div>
    </details>
  </section>

  <!-- 4. 一键场景模式（4 合 1 最方便入口） -->
  <section class="card">
    <div class="hd">
      <span class="title">一键驾驶场景模式</span>
      <span class="sub" id="modeNameLbl">展厅演示</span>
    </div>
    <div class="g2" id="modeGrid">
      <button class="mode-btn" data-mode="highway_guard" onclick="setMode('highway_guard')">
        <span class="m-t">长途护航</span>
        <span class="m-d">自动路障巡检 · 冰蓝提神</span>
      </button>
      <button class="mode-btn" data-mode="traffic_relax" onclick="setMode('traffic_relax')">
        <span class="m-t">堵车解压</span>
        <span class="m-d">暖橙氛围灯 · 敲木鱼积功德</span>
      </button>
      <button class="mode-btn active" data-mode="demo_booth" onclick="setMode('demo_booth')">
        <span class="m-t">展厅演示</span>
        <span class="m-d">高抗噪唤醒 · 90% 清晰音量</span>
      </button>
      <button class="mode-btn" data-mode="night_care" onclick="setMode('night_care')">
        <span class="m-t">夜间护眼</span>
        <span class="m-d">点按免打扰 · 柔和薄荷光</span>
      </button>
    </div>
  </section>

  <!-- 5. 松果后置镜头前路实时预警 -->
  <section class="card">
    <div class="hd">
      <span class="title">后置镜头前路预警</span>
      <span class="sub mono" id="patrolStat">巡检关闭</span>
    </div>
    <div class="cam-frame" id="camFrame">
      <span class="cam-badge" id="camBadge">等待实拍</span>
      <img id="camImg" src="" alt="前路实拍" style="display:none;" />
      <div class="cam-empty" id="camEmpty">点击下方「实拍扫描前路」即刻调用松果后置镜头抓拍并分析路况</div>
    </div>
    <div class="g2">
      <button class="primary" id="scanBtn" onclick="realCameraScan()">实拍扫描前路</button>
      <button id="appLiveBtn" onclick="toggleAppLive()">开启实时流 (15fps)</button>
    </div>
    <div class="g2">
      <button class="sm danger" id="appDashBtn" onclick="toggleAppDash()">行车记录仪：开始录影</button>
      <button class="sm" id="patrolBtn" onclick="togglePatrol()">每 2s 自动巡检</button>
    </div>
    <div class="freq-row">
      <span class="sub">自动巡检频率</span>
      <div class="freq-seg" id="patrolFreqSeg">
        <button data-iv="1" onclick="setPatrolFreq(1)">1s</button>
        <button class="active" data-iv="2" onclick="setPatrolFreq(2)">2s</button>
        <button data-iv="3" onclick="setPatrolFreq(3)">3s</button>
      </div>
    </div>
  </section>

  <!-- 5.5 旅拍相册 & 行车录像 · 查看与导出 -->
  <section class="card" id="appMediaCard">
    <div class="hd">
      <span class="title">旅拍相册 &amp; 行车录像 · 查看与导出</span>
      <span class="sub mono" id="appMediaCount">0 张照片 · 0 段录像</span>
    </div>
    <div class="storage-path" id="appStoragePath">
      照片: /root/starcone/cache/snapshots/<br/>录像: /root/starcone/cache/dashcam/
    </div>
    <div class="g2">
      <button class="primary" id="appSnapPhotoBtn" onclick="takeTravelPhoto()">立刻拍一张旅拍</button>
      <button onclick="loadMediaGallery(true)">刷新相册</button>
    </div>
    <a class="btn-a ok" href="/api/v1/media/export_zip" download="starcone_media_export.zip">一键打包导出全部 (ZIP)</a>
    <div class="photo-grid" id="appPhotoGrid">
      <div class="sub" style="grid-column:1/-1;text-align:center;padding:10px 0;">正在加载松果旅拍照片...</div>
    </div>
    <div style="display:flex;flex-direction:column;gap:7px;" id="appDashClips"></div>
  </section>

  <!-- 6. 音量与下车防遗忘清单 -->
  <section class="card">
    <div class="hd">
      <span class="title">板端音量与下车防遗忘清单</span>
      <span class="sub mono" id="volTxt">80%</span>
    </div>
    <input type="range" id="volSlider" min="0" max="100" step="5" value="80" oninput="volTxt.textContent=this.value+'%'" onchange="setVolume(this.value)" />
    <div class="wrap-row" id="remChips"></div>
    <div class="row">
      <input type="text" id="tempRemIn" placeholder="临时记一件下车要拿的东西，如：副驾文件袋" onkeydown="if(event.key==='Enter')addRem()" />
      <button class="sm primary" onclick="addRem()">记下</button>
    </div>
    <button class="sm" onclick="postApi('/api/v1/parking/engine_off',{trigger:'phone_app',synthesize_audio:false},'播报下车清单')">现在播报熄火下车清单</button>
    <button class="sm" style="margin-top:8px;border-color:rgba(230,74,78,0.5);color:#ff9496;" onclick="exitToLauncher()">退出星果副驾 · 返回松果默认开机界面</button>
  </section>
</div>

<script>
const SKIN_ZH = {tuanzi:"团子", thanos:"紫金灭霸", naiwa:"抽象奶蛙", taffy:"永雏塔菲"};
const STATE_ZH = {idle:"待机", happy:"开心", shy:"害羞", moku:"敲木鱼", obstacle:"高危警报", drowsy:"防困醒醒", thinking:"思考中", listening:"聆听中", speaking:"播报中", sleeping:"休眠"};
const MODE_ZH = {highway_guard:"长途护航", traffic_relax:"堵车解压", demo_booth:"展厅演示", night_care:"夜间护眼"};

let curWakeStatus = "standby";
let curPatrolEnabled = false;
let curPatrolIntervalSec = 2.0;
let patrolFreqDirty = false;
let appRefreshing = false;
let curAppDashOn = false;
let appLiveOn = false;
let lastExecTaskId = "";
let lastExecCopyText = "";
let lastSnapSeq = -1;

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window._t);
  window._t = setTimeout(() => el.classList.remove("show"), 2200);
}

async function exitToLauncher() {
  if (!confirm("确认退出星果副驾并返回松果原厂开机界面？")) return;
  try {
    const r = await (await fetch("/api/v1/system/exit_to_launcher", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    })).json();
    toast(r.message || "正在返回松果原厂桌面...");
  } catch (e) {
    toast("已发送退出指令，正在切回原厂桌面");
  }
}

function playDing() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(880, ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(1320, ctx.currentTime + 0.14);
    gain.gain.setValueAtTime(0.14, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.28);
    osc.connect(gain); gain.connect(ctx.destination);
    osc.start(); osc.stop(ctx.currentTime + 0.28);
  } catch (e) {}
}

async function postApi(path, body, okMsg) {
  try {
    const res = await fetch(path, {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body || {})
    });
    const data = await res.json();
    if (okMsg) toast(okMsg);
    refresh();
    return data;
  } catch (e) {
    toast("网络请求失败");
  }
}

function toggleWake() {
  const act = (curWakeStatus === "listening" || curWakeStatus === "connecting") ? "sleep" : "wake";
  postApi("/api/v1/wake_words/action", {action: act}, act === "wake" ? "正在接通语音..." : "已结束语音对话");
}

function tapAvatar() {
  postApi("/api/v1/sensor/event", {type:"event", event:"touch", data:{pressed:true}, synthesize_audio:false}, "已摸头互动");
}

function setMode(m) {
  postApi("/api/v1/mode", {mode: m, synthesize_audio: false}, "已切换至「" + (MODE_ZH[m] || m) + "」");
}

function draftMuse(text) {
  postApi("/api/v1/interact/text", {text, synthesize_audio: false}, "Muse 已起草，请确认授权");
}

async function realCameraScan() {
  const btn = document.getElementById("scanBtn");
  btn.textContent = "实拍分析中...";
  btn.disabled = true;
  try {
    const data = await postApi("/api/v1/hazard/scan", {synthesize_audio: false});
    const hr = data && data.hazard_result;
    if (data && data.snapshot_url) {
      showCamImage(data.snapshot_url + "?t=" + Date.now(), hr ? `${hr.label_zh} · ${hr.latency_ms}ms` : "实拍完成");
    } else {
      showCamImage("/api/v1/camera/preview?t=" + Date.now(), hr ? hr.label_zh : "实拍完成");
    }
    toast(hr ? `扫描完成：${hr.label_zh}` : "前路实拍完成");
  } finally {
    btn.textContent = "实拍扫描前路";
    btn.disabled = false;
  }
}

function toggleAppLive() {
  const btn = document.getElementById("appLiveBtn");
  if (appLiveOn) {
    appLiveOn = false;
    btn.textContent = "开启实时流 (15fps)";
    btn.className = "";
    showCamImage("/api/v1/snapshots/latest_road.jpg?t=" + Date.now(), "已暂停实时流");
    toast("已停止实时视频流");
  } else {
    appLiveOn = true;
    btn.textContent = "停止实时流 (LIVE)";
    btn.className = "ok";
    showCamImage("/api/v1/camera/stream?fps=15&t=" + Date.now(), "LIVE 15FPS");
    toast("已开启 15fps 高清实景视频流");
  }
}

function toggleAppDash() {
  if (curAppDashOn) {
    postApi("/api/v1/dashcam/stop", {}, "行车记录仪已停止并保存录像").then(() => {
      setTimeout(() => loadMediaGallery(false), 600);
    });
  } else {
    postApi("/api/v1/dashcam/start", {segment_sec: 30, fps: 12}, "行车记录仪循环录影已开启");
  }
}

function escAppHtml(s) {
  return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

async function takeTravelPhoto() {
  const btn = document.getElementById("appSnapPhotoBtn");
  if (btn) { btn.disabled = true; btn.textContent = "旅拍抓拍中..."; }
  try {
    const res = await fetch("/api/v1/journal/photo", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({note: "车主手机一键旅拍"})
    });
    const data = await res.json();
    if (data && data.ok && data.photo) {
      toast(`旅拍成功：${data.photo.filename} (${data.photo.size_kb || 0}KB)`);
      if (data.photo.url && !appLiveOn) {
        showCamImage(data.photo.url + "?t=" + Date.now(), "旅拍留影");
      }
      await loadMediaGallery(false);
    } else {
      toast((data && data.error) || "旅拍失败，请检查松果镜头");
    }
  } catch (e) {
    toast("旅拍请求失败");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "立刻拍一张旅拍"; }
  }
}

async function loadMediaGallery(showNotice) {
  try {
    const data = await (await fetch("/api/v1/media/photos")).json();
    if (!data || !data.ok) return;
    const photos = data.photos || [];
    const clips = data.dashcam_clips || [];
    const dirs = data.storage_dirs || {};
    const pDir = dirs.photos || "/root/starcone/cache/snapshots";
    const dDir = dirs.dashcam || "/root/starcone/cache/dashcam";

    const cntEl = document.getElementById("appMediaCount");
    if (cntEl) cntEl.textContent = `${photos.length} 张照片 · ${clips.length} 段录像`;
    const spEl = document.getElementById("appStoragePath");
    if (spEl) spEl.innerHTML = `照片: ${escAppHtml(pDir)}/<br/>录像: ${escAppHtml(dDir)}/`;

    const grid = document.getElementById("appPhotoGrid");
    if (grid) {
      grid.innerHTML = photos.length ? photos.map(p => {
        const kb = p.size_kb !== undefined ? p.size_kb : Math.round((p.bytes || 0) / 1024);
        const cap = p.category || p.filename || "旅拍";
        const dlUrl = p.download_url || (`/api/v1/media/download/photo/${encodeURIComponent(p.filename || "")}`);
        return `
          <div class="photo-tile">
            <a class="thumb-a" href="${escAppHtml(p.url)}" target="_blank" title="点击查看大图">
              <img src="${escAppHtml(p.url)}" loading="lazy" alt="${escAppHtml(cap)}" />
            </a>
            <div class="photo-meta">
              <div class="photo-cap">${escAppHtml(cap)}</div>
              <div class="photo-sub">${escAppHtml(p.time_str || "--:--")} · ${kb}KB</div>
              <a class="btn-a sm" style="min-height:30px;padding:0 8px;font-size:11.5px;width:100%;" href="${escAppHtml(dlUrl)}" download="${escAppHtml(p.filename || "photo.jpg")}">保存原图</a>
            </div>
          </div>`;
      }).join("") : '<div class="sub" style="grid-column:1/-1;text-align:center;padding:10px 0;">暂无旅拍照片，点击上方「立刻拍一张旅拍」即可留影</div>';
    }

    const dcEl = document.getElementById("appDashClips");
    if (dcEl) {
      dcEl.innerHTML = clips.length ? (`<div class="sub" style="margin-top:2px;">行车录像片段 (${clips.length} 段)</div>` + clips.map(c => {
        const dl = c.download_url || (`/api/v1/dashcam/download/${encodeURIComponent(c.id || "")}`);
        const play = `/api/v1/dashcam/play/${encodeURIComponent(c.id || "")}`;
        const mb = c.size_bytes ? (c.size_bytes / 1024 / 1024).toFixed(2) + "MB" : "";
        return `
          <div class="dash-item">
            <div style="min-width:0;flex:1;">
              <div style="font-size:12.5px;font-weight:600;color:var(--text);">${c.locked ? "🔒 " : ""}${escAppHtml(c.time_str || c.id)}</div>
              <div class="sub mono" style="font-size:11px;">${c.duration_sec || 0}s ${mb ? "· " + mb : ""}</div>
            </div>
            <div class="row" style="gap:6px;">
              <a class="btn-a sm" style="min-height:30px;padding:0 9px;font-size:11.5px;" href="${escAppHtml(play)}" target="_blank">回放</a>
              <a class="btn-a sm ok" style="min-height:30px;padding:0 9px;font-size:11.5px;" href="${escAppHtml(dl)}" download>导出 MP4</a>
            </div>
          </div>`;
      }).join("")) : "";
    }
    if (showNotice) toast(`相册已刷新：${photos.length} 张照片 · ${clips.length} 段录像`);
  } catch (e) {
    if (showNotice) toast("刷新相册失败");
  }
}

function fmtSec(sec) {
  const n = parseFloat(sec);
  if (!Number.isFinite(n) || n <= 0) return "2s";
  return (Math.abs(n - Math.round(n)) < 0.05 ? String(Math.round(n)) : n.toFixed(1)) + "s";
}

function renderPatrolFreqPills(iv) {
  document.querySelectorAll("#patrolFreqSeg button").forEach(b => {
    b.classList.toggle("active", Math.abs(parseFloat(b.dataset.iv) - iv) < 0.05);
  });
}

function setPatrolFreq(sec) {
  const iv = parseFloat(sec);
  if (!Number.isFinite(iv) || iv <= 0) return;
  curPatrolIntervalSec = iv;
  patrolFreqDirty = true;
  renderPatrolFreqPills(iv);
  const ivStr = fmtSec(iv);
  if (curPatrolEnabled) {
    postApi("/api/v1/hazard/patrol", {enabled: true, interval_sec: iv}, `巡检间隔已调至每 ${ivStr}`).finally(() => {
      patrolFreqDirty = false;
    });
  } else {
    document.getElementById("patrolBtn").textContent = `每 ${ivStr} 自动巡检`;
    toast(`巡检频率已设为每 ${ivStr}`);
  }
}

function togglePatrol() {
  const nxt = !curPatrolEnabled;
  const iv = curPatrolIntervalSec || 2.0;
  patrolFreqDirty = false;
  postApi(
    "/api/v1/hazard/patrol",
    {enabled: nxt, interval_sec: iv},
    nxt ? `已开启每 ${fmtSec(iv)} 自动巡检` : "已关闭自动巡检"
  );
}

function showCamImage(url, badge) {
  const img = document.getElementById("camImg");
  img.src = url;
  img.style.display = "block";
  document.getElementById("camEmpty").style.display = "none";
  if (badge) document.getElementById("camBadge").textContent = badge;
}

function setVolume(v) {
  postApi("/api/v1/hardware/volume", {volume: Number(v)}, `板端音量已调至 ${v}%`);
}

function addRem() {
  const inp = document.getElementById("tempRemIn");
  const name = inp.value.trim();
  if (!name) return;
  inp.value = "";
  postApi("/api/v1/reminders", {action:"add_temp", name}, `已记下：${name}`);
}

async function saveHook() {
  const url = document.getElementById("hookUrl").value.trim();
  if (!url) return;
  const platform = document.getElementById("appBotPlat").value;
  const name = document.getElementById("appBotName").value.trim() || `${platform} 机器人`;
  const res = await postApi("/api/v1/mcp/channels", {platform, name, url, tags: "all"}, `已接入 ${name}`);
  if (res && res.ok) {
    document.getElementById("hookUrl").value = "";
    document.getElementById("appBotName").value = "";
  }
}

async function saveAppMcp() {
  const url = document.getElementById("appMcpUrl").value.trim();
  if (!url) return;
  const name = document.getElementById("appMcpName").value.trim() || "云端 MCP";
  const auth_token = document.getElementById("appMcpTok").value.trim();
  toast("正在握手发现 MCP 工具...");
  const res = await postApi("/api/v1/mcp/servers", {name, url, auth_token, bind_intents: "all", auto_discover: true});
  if (res && res.ok) {
    const cnt = res.discovery ? (res.discovery.tools_count || 0) : 0;
    toast(res.discovery && res.discovery.ok ? `已接入 ${name}（发现 ${cnt} 个工具）` : `已保存 ${name}（握手待重试）`);
    document.getElementById("appMcpUrl").value = "";
    document.getElementById("appMcpName").value = "";
    document.getElementById("appMcpTok").value = "";
  }
}

async function copyMuseMsg() {
  if (!lastExecCopyText) return;
  try {
    await navigator.clipboard.writeText(lastExecCopyText);
    toast("已复制文案，切去微信直接粘贴发送");
  } catch (e) {
    toast("请长按上方气泡复制");
  }
}

function renderMuse(muse) {
  const card = document.getElementById("museCard");
  const badge = document.getElementById("museBadge");
  const pendBox = document.getElementById("musePendingBox");
  const execBox = document.getElementById("museExecBox");

  const pending = muse && muse.pending_task;
  const hist = (muse && (muse.completed_tasks || muse.history)) || [];
  const latestExec = hist.length ? hist.find(x => x.status === "executed") : null;
  const ccEl = document.getElementById("cloudCountRow");
  if (ccEl && muse) {
    ccEl.textContent = `已连云端通道：${muse.mcp_connected_count || 0} MCP (${muse.mcp_tools_count || 0} 工具) · ${muse.robot_channels_count || 0} 机器人账号`;
  }

  if (pending) {
    card.className = "card alert-amber";
    badge.textContent = pending.status === "deferred_high_load" ? "高负荷暂缓" : "待你授权";
    pendBox.style.display = "flex";
    document.getElementById("musePendingTxt").textContent =
      `【${pending.title}】${pending.summary || pending.confirm_speech || ""}`;
  } else {
    pendBox.style.display = "none";
  }

  if (latestExec) {
    if (!pending) card.className = "card alert-ok";
    if (!pending) badge.textContent = "已推送至本机";
    execBox.style.display = "flex";
    const p = latestExec.params || {};
    const msgBody = p.content || latestExec.summary || "路上略堵，稍晚到。";
    lastExecCopyText = msgBody;
    document.getElementById("museExecTxt").textContent =
      `【已授权 · ${latestExec.title}】${msgBody}`;
    document.getElementById("appSmsLink").href = `sms:?body=${encodeURIComponent(msgBody)}`;
    const kw = p.cuisine || p.destination || "餐厅";
    document.getElementById("appAmapLink").href = `https://uri.amap.com/search?keyword=${encodeURIComponent(kw)}`;

    if (lastExecTaskId && latestExec.task_id !== lastExecTaskId) {
      playDing();
      toast("收到车端 Muse 新消息，可直接一键发送");
    }
    lastExecTaskId = latestExec.task_id || "";
  } else {
    execBox.style.display = "none";
    if (!pending) {
      card.className = "card";
      badge.textContent = "待命中";
    }
  }
}

async function refresh() {
  if (appRefreshing) return;
  appRefreshing = true;
  try {
    const data = await (await fetch("/api/v1/state")).json();
    const ui = data.ui_state || {};
    const wk = data.wake_words || {};
    const rt = wk.runtime || {};
    const patrol = data.patrol || {};
    const rem = data.reminders || {};

    // 头像与状态
    const skin = ui.active_skin || "tuanzi";
    const tst = ui.tuanzi_state || "idle";
    const mapFile = {idle:"idle",happy:"happy",shy:"shy",moku:"moku",obstacle:"obstacle",drowsy:"drowsy",thinking:"thinking",listening:"happy",speaking:"happy",sleeping:"drowsy"};
    document.getElementById("heroAvatar").src = `/assets/skins/${skin}/${mapFile[tst] || "idle"}.png`;
    document.getElementById("heroName").textContent = `${SKIN_ZH[skin] || skin} · ${STATE_ZH[tst] || tst}`;
    document.getElementById("heroSub").textContent = ui.subtitle_ai || "星果在线待命中";

    const sen = data.sensor || {};
    const hwEl = document.getElementById("heroHwLine");
    if (hwEl) {
      const r = sen.roll_deg !== undefined ? Number(sen.roll_deg).toFixed(1) : "0.0";
      const vb = sen.vbat !== undefined ? Number(sen.vbat).toFixed(2) : "--";
      hwEl.textContent = `原生IMU ${r}° · 电量 ${vb}V · 离线 MobileNetV2`;
    }

    curWakeStatus = rt.wake_status || "standby";
    const dot = document.getElementById("wakeDot");
    const wakeBtn = document.getElementById("wakeBtn");
    if (curWakeStatus === "listening") {
      dot.className = "dot";
      wakeBtn.textContent = `聆听中 (${rt.remaining_sec || 0}s) · 结束`;
    } else if (curWakeStatus === "connecting") {
      dot.className = "dot amber";
      wakeBtn.textContent = "接通语音中...";
    } else {
      dot.className = wk.mode === "tap_talk" ? "dot muted" : "dot";
      wakeBtn.textContent = `唤醒说话（喊「${(wk.words && wk.words[0]) || "团子"}」）`;
    }

    document.getElementById("mokuBtn").textContent = `敲木鱼 · ${ui.moku_count || 0}`;

    // 高危路障卡片
    const hz = ui.active_hazard;
    const hzCard = document.getElementById("hazardCard");
    if (hz) {
      hzCard.style.display = "flex";
      document.getElementById("hazardTitle").textContent = `高危预警 · ${hz.label_zh || hz.hazard}`;
      document.getElementById("hazardDetail").textContent = hz.detail || "前方检测到突发障碍，请立刻提前减速避让！";
    } else {
      hzCard.style.display = "none";
    }

    // 场景模式高亮
    const am = data.active_mode || "demo_booth";
    document.getElementById("modeNameLbl").textContent = MODE_ZH[am] || am;
    document.querySelectorAll("#modeGrid .mode-btn").forEach(b => {
      b.classList.toggle("active", b.dataset.mode === am);
    });

    // 后置巡检与画面
    curPatrolEnabled = Boolean(patrol.enabled);
    const liveIv = parseFloat(patrol.interval_sec);
    if (Number.isFinite(liveIv) && liveIv > 0 && (curPatrolEnabled || !patrolFreqDirty)) {
      curPatrolIntervalSec = liveIv;
      renderPatrolFreqPills(liveIv);
    }
    const ivStr = fmtSec(curPatrolEnabled && Number.isFinite(liveIv) && liveIv > 0 ? liveIv : curPatrolIntervalSec);
    document.getElementById("patrolStat").textContent = curPatrolEnabled
      ? `每 ${ivStr} 自动巡检 (${patrol.scan_count || 0}次)`
      : (patrol.last_summary || `巡检关闭 · 每 ${ivStr}`);
    const pBtn = document.getElementById("patrolBtn");
    pBtn.textContent = curPatrolEnabled ? `关闭巡检 (每 ${ivStr})` : `每 ${ivStr} 自动巡检`;
    pBtn.className = curPatrolEnabled ? "sm ok" : "sm";

    const dc = data.dashcam || {};
    curAppDashOn = Boolean(dc.recording);
    const dBtn = document.getElementById("appDashBtn");
    if (dBtn) {
      dBtn.textContent = curAppDashOn
        ? `● 录影中 ${Math.floor(dc.current_duration_sec || 0)}s · 停止`
        : `行车记录仪 (${dc.clips_count || 0}段)`;
      dBtn.className = curAppDashOn ? "sm ok" : "sm danger";
    }

    const snap = patrol.last_snapshot_url || ui.last_snapshot_url || "";
    const seq = Number(patrol.snapshot_seq || 0);
    if (snap && seq > 0 && seq !== lastSnapSeq) {
      lastSnapSeq = seq;
      if (!appLiveOn) {
        showCamImage(snap + "?seq=" + seq + "&t=" + Date.now(), patrol.last_summary || `实拍 #${seq}`);
      }
    }

    // Muse 手机桥
    renderMuse(data.muse);

    // 声音情绪实时感知
    if (data.voice_emotion) renderAppVoiceEmotion(data.voice_emotion);

    // 下车清单
    const chips = [];
    (rem.permanent_items || []).forEach(it => chips.push(`<span class="chip">${it.name || it}</span>`));
    (rem.temp_items || []).forEach(it => chips.push(`<span class="chip temp">临时: ${it.name}</span>`));
    document.getElementById("remChips").innerHTML = chips.join("") || '<span class="sub">暂无下车物品</span>';
  } catch (e) {} finally {
    appRefreshing = false;
  }
}

async function loadInitMeta() {
  try {
    const v = await (await fetch("/api/v1/hardware/volume")).json();
    if (v.ok) {
      document.getElementById("volSlider").value = v.volume;
      document.getElementById("volTxt").textContent = v.volume + "%";
    }
    const s = await (await fetch("/api/v1/settings")).json();
    if (s.muse_agent && s.muse_agent.webhook_url) {
      document.getElementById("hookUrl").value = s.muse_agent.webhook_url;
    }
    const ci = await (await fetch("/api/v1/camera/info")).json();
    if (ci && ci.ok) {
      if (ci.last_snapshot_url) {
        lastSnapSeq = ci.snapshot_seq || 0;
        showCamImage(ci.last_snapshot_url + "?t=" + Date.now(), ci.last_summary || "最新实拍");
      } else if (ci.camera_available) {
        showCamImage("/api/v1/camera/preview?t=" + Date.now(), "团子后置实景");
      }
    }
  } catch (e) {}
}

const APP_VE_META = {
  angry_stress: {zh: "烦躁路怒", cls: "is-danger"},
  tired_yawn: {zh: "困倦哈欠", cls: "is-amber"},
  happy: {zh: "开心愉悦", cls: "is-ok"},
  sad: {zh: "低落叹气", cls: "is-cool"},
  surprised_alert: {zh: "惊呼预警", cls: "is-danger"},
  confused_question: {zh: "疑惑提问", cls: "is-cool"},
  neutral_ambient: {zh: "平静待机", cls: ""}
};
let appVeBoardBusy = false;
let appVeMicOn = false;
let appVeCtx = null;
let appVeStream = null;
let appVeProc = null;
let appVeGain = null;
let appVeTimer = null;
let appVeInFlight = false;
const APP_VE_CAP = 16000 * 3;
let appVeRing = new Float32Array(APP_VE_CAP);
let appVePos = 0;
let appVeFilled = 0;

function renderAppVoiceEmotion(ve) {
  if (!ve) return;
  const statEl = document.getElementById("appVeModelStat");
  if (statEl) {
    if (ve.engine === "gx10") {
      statEl.textContent = "GX10 WavLM";
      statEl.style.color = "var(--ok)";
    } else if (ve.edge_ready) {
      statEl.textContent = "离线 ONNX 就绪";
      statEl.style.color = "var(--ok)";
    } else {
      statEl.textContent = "端侧模型待就绪";
      statEl.style.color = "var(--amber)";
    }
  }
  const r = ve.last_result;
  if (r && r.emotion) {
    const m = APP_VE_META[r.emotion] || {zh: r.zh_label || r.emotion, cls: ""};
    const conf = r.confidence !== undefined ? `${(Number(r.confidence) * 100).toFixed(0)}%` : "--%";
    const badge = document.getElementById("appVeBadge");
    if (badge) {
      badge.textContent = `${r.zh_label || m.zh} · ${conf}`;
      badge.className = "emo-pill" + (m.cls ? " " + m.cls : "");
    }
    const meta = document.getElementById("appVeMeta");
    if (meta) {
      const ms = r.latency_ms !== undefined ? `${Math.round(Number(r.latency_ms))}ms` : "";
      meta.textContent = ms ? `${ms} · ${r.engine || ve.engine || "edge"}` : (r.engine || ve.engine || "edge");
    }
    const quote = document.getElementById("appVeQuote");
    if (quote && r.reply_text) {
      quote.textContent = `「${r.reply_text}」`;
    }
  }
}

async function runAppEmotionDemo(sample) {
  const m = APP_VE_META[sample];
  toast(`真声测试：${(m && m.zh) || sample}...`);
  const res = await postApi("/api/v1/voice_emotion/demo", {sample, speak: true});
  if (res && res.voice_emotion) renderAppVoiceEmotion(res.voice_emotion);
  else if (res && (res.result || res.last_result)) renderAppVoiceEmotion({last_result: res.result || res.last_result});
}

async function runAppBoardMicEmotion() {
  if (appVeBoardBusy) return;
  appVeBoardBusy = true;
  const btn = document.getElementById("appVeBoardBtn");
  if (btn) { btn.disabled = true; btn.textContent = "松果麦听 3 秒中..."; }
  try {
    const res = await postApi("/api/v1/voice_emotion/mic_scan", {duration_sec: 3.0, speak: true});
    if (res && res.voice_emotion) renderAppVoiceEmotion(res.voice_emotion);
    else if (res && (res.result || res.last_result)) renderAppVoiceEmotion({last_result: res.result || res.last_result});
    const r = res && (res.result || res.last_result || (res.voice_emotion && res.voice_emotion.last_result));
    if (r && (r.zh_label || r.emotion)) {
      toast(`感知到：${r.zh_label || r.emotion}`);
    }
  } finally {
    appVeBoardBusy = false;
    if (btn) { btn.disabled = false; btn.textContent = "松果麦听 3 秒"; }
  }
}

function appDownsample16k(input, srcRate) {
  if (!srcRate || srcRate === 16000) return input;
  const ratio = srcRate / 16000;
  const outLen = Math.max(1, Math.floor(input.length / ratio));
  const out = new Float32Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const pos = i * ratio;
    const idx = Math.floor(pos);
    const frac = pos - idx;
    const s0 = input[idx] || 0;
    const s1 = input[Math.min(idx + 1, input.length - 1)] || 0;
    out[i] = s0 + (s1 - s0) * frac;
  }
  return out;
}

function appEncodeWav16k(samples) {
  const len = samples.length;
  const buf = new ArrayBuffer(44 + len * 2);
  const view = new DataView(buf);
  const putStr = (off, s) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
  putStr(0, "RIFF");
  view.setUint32(4, 36 + len * 2, true);
  putStr(8, "WAVE");
  putStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true);
  view.setUint32(28, 16000 * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  putStr(36, "data");
  view.setUint32(40, len * 2, true);
  let off = 44;
  for (let i = 0; i < len; i++, off += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Uint8Array(buf);
}

function appU8ToB64(bytes) {
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

function stopAppPhoneMicEmotion() {
  appVeMicOn = false;
  appVeInFlight = false;
  if (appVeTimer) { clearInterval(appVeTimer); appVeTimer = null; }
  if (appVeProc) { try { appVeProc.disconnect(); } catch (e) {} appVeProc = null; }
  if (appVeGain) { try { appVeGain.disconnect(); } catch (e) {} appVeGain = null; }
  if (appVeStream) { try { appVeStream.getTracks().forEach(t => t.stop()); } catch (e) {} appVeStream = null; }
  if (appVeCtx) { try { appVeCtx.close(); } catch (e) {} appVeCtx = null; }
  const btn = document.getElementById("appVePhoneBtn");
  if (btn) { btn.textContent = "手机麦监听"; btn.className = ""; }
}

async function toggleAppPhoneMicEmotion() {
  if (appVeMicOn) {
    stopAppPhoneMicEmotion();
    toast("已停止手机麦监听");
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast("HTTP 局域网无法调用手机麦，请点左侧「松果麦听 3 秒」");
    return;
  }
  try {
    appVeStream = await navigator.mediaDevices.getUserMedia({audio: true});
    const AC = window.AudioContext || window.webkitAudioContext;
    appVeCtx = new AC();
    if (appVeCtx.state === "suspended") await appVeCtx.resume();
    const src = appVeCtx.createMediaStreamSource(appVeStream);
    appVeProc = appVeCtx.createScriptProcessor(4096, 1, 1);
    appVeGain = appVeCtx.createGain();
    appVeGain.gain.value = 0;
    appVeRing = new Float32Array(APP_VE_CAP);
    appVePos = 0;
    appVeFilled = 0;

    appVeProc.onaudioprocess = (ev) => {
      if (!appVeMicOn) return;
      const pcm = appDownsample16k(ev.inputBuffer.getChannelData(0), appVeCtx.sampleRate);
      for (let i = 0; i < pcm.length; i++) {
        appVeRing[appVePos] = pcm[i];
        appVePos = (appVePos + 1) % APP_VE_CAP;
        if (appVeFilled < APP_VE_CAP) appVeFilled++;
      }
    };
    src.connect(appVeProc);
    appVeProc.connect(appVeGain);
    appVeGain.connect(appVeCtx.destination);

    appVeMicOn = true;
    const btn = document.getElementById("appVePhoneBtn");
    if (btn) { btn.textContent = "停止监听 (● LIVE)"; btn.className = "ok"; }
    toast("手机麦实时情绪监听已开启");

    appVeTimer = setInterval(async () => {
      if (!appVeMicOn || appVeInFlight || appVeFilled < 19200) return;
      appVeInFlight = true;
      try {
        const out = new Float32Array(appVeFilled);
        if (appVeFilled < APP_VE_CAP) {
          out.set(appVeRing.subarray(0, appVeFilled));
        } else {
          const first = APP_VE_CAP - appVePos;
          out.set(appVeRing.subarray(appVePos), 0);
          out.set(appVeRing.subarray(0, appVePos), first);
        }
        const wavB64 = appU8ToB64(appEncodeWav16k(out));
        const res = await fetch("/api/v1/voice_emotion/analyze", {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({wav_base64: wavB64, speak: true})
        });
        const data = await res.json();
        if (data && data.voice_emotion) renderAppVoiceEmotion(data.voice_emotion);
        else if (data && (data.result || data.last_result)) renderAppVoiceEmotion({last_result: data.result || data.last_result});
      } catch (e) {} finally {
        appVeInFlight = false;
      }
    }, 2200);
  } catch (e) {
    stopAppPhoneMicEmotion();
    toast("手机麦不可用，请改用「松果麦听 3 秒」");
  }
}

loadInitMeta();
loadMediaGallery(false);
refresh();
setInterval(refresh, 800);
</script>
</body>
</html>
"""
