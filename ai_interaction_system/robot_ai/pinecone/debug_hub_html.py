"""星果 StarCone · 旗舰级集成调试与控制中心（/debug & /console，手机单手底部浮岛 + 电脑非对称驾驶舱双适配）."""

DEBUG_HUB_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, viewport-fit=cover" />
<meta name="theme-color" content="#070b14" />
<title>星果 StarCone · 控制中心</title>
<style>
  :root {
    --bg: #070b14;
    --card: rgba(17, 24, 39, 0.72);
    --card-solid: #111827;
    --card-hi: rgba(26, 36, 56, 0.85);
    --line: rgba(255, 255, 255, 0.08);
    --line-hi: rgba(255, 255, 255, 0.16);
    --text: #f3f7ff;
    --text-2: #b8c7de;
    --muted: #7b8fa9;
    --accent: #00d6c6;
    --accent-rgb: 0, 214, 198;
    --skin-rgb: 0, 200, 255;
    --green: #2ee59d;
    --amber: #f7b84b;
    --red: #ff5c5c;
    --r-xl: 22px;
    --r-lg: 16px;
    --r-md: 12px;
    --shadow: 0 18px 48px rgba(0, 0, 0, 0.42);
  }
  * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
  html, body {
    min-height: 100%;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
    font-size: 14px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }
  /* 随皮肤自适应的环境氛围微光背景 */
  body::before {
    content: "";
    position: fixed; inset: 0; z-index: -1; pointer-events: none;
    background:
      radial-gradient(640px 420px at 14% -4%, rgba(var(--skin-rgb), 0.16), transparent 68%),
      radial-gradient(560px 400px at 88% 12%, rgba(0, 140, 255, 0.10), transparent 70%),
      radial-gradient(700px 500px at 50% 100%, rgba(16, 30, 56, 0.65), transparent 75%);
    transition: background 0.5s ease;
  }

  /* 通用图标 */
  svg.ic { width: 16px; height: 16px; stroke: currentColor; fill: none; stroke-width: 1.85; stroke-linecap: round; stroke-linejoin: round; flex-shrink: 0; }
  svg.ic.sm { width: 14px; height: 14px; }
  svg.ic.lg { width: 18px; height: 18px; }

  /* 顶部毛玻璃导航栏 */
  .topbar {
    position: sticky; top: 0; z-index: 40;
    background: rgba(7, 11, 20, 0.78);
    backdrop-filter: blur(18px) saturate(140%);
    -webkit-backdrop-filter: blur(18px) saturate(140%);
    border-bottom: 1px solid var(--line);
  }
  .topbar-in {
    max-width: 1160px; margin: 0 auto; padding: 11px 18px;
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
  }
  .brand { display: flex; align-items: center; gap: 10px; }
  .brand-mark {
    width: 30px; height: 30px; border-radius: 10px;
    background: linear-gradient(135deg, rgba(var(--skin-rgb), 0.95), rgba(0, 128, 255, 0.85));
    display: grid; place-items: center; color: #051018; font-weight: 800; font-size: 14px;
    box-shadow: 0 4px 16px rgba(var(--skin-rgb), 0.35);
    transition: background 0.35s ease, box-shadow 0.35s ease;
  }
  .brand-txt { display: flex; flex-direction: column; line-height: 1.15; }
  .brand-name { font-size: 15px; font-weight: 700; letter-spacing: 0.2px; }
  .brand-sub { font-size: 11px; color: var(--muted); display: flex; align-items: center; gap: 5px; }
  .status-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--green); box-shadow: 0 0 8px var(--green); display: inline-block; }
  .status-dot.off { background: var(--red); box-shadow: none; }

  .top-right { display: flex; align-items: center; gap: 8px; }
  .status-badge {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 11px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: rgba(255,255,255,0.05); border: 1px solid var(--line); color: var(--text-2);
    white-space: nowrap;
  }
  .status-badge.live { background: rgba(46,229,157,0.12); border-color: rgba(46,229,157,0.38); color: #8affce; }
  .status-badge.amber { background: rgba(247,184,75,0.13); border-color: rgba(247,184,75,0.42); color: #ffe09e; }
  .status-badge.warn { background: rgba(255,92,92,0.16); border-color: rgba(255,92,92,0.45); color: #ffb3b3; }
  .pulse { width: 7px; height: 7px; border-radius: 50%; background: currentColor; animation: pulseDot 1.8s infinite; }
  @keyframes pulseDot { 0%,100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.4; transform: scale(0.8); } }

  .top-link {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 6px 11px; border-radius: 10px; font-size: 12px; font-weight: 500;
    color: var(--text-2); text-decoration: none;
    background: rgba(255,255,255,0.045); border: 1px solid var(--line);
    transition: all 0.16s ease;
  }
  .top-link:hover { background: rgba(255,255,255,0.1); color: #fff; border-color: var(--line-hi); }

  /* 紧急路障 / Muse 授权置顶横幅 */
  .banner-wrap { max-width: 1160px; margin: 12px auto 0; padding: 0 18px; display: none; }
  .banner {
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    padding: 12px 16px; border-radius: var(--r-lg); font-size: 13px; font-weight: 600;
    backdrop-filter: blur(12px);
  }
  .banner.hazard { background: linear-gradient(90deg, rgba(255,66,54,0.22), rgba(255,130,40,0.14)); border: 1px solid rgba(255,92,92,0.55); color: #ffdad6; }
  .banner.muse { background: linear-gradient(90deg, rgba(0,214,198,0.18), rgba(0,145,255,0.12)); border: 1px solid rgba(0,214,198,0.48); color: #cffffb; }

  /* 桌面非对称驾驶舱布局：左 368px 实机互动主卡 + 右 1fr 调试工作区 */
  .shell {
    max-width: 1160px; margin: 0 auto; padding: 18px 18px 34px;
    display: grid; grid-template-columns: 368px minmax(0, 1fr); gap: 18px; align-items: start;
  }
  .col-left { position: sticky; top: 72px; display: flex; flex-direction: column; gap: 14px; }
  .col-right { display: flex; flex-direction: column; gap: 14px; }

  /* 卡片质感 */
  .card {
    background: var(--card);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    border: 1px solid var(--line);
    border-radius: var(--r-xl);
    padding: 18px;
    box-shadow: var(--shadow);
    display: flex; flex-direction: column; gap: 15px;
  }
  .card-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .card-title-wrap { display: flex; align-items: center; gap: 9px; }
  .card-ico {
    width: 30px; height: 30px; border-radius: 9px;
    background: rgba(var(--accent-rgb), 0.12); border: 1px solid rgba(var(--accent-rgb), 0.25);
    color: var(--accent); display: grid; place-items: center;
  }
  .card-title { font-size: 15px; font-weight: 700; letter-spacing: 0.1px; }
  .card-meta { font-size: 12px; color: var(--muted); }

  /* 左卡：实时团子头像舞台 */
  .hero-stage {
    position: relative;
    border-radius: var(--r-lg);
    padding: 16px 14px 14px;
    background: radial-gradient(circle at 50% 34%, rgba(var(--skin-rgb), 0.17) 0%, rgba(8, 12, 22, 0.92) 72%);
    border: 1px solid rgba(var(--skin-rgb), 0.26);
    display: flex; flex-direction: column; align-items: center; gap: 10px;
    overflow: hidden;
  }
  .avatar-ring {
    position: relative; width: 132px; height: 132px; border-radius: 50%;
    padding: 4px;
    background: conic-gradient(from 180deg, rgba(var(--skin-rgb), 0.95), rgba(255,255,255,0.18), rgba(var(--skin-rgb), 0.85));
    box-shadow: 0 0 32px rgba(var(--skin-rgb), 0.30);
    cursor: pointer; transition: transform 0.18s cubic-bezier(0.34, 1.56, 0.64, 1);
  }
  .avatar-ring:active { transform: scale(0.94); }
  .avatar-ring.bounce { animation: mokuBounce 0.34s ease; }
  @keyframes mokuBounce { 0% { transform: scale(1); } 40% { transform: scale(0.91) translateY(5px); } 100% { transform: scale(1); } }
  .avatar-inner {
    width: 100%; height: 100%; border-radius: 50%; background: #04070d;
    overflow: hidden; display: grid; place-items: center;
  }
  .avatar-inner img { width: 126%; height: 126%; object-fit: cover; object-position: center 46%; display: block; }
  .hero-state-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; justify-content: center; }
  .hero-name { font-size: 16px; font-weight: 700; }
  .hero-tag {
    font-size: 11px; font-weight: 600; padding: 2px 9px; border-radius: 999px;
    background: rgba(var(--skin-rgb), 0.16); color: rgb(var(--skin-rgb));
    border: 1px solid rgba(var(--skin-rgb), 0.32);
  }
  .hero-sub {
    font-size: 12px; color: var(--text-2); text-align: center;
    background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.06);
    padding: 7px 12px; border-radius: 11px; width: 100%;
    min-height: 36px; display: flex; align-items: center; justify-content: center;
  }

  /* 4 皮肤头像选择条 */
  .skin-strip { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
  .skin-opt {
    display: flex; flex-direction: column; align-items: center; gap: 5px;
    padding: 8px 4px; border-radius: 13px; cursor: pointer;
    background: rgba(255,255,255,0.03); border: 1px solid var(--line);
    color: var(--text-2); font-size: 11px; font-weight: 600;
    transition: all 0.18s ease;
  }
  .skin-opt:hover { background: rgba(255,255,255,0.07); border-color: var(--line-hi); }
  .skin-opt.active {
    background: rgba(var(--skin-rgb), 0.14);
    border-color: rgba(var(--skin-rgb), 0.75);
    color: #fff;
    box-shadow: 0 4px 16px rgba(var(--skin-rgb), 0.18);
  }
  .skin-thumb { width: 38px; height: 38px; border-radius: 50%; overflow: hidden; background: #05080f; border: 1.5px solid rgba(255,255,255,0.14); }
  .skin-thumb img { width: 132%; height: 132%; object-fit: cover; margin: -16% 0 0 -16%; display: block; }

  /* 主按钮 & 精致按钮体系 */
  button {
    appearance: none; font-family: inherit; font-size: 13px; font-weight: 600;
    color: var(--text); background: rgba(255,255,255,0.055);
    border: 1px solid var(--line); border-radius: var(--r-md);
    padding: 9px 13px; min-height: 40px; cursor: pointer;
    display: inline-flex; align-items: center; justify-content: center; gap: 7px;
    transition: all 0.16s ease;
  }
  button:hover { background: rgba(255,255,255,0.10); border-color: var(--line-hi); }
  button:active { transform: scale(0.97); }
  button.btn-hero {
    width: 100%; min-height: 46px; border-radius: 14px; font-size: 14px;
    background: linear-gradient(135deg, #00c9ba, #0088e8);
    border: none; color: #03131b; font-weight: 700;
    box-shadow: 0 8px 24px rgba(0, 180, 210, 0.28);
  }
  button.btn-hero:hover { filter: brightness(1.06); }
  button.btn-hero.listening {
    background: linear-gradient(135deg, #2ee59d, #0db87c);
    box-shadow: 0 8px 24px rgba(46, 229, 157, 0.34);
  }
  button.btn-primary { background: linear-gradient(135deg, #0e86e8, #0066cc); border-color: rgba(95,180,255,0.45); color: #fff; }
  button.btn-gold { background: rgba(247,184,75,0.13); border-color: rgba(247,184,75,0.38); color: #ffe19c; }
  button.btn-gold:hover { background: rgba(247,184,75,0.22); }
  button.btn-ok { background: rgba(46,229,157,0.13); border-color: rgba(46,229,157,0.38); color: #a8ffda; }
  button.btn-danger { background: rgba(255,92,92,0.13); border-color: rgba(255,92,92,0.40); color: #ffc0bd; }
  button.btn-danger:hover { background: rgba(255,92,92,0.22); }
  button.btn-ghost { background: transparent; border-color: var(--line); color: var(--text-2); }
  button.sm { min-height: 32px; padding: 5px 10px; font-size: 12px; border-radius: 9px; }

  /* Apple 风格分段滑槽控件 */
  .seg {
    display: grid; gap: 4px; padding: 4px;
    background: rgba(6, 10, 18, 0.72); border: 1px solid var(--line); border-radius: 13px;
  }
  .seg.c3 { grid-template-columns: repeat(3, 1fr); }
  .seg button {
    min-height: 34px; padding: 6px 8px; border-radius: 9px;
    background: transparent; border: 1px solid transparent; color: var(--muted); font-size: 12px;
  }
  .seg button:hover { color: var(--text); }
  .seg button.active {
    background: rgba(255,255,255,0.11); border-color: rgba(255,255,255,0.14);
    color: #fff; box-shadow: 0 2px 10px rgba(0,0,0,0.28);
  }

  /* 精致滑条（音量 / 倾角） */
  .range-card {
    background: rgba(6, 10, 18, 0.56); border: 1px solid var(--line);
    border-radius: 14px; padding: 11px 13px; display: flex; flex-direction: column; gap: 8px;
  }
  .range-head { display: flex; align-items: center; justify-content: space-between; font-size: 12px; color: var(--text-2); }
  .range-val { font-weight: 700; color: var(--accent); font-variant-numeric: tabular-nums; }
  input[type="range"] {
    -webkit-appearance: none; appearance: none; width: 100%; height: 6px;
    border-radius: 999px; background: rgba(255,255,255,0.12); outline: none; cursor: pointer;
  }
  input[type="range"]::-webkit-slider-thumb {
    -webkit-appearance: none; width: 18px; height: 18px; border-radius: 50%;
    background: #fff; border: 2.5px solid var(--accent);
    box-shadow: 0 2px 10px rgba(0,214,198,0.45); cursor: pointer;
  }

  /* 氛围灯色球 */
  .orb-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .orb-group { display: flex; align-items: center; gap: 10px; }
  .orb {
    width: 30px; height: 30px; min-height: 30px; padding: 0; border-radius: 50%;
    border: 2px solid rgba(255,255,255,0.22); position: relative;
  }
  .orb.orange { background: radial-gradient(circle at 35% 35%, #ffbd70, #ff621f); box-shadow: 0 0 14px rgba(255,110,40,0.45); }
  .orb.blue { background: radial-gradient(circle at 35% 35%, #9bf2ff, #0099ff); box-shadow: 0 0 14px rgba(0,195,255,0.45); }
  .orb.mint { background: radial-gradient(circle at 35% 35%, #a8ffda, #00c482); box-shadow: 0 0 14px rgba(0,220,150,0.42); }
  .orb.off { background: #1a2232; box-shadow: none; color: var(--muted); }

  /* 输入框与标签 */
  .lbl { font-size: 12px; color: var(--muted); margin-bottom: 6px; display: block; font-weight: 500; }
  .row { display: flex; gap: 8px; align-items: center; }
  .g2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .g3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .wrap { display: flex; flex-wrap: wrap; gap: 7px; }

  input[type="text"], input[type="password"], select {
    width: 100%; min-height: 40px; padding: 8px 12px; border-radius: 11px;
    border: 1px solid var(--line); background: rgba(6, 10, 18, 0.72);
    color: var(--text); font-size: 13px; font-family: inherit; outline: none;
    transition: border-color 0.16s ease, box-shadow 0.16s ease;
  }
  input:focus, select:focus { border-color: rgba(var(--accent-rgb), 0.75); box-shadow: 0 0 0 3px rgba(var(--accent-rgb), 0.14); }

  /* 唤醒词胶囊 */
  .chip {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 11px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: rgba(var(--accent-rgb), 0.10); border: 1px solid rgba(var(--accent-rgb), 0.34); color: #e8fffe;
  }
  .chip .py { font-size: 11px; font-weight: 400; color: #8ad8f8; font-family: ui-monospace, monospace; }
  .chip .x {
    width: 16px; height: 16px; border-radius: 50%; display: grid; place-items: center;
    background: rgba(255,255,255,0.08); color: #ffb3ad; text-decoration: none; font-size: 12px; line-height: 1;
  }
  .chip .x:hover { background: rgba(255,92,92,0.35); color: #fff; }
  .quick-chip {
    padding: 4px 10px; min-height: 28px; border-radius: 999px; font-size: 11.5px; font-weight: 500;
    background: rgba(255,255,255,0.04); border: 1px solid var(--line); color: var(--text-2);
  }
  .quick-chip:hover { border-color: var(--accent); color: #fff; }

  /* 场景演练卡片按钮（图标+标题+副标题） */
  .tile {
    display: flex; align-items: center; gap: 10px; text-align: left; justify-content: flex-start;
    padding: 11px 12px; min-height: 54px; border-radius: 13px;
    background: rgba(255,255,255,0.038); border: 1px solid var(--line);
  }
  .tile:hover { background: rgba(255,255,255,0.08); border-color: var(--line-hi); }
  .tile-ico {
    width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center; flex-shrink: 0;
    background: rgba(255,255,255,0.07); color: var(--text);
  }
  .tile.t-red .tile-ico { background: rgba(255,92,92,0.16); color: #ff8a82; }
  .tile.t-amber .tile-ico { background: rgba(247,184,75,0.16); color: #ffd075; }
  .tile.t-cyan .tile-ico { background: rgba(0,214,198,0.15); color: #5ef2e6; }
  .tile.t-green .tile-ico { background: rgba(46,229,157,0.15); color: #67f5bd; }
  .tile-txt { display: flex; flex-direction: column; line-height: 1.25; min-width: 0; }
  .tile-t { font-size: 13px; font-weight: 600; color: var(--text); }
  .tile-s { font-size: 11px; color: var(--muted); font-weight: 400; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  /* 折叠抽屉（高级设置不占主视觉） */
  details.drawer {
    background: rgba(6, 10, 18, 0.52); border: 1px solid var(--line); border-radius: 14px; padding: 11px 13px;
  }
  details.drawer summary {
    list-style: none; cursor: pointer; display: flex; align-items: center; justify-content: space-between;
    font-size: 13px; font-weight: 600; color: var(--text-2);
  }
  details.drawer summary::-webkit-details-marker { display: none; }
  details.drawer[open] summary { margin-bottom: 12px; color: #fff; }

  /* 简洁时间线日志 */
  .timeline {
    background: rgba(6, 10, 18, 0.65); border: 1px solid var(--line); border-radius: 13px;
    padding: 10px 12px; max-height: 175px; overflow-y: auto;
    display: flex; flex-direction: column; gap: 8px; font-size: 12px;
  }
  .tl-item { display: flex; align-items: flex-start; gap: 8px; color: var(--text-2); }
  .tl-time { font-family: ui-monospace, monospace; font-size: 11px; color: var(--muted); flex-shrink: 0; margin-top: 1px; }
  .tl-tag { font-size: 11px; font-weight: 600; color: var(--accent); flex-shrink: 0; }
  .raw-pre {
    display: none; background: #050810; border: 1px solid var(--line); border-radius: 13px;
    padding: 10px 12px; font-family: ui-monospace, monospace; font-size: 11px; color: #9ad2ff;
    max-height: 175px; overflow: auto; white-space: pre-wrap; word-break: break-all;
  }

  /* 悬浮胶囊轻提示 */
  .toast {
    position: fixed; top: 64px; left: 50%; transform: translateX(-50%) translateY(-6px); z-index: 80;
    padding: 8px 16px; border-radius: 999px; font-size: 12.5px; font-weight: 600;
    background: rgba(13, 45, 38, 0.94); border: 1px solid rgba(46,229,157,0.48); color: #c7ffe7;
    backdrop-filter: blur(12px); box-shadow: 0 12px 32px rgba(0,0,0,0.45);
    opacity: 0; pointer-events: none; transition: all 0.2s ease; max-width: 90vw; text-align: center;
  }
  .toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
  .toast.err { background: rgba(66, 18, 22, 0.95); border-color: rgba(255,92,92,0.55); color: #ffc6c2; }

  /* 手机端悬浮玻璃底栏 */
  .dock-wrap {
    display: none; position: fixed; left: 0; right: 0; bottom: 0; z-index: 50;
    padding: 8px 12px calc(10px + env(safe-area-inset-bottom));
    background: linear-gradient(to top, rgba(7,11,20,0.96) 65%, transparent);
    pointer-events: none;
  }
  .dock {
    pointer-events: auto; max-width: 440px; margin: 0 auto;
    background: rgba(17, 25, 41, 0.90); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px);
    border: 1px solid rgba(255,255,255,0.11); border-radius: 20px; padding: 5px;
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px;
    box-shadow: 0 12px 36px rgba(0,0,0,0.55);
  }
  .dock-btn {
    flex-direction: column; gap: 3px; min-height: 48px; padding: 6px 4px;
    border-radius: 15px; background: transparent; border: none; color: var(--muted); font-size: 11px; font-weight: 600;
  }
  .dock-btn.active { background: rgba(var(--accent-rgb), 0.16); color: var(--accent); }

  /* 手机响应式适配 (< 900px) */
  @media (max-width: 900px) {
    .topbar-in { padding: 9px 12px; }
    .brand-sub, .top-link.hide-sm { display: none; }
    .shell {
      grid-template-columns: 1fr;
      padding: 12px 12px calc(86px + env(safe-area-inset-bottom));
      gap: 12px;
    }
    .col-left { position: static; }
    .dock-wrap { display: block; }
    [data-pane] { display: none; }
    [data-pane].mob-on { display: flex; }
    .card { padding: 15px; border-radius: 18px; }
    .avatar-ring { width: 112px; height: 112px; }
  }
</style>
</head>
<body>

<div class="toast" id="toast"></div>

<header class="topbar">
  <div class="topbar-in">
    <div class="brand">
      <div class="brand-mark">星</div>
      <div class="brand-txt">
        <span class="brand-name">星果 StarCone</span>
        <span class="brand-sub"><span class="status-dot" id="connDot"></span><span id="connTxt">松果 CAM 实时在线</span></span>
      </div>
    </div>
    <div class="top-right">
      <span class="status-badge live" id="topWakeBadge"><span class="pulse"></span><span id="topWakeTxt">喊「团子」</span></span>
      <span class="status-badge" id="topLoadBadge">平稳</span>
      <a class="top-link" href="/tuanzi">
        <svg class="ic sm" viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="3"/><circle cx="9" cy="12" r="1.5"/><circle cx="15" cy="12" r="1.5"/></svg>
        大屏
      </a>
      <a class="top-link hide-sm" href="/settings">完整设置</a>
      <a class="top-link hide-sm" href="/journal">手账</a>
    </div>
  </div>
</header>

<div class="banner-wrap" id="bannerWrap"></div>

<div class="shell">
  <!-- 左侧栏（手机端为第 1 页「控屏」）：实时机器人状态 + 皮肤 + 音量 + 氛围灯 + 快捷指令 -->
  <div class="col-left mob-on" data-pane="home">
    <section class="card">
      <div class="hero-stage">
        <div class="avatar-ring" id="avatarRing" title="点我摸头 / 敲木鱼" onclick="onAvatarClick()">
          <div class="avatar-inner">
            <img id="avatarImg" src="/assets/skins/tuanzi/idle.png" alt="星果表情" />
          </div>
        </div>
        <div class="hero-state-row">
          <span class="hero-name" id="heroName">团子</span>
          <span class="hero-tag" id="heroState">待机</span>
          <span class="hero-tag" id="heroMerit" style="display:none;background:rgba(247,184,75,0.16);color:#ffd578;border-color:rgba(247,184,75,0.4);">功德 +0</span>
        </div>
        <div class="hero-sub" id="heroSub">喊「团子」即可唤醒语音，或轻点头像互动</div>
      </div>

      <!-- 主互动区 -->
      <button class="btn-hero" id="heroWakeBtn" onclick="toggleWakeBtn()">
        <svg class="ic lg" viewBox="0 0 24 24"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/></svg>
        <span id="heroWakeLbl">立即手动唤醒语音</span>
      </button>

      <div class="g2">
        <button class="btn-gold" id="btnMoku" onclick="knockMoku()">
          <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8 12h8"/><path d="M12 8v8"/></svg>
          <span id="mokuLbl">敲木鱼</span>
        </button>
        <button onclick="sensor('touch', {pressed:true}, '摸头杀')">
          <svg class="ic" viewBox="0 0 24 24"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/></svg>
          <span>摸头杀</span>
        </button>
      </div>

      <!-- 四皮肤带真实头像缩略图直选 -->
      <div>
        <span class="lbl">形象皮肤（同步松果 2.4 寸屏）</span>
        <div class="skin-strip" id="skinStrip">
          <div class="skin-opt active" data-skin="tuanzi" onclick="setSkin('tuanzi')">
            <div class="skin-thumb"><img src="/assets/skins/tuanzi/idle.png" alt="团子" /></div>
            <span>团子</span>
          </div>
          <div class="skin-opt" data-skin="thanos" onclick="setSkin('thanos')">
            <div class="skin-thumb"><img src="/assets/skins/thanos/idle.png" alt="灭霸" /></div>
            <span>紫金灭霸</span>
          </div>
          <div class="skin-opt" data-skin="naiwa" onclick="setSkin('naiwa')">
            <div class="skin-thumb"><img src="/assets/skins/naiwa/idle.png" alt="奶蛙" /></div>
            <span>抽象奶蛙</span>
          </div>
          <div class="skin-opt" data-skin="taffy" onclick="setSkin('taffy')">
            <div class="skin-thumb"><img src="/assets/skins/taffy/idle.png" alt="塔菲" /></div>
            <span>永雏塔菲</span>
          </div>
        </div>
      </div>

      <!-- 硬件扬声器音量 + 氛围灯色球 -->
      <div class="range-card">
        <div class="range-head">
          <span style="display:inline-flex;align-items:center;gap:6px;">
            <svg class="ic sm" viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>
            松果硬件扬声器音量
          </span>
          <span class="range-val" id="volVal">80%</span>
        </div>
        <input type="range" id="volRange" min="0" max="100" step="5" value="80" oninput="onVolInput(this.value)" onchange="applyVol(this.value)" />
      </div>

      <div class="orb-row">
        <span style="font-size:12px;color:var(--muted);font-weight:500;">车内氛围灯</span>
        <div class="orb-group">
          <button class="orb orange" title="落日橙呼吸灯" onclick="setLight('breathe','落日橙',72)"></button>
          <button class="orb blue" title="冰蓝提神灯" onclick="setLight('solid','冰蓝',82)"></button>
          <button class="orb mint" title="薄荷绿护眼灯" onclick="setLight('breathe','薄荷绿',65)"></button>
          <button class="orb off" title="关闭氛围灯" onclick="setLight('off','#000000',0)">
            <svg class="ic sm" viewBox="0 0 24 24"><path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/></svg>
          </button>
        </div>
      </div>

      <!-- 快捷指令发送框 + 快捷提示词 -->
      <div>
        <div class="row">
          <input type="text" id="cmdInput" placeholder="输入文本指令直接测试副驾..." onkeydown="if(event.key==='Enter')sendCmd()" />
          <button class="btn-primary" onclick="sendCmd()">发送</button>
        </div>
        <div class="wrap" style="margin-top:8px;">
          <button class="quick-chip" onclick="quickText('导航去杭州')">导航去杭州</button>
          <button class="quick-chip" onclick="quickText('我把合同放后备箱了')">后备箱记合同</button>
          <button class="quick-chip" onclick="quickText('帮我给家人发个消息说正在回家')">给家人报平安</button>
          <button class="quick-chip" id="exitMokuQuick" style="display:none;" onclick="doPost('/api/v1/moku/exit',{synthesize_audio:false},'退出木鱼')">退出木鱼</button>
        </div>
      </div>
    </section>
  </div>

  <!-- 右侧工作区（桌面全展示，手机按底部标签分页） -->
  <div class="col-right">

    <!-- 模块 A：语音唤醒词工作台 -->
    <section class="card" data-pane="wake">
      <div class="card-head">
        <div class="card-title-wrap">
          <div class="card-ico">
            <svg class="ic" viewBox="0 0 24 24"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/></svg>
          </div>
          <div>
            <div class="card-title">语音唤醒词</div>
            <div class="card-meta" id="wakeMeta">板端 NPU 离线监听 · 旁人闲聊 0 误触</div>
          </div>
        </div>
        <button class="sm btn-ghost" onclick="setWakePatch({action:'reset_default'})">恢复默认</button>
      </div>

      <div class="g2">
        <div>
          <span class="lbl">触发模式</span>
          <div class="seg c3" id="modeSeg">
            <button data-mode="wake_word" onclick="setWakePatch({mode:'wake_word'})">喊词唤醒</button>
            <button data-mode="tap_talk" onclick="setWakePatch({mode:'tap_talk'})">点按对讲</button>
            <button data-mode="always_on" onclick="setWakePatch({mode:'always_on'})">常开对话</button>
          </div>
        </div>
        <div>
          <span class="lbl">唤醒判定灵敏度</span>
          <div class="seg c3" id="thrSeg">
            <button data-thr="0.2" onclick="setWakePatch({threshold:0.20})">灵敏</button>
            <button data-thr="0.3" onclick="setWakePatch({threshold:0.30})">标准</button>
            <button data-thr="0.45" onclick="setWakePatch({threshold:0.45})">严格</button>
          </div>
        </div>
      </div>

      <div>
        <span class="lbl">当前生效触发词（已自动编译为 NPU 拼音，修改 0.5 秒生效）</span>
        <div class="wrap" id="wakeChips"></div>
      </div>

      <div class="row">
        <input type="text" id="wakeInput" placeholder="自定义添加任意中文词（≥2字，如：灭霸、塔菲、小宝贝）" onkeydown="if(event.key==='Enter')addWake()" />
        <button class="btn-primary" onclick="addWake()">添加</button>
      </div>
    </section>

    <!-- 模块 B：车载核心场景演练 -->
    <section class="card" data-pane="demo">
      <div class="card-head">
        <div class="card-title-wrap">
          <div class="card-ico" style="background:rgba(247,184,75,0.12);border-color:rgba(247,184,75,0.28);color:var(--amber);">
            <svg class="ic" viewBox="0 0 24 24"><path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 0 0 2 12v4c0 .6.4 1 1 1h2"/><circle cx="7" cy="17" r="2"/><circle cx="17" cy="17" r="2"/></svg>
          </div>
          <div>
            <div class="card-title">车载场景演练</div>
            <div class="card-meta">远距路障 · Muse 门控 · 熄火清单 · 驾驶传感</div>
          </div>
        </div>
        <button class="sm btn-ok" onclick="doPost('/api/v1/hazard/clear', {}, '警报已清除')">解除警报</button>
      </div>

      <div>
        <span class="lbl">远距非标路障预警（未收录导航的野外/山区风险）</span>
        <div class="g2">
          <button class="tile t-red" onclick="doPost('/api/v1/hazard/scan', {simulated_hazard:'landslide', synthesize_audio:false}, '山体滑坡预警')">
            <span class="tile-ico"><svg class="ic" viewBox="0 0 24 24"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg></span>
            <span class="tile-txt"><span class="tile-t">山体滑坡预警</span><span class="tile-s">红黄爆闪 · 最高优先级锁定</span></span>
          </button>
          <button class="tile t-amber" onclick="doPost('/api/v1/hazard/scan', {simulated_hazard:'fallen_tree', synthesize_audio:false}, '路面倒树预警')">
            <span class="tile-ico"><svg class="ic" viewBox="0 0 24 24"><path d="M12 22v-7"/><path d="M7 15h10l-3-6h2l-4-6-4 6h2l-3 6Z"/></svg></span>
            <span class="tile-txt"><span class="tile-t">路面倒树预警</span><span class="tile-s">提前减速避让 · 写入手账</span></span>
          </button>
        </div>
      </div>

      <div>
        <span class="lbl">类 Muse 行动助理与驻车协作</span>
        <div class="g2">
          <button class="tile t-cyan" onclick="quickText('帮我给老婆发个消息说前方堵车晚到20分钟')">
            <span class="tile-ico"><svg class="ic" viewBox="0 0 24 24"><path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/></svg></span>
            <span class="tile-txt"><span class="tile-t">Muse 代发消息</span><span class="tile-s">高负荷暂缓 · 挥手免视授权</span></span>
          </button>
          <button class="tile t-cyan" onclick="quickText('帮我在目的地附近订个湘菜馆两人位')">
            <span class="tile-ico"><svg class="ic" viewBox="0 0 24 24"><path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/><path d="M21 15V2v0a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7"/></svg></span>
            <span class="tile-txt"><span class="tile-t">联动 ETA 订餐厅</span><span class="tile-s">订座码自动并入下车清单</span></span>
          </button>
          <button class="tile t-amber" onclick="doPost('/api/v1/parking/engine_off', {trigger:'debug', synthesize_audio:false}, '熄火下车清单')">
            <span class="tile-ico"><svg class="ic" viewBox="0 0 24 24"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg></span>
            <span class="tile-txt"><span class="tile-t">模拟熄火下车</span><span class="tile-s">常带物品 + 临时项 + 待办</span></span>
          </button>
          <button class="tile t-green" onclick="quickText('查一下前面最近的加油站服务区')">
            <span class="tile-ico"><svg class="ic" viewBox="0 0 24 24"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/></svg></span>
            <span class="tile-txt"><span class="tile-t">沿途加油 / 服务区</span><span class="tile-s">高德 Web API 实时检索</span></span>
          </button>
        </div>
      </div>

      <div class="wrap">
        <button class="sm btn-ok" onclick="sensor('wave', {distance_mm:95}, '挥手盲操确认')">挥手授权确认</button>
        <button class="sm btn-danger" onclick="sensor('hard_brake', {accel_x:-0.88, roll:2}, '急刹感知')">模拟急刹车</button>
        <button class="sm" onclick="doPost('/api/v1/drowsy', {synthesize_audio:false}, '防困醒醒')">长途防困醒醒</button>
        <button class="sm" onclick="sensor('rough_bump', {roll:38, shake:true}, '颠簸高负荷')">路面颠簸</button>
      </div>

      <div class="range-card">
        <div class="range-head">
          <span>MPU6050 过弯倾角模拟（≥16° 进入高负荷防打扰）</span>
          <span class="row" style="gap:8px;">
            <span class="range-val" id="rollVal">0°</span>
            <button class="sm btn-ghost" style="min-height:24px;padding:2px 8px;" onclick="sendRoll(0)">归零</button>
          </span>
        </div>
        <input type="range" id="rollRange" min="-35" max="35" value="0" oninput="sendRoll(this.value)" />
      </div>
    </section>

    <!-- 模块 C：快捷配置与事件流 -->
    <section class="card" data-pane="cfg">
      <div class="card-head">
        <div class="card-title-wrap">
          <div class="card-ico" style="background:rgba(90,165,255,0.12);border-color:rgba(90,165,255,0.28);color:#75b9ff;">
            <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09c-.66 0-1.25.4-1.51 1Z"/></svg>
          </div>
          <div>
            <div class="card-title">快捷配置与日志</div>
            <div class="card-meta">模型热切换 · 临时清单 · 实时流水</div>
          </div>
        </div>
        <button class="sm btn-ghost" id="rawBtn" onclick="toggleRaw()">原始 JSON</button>
      </div>

      <div class="g2">
        <div>
          <span class="lbl">优先大模型商</span>
          <select id="providerSel" onchange="saveQuickProvider()"></select>
        </div>
        <div>
          <span class="lbl">随手记下车物品</span>
          <div class="row">
            <input type="text" id="tempItemInput" placeholder="如：后备箱伴手礼" onkeydown="if(event.key==='Enter')addTempItem()" />
            <button class="btn-primary sm" style="min-height:40px;padding:0 14px;" onclick="addTempItem()">记</button>
          </div>
        </div>
      </div>

      <details class="drawer">
        <summary>
          <span>高级通道配置（Muse Webhook / 高德导航 Key）</span>
          <svg class="ic sm" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"/></svg>
        </summary>
        <div class="g2">
          <div>
            <span class="lbl">发消息 Webhook URL（飞书/企微/Bark）</span>
            <input type="text" id="hookInput" placeholder="填入即可现场真推手机" />
          </div>
          <div>
            <span class="lbl">高德地图 Web Key</span>
            <div class="row">
              <input type="password" id="amapInput" placeholder="留空不修改" />
              <button class="btn-primary sm" style="min-height:40px;padding:0 14px;" onclick="saveChannels()">保存</button>
            </div>
          </div>
        </div>
      </details>

      <div>
        <div class="row" style="justify-content:space-between;margin-bottom:7px;">
          <span class="lbl" style="margin:0;">实时调试事件流</span>
          <button class="sm btn-ghost" style="min-height:26px;" onclick="clearLogs()">清空</button>
        </div>
        <div class="timeline" id="timeline">
          <div class="tl-item"><span class="tl-time">--:--</span><span class="tl-tag">系统</span><span>控制中心已连接松果 CAM，等待操作...</span></div>
        </div>
        <pre class="raw-pre" id="rawPre">{}</pre>
      </div>
    </section>

  </div>
</div>

<!-- 手机端悬浮玻璃底部导航 -->
<div class="dock-wrap">
  <nav class="dock">
    <button class="dock-btn active" data-go="home" onclick="switchPane('home')">
      <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><circle cx="9" cy="10" r="1"/><circle cx="15" cy="10" r="1"/><path d="M8.5 14.5c1 1.2 2.2 1.8 3.5 1.8s2.5-.6 3.5-1.8"/></svg>
      <span>控屏</span>
    </button>
    <button class="dock-btn" data-go="wake" onclick="switchPane('wake')">
      <svg class="ic" viewBox="0 0 24 24"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/></svg>
      <span>唤醒</span>
    </button>
    <button class="dock-btn" data-go="demo" onclick="switchPane('demo')">
      <svg class="ic" viewBox="0 0 24 24"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
      <span>演练</span>
    </button>
    <button class="dock-btn" data-go="cfg" onclick="switchPane('cfg')">
      <svg class="ic" viewBox="0 0 24 24"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>
      <span>配置</span>
    </button>
  </nav>
</div>

<script>
const SKIN_META = {
  tuanzi: {name:"团子", rgb:"0, 200, 255"},
  thanos: {name:"紫金灭霸", rgb:"178, 92, 255"},
  naiwa:  {name:"抽象奶蛙", rgb:"255, 204, 0"},
  taffy:  {name:"永雏塔菲", rgb:"255, 114, 184"},
};
const STATE_ZH = {
  idle:"待机", happy:"开心", shy:"害羞", moku:"敲木鱼", obstacle:"高危警报",
  drowsy:"防困醒醒", thinking:"思考中", listening:"聆听中", speaking:"播报中", sleeping:"休眠"
};

let logs = [];
let showRaw = false;
let volDragging = false;
let curSkin = "tuanzi";
let curTuanziState = "idle";
let curWakeStatus = "standby";
let curPendingMuse = null;
let lastAvatarSrc = "";

function toast(msg, isErr=false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = "toast show" + (isErr ? " err" : "");
  clearTimeout(window._t);
  window._t = setTimeout(() => { el.classList.remove("show"); }, 2400);
}

function addLog(tag, msg) {
  const t = new Date().toTimeString().slice(0, 8);
  logs.unshift({t, tag, msg});
  if (logs.length > 16) logs.pop();
  document.getElementById("timeline").innerHTML = logs.map(x =>
    `<div class="tl-item"><span class="tl-time">${x.t}</span><span class="tl-tag">${x.tag}</span><span>${x.msg}</span></div>`
  ).join("");
}

function clearLogs() { logs = []; document.getElementById("timeline").innerHTML = ""; }
function toggleRaw() {
  showRaw = !showRaw;
  document.getElementById("timeline").style.display = showRaw ? "none" : "flex";
  document.getElementById("rawPre").style.display = showRaw ? "block" : "none";
  document.getElementById("rawBtn").textContent = showRaw ? "事件流" : "原始 JSON";
}

function switchPane(name) {
  document.querySelectorAll("[data-pane]").forEach(el => el.classList.toggle("mob-on", el.dataset.pane === name));
  document.querySelectorAll(".dock-btn").forEach(b => b.classList.toggle("active", b.dataset.go === name));
  window.scrollTo({top: 0, behavior: "smooth"});
}
// 保留兼容函数名
window.switchMobTab = switchPane;

async function doPost(path, payload, label="操作") {
  try {
    const res = await fetch(path, {
      method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(payload)
    });
    const data = await res.json();
    const reply = data.ui_state?.subtitle_ai || data.spoken_reply || data.parking_reminder?.speech || (data.ok ? "已执行" : (data.error || "失败"));
    addLog(label, reply);
    toast(data.ok === false ? (data.error || "操作失败") : `${label}成功`, data.ok === false);
    refreshState();
    return data;
  } catch (e) {
    toast("连接异常: " + e.message, true);
  }
}

function setSkin(skin) {
  applySkinTheme(skin);
  doPost("/api/v1/skin", {skin, synthesize_audio:false}, "换肤·" + SKIN_META[skin].name);
}

function applySkinTheme(skin) {
  const m = SKIN_META[skin] || SKIN_META.tuanzi;
  document.documentElement.style.setProperty("--skin-rgb", m.rgb);
  document.querySelectorAll(".skin-opt").forEach(el => el.classList.toggle("active", el.dataset.skin === skin));
}

function knockMoku() {
  const ring = document.getElementById("avatarRing");
  ring.classList.remove("bounce");
  void ring.offsetWidth;
  ring.classList.add("bounce");
  doPost("/api/v1/moku", {synthesize_audio:false}, "敲木鱼");
}

function onAvatarClick() {
  if (curPendingMuse) {
    doPost("/api/v1/muse/approve", {method:"debug_avatar", synthesize_audio:false}, "Muse授权");
  } else if (curTuanziState === "moku") {
    knockMoku();
  } else {
    sensor("touch", {pressed:true}, "摸头杀");
  }
}

function toggleWakeBtn() {
  const act = (curWakeStatus === "listening" || curWakeStatus === "connecting") ? "sleep" : "wake";
  wakeAct(act);
}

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

function sendRoll(v) {
  document.getElementById("rollRange").value = v;
  document.getElementById("rollVal").textContent = v + "°";
  fetch("/api/v1/sensor/event", {
    method: "POST", headers: {"Content-Type":"application/json"},
    body: JSON.stringify({type:"telemetry", data:{roll:Number(v), accel_x:0, accel_y:Number(v)/42, accel_z:1.0, distance_mm:700, vbat:5.0}, synthesize_audio:false})
  }).then(() => refreshState());
}

async function setWakePatch(patch) {
  const data = await doPost("/api/v1/wake_words", patch, "唤醒设置");
  if (data && data.ok) renderWake(data);
}
async function addWake() {
  const el = document.getElementById("wakeInput");
  const word = el.value.trim();
  if (!word) return;
  const data = await doPost("/api/v1/wake_words", {action:"add", word}, "添加唤醒词");
  if (data && data.ok) { el.value = ""; renderWake(data); }
}
async function delWake(word) {
  const data = await doPost("/api/v1/wake_words", {action:"remove", word}, "移除唤醒词");
  if (data && data.ok) renderWake(data);
}
async function wakeAct(action) {
  const data = await doPost("/api/v1/wake_words/action", {action}, action === "wake" ? "语音唤醒" : "结束对话");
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
    off.value = "offline"; off.textContent = "纯离线车载兜底模式";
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
  await doPost("/api/v1/settings", {active_provider: pid}, "切换模型");
}
async function addTempItem() {
  const el = document.getElementById("tempItemInput");
  const name = el.value.trim();
  if (!name) return;
  el.value = "";
  await doPost("/api/v1/reminders", {action:"add_temp", name, location:""}, "下车清单");
}
async function saveChannels() {
  const webhook_url = document.getElementById("hookInput").value.trim();
  const amap_key = document.getElementById("amapInput").value.trim();
  const patch = {muse_agent:{webhook_url}};
  if (amap_key) patch.navigation = {amap_key};
  await doPost("/api/v1/settings", patch, "通道配置");
}

function renderWake(w) {
  if (!w) return;
  const rt = w.runtime || {};
  const words = w.words || ["团子"];
  const mainW = words[0] || "团子";
  curWakeStatus = rt.wake_status || "standby";

  const badge = document.getElementById("topWakeBadge");
  const txt = document.getElementById("topWakeTxt");
  const meta = document.getElementById("wakeMeta");
  const heroBtn = document.getElementById("heroWakeBtn");
  const heroLbl = document.getElementById("heroWakeLbl");

  if (curWakeStatus === "listening") {
    badge.className = "status-badge live";
    txt.textContent = `聆听中 ${rt.remaining_sec || 0}s`;
    meta.textContent = `实时语音在线 · 剩余 ${rt.remaining_sec || 0} 秒（说话自动续期）`;
    heroBtn.classList.add("listening");
    heroLbl.textContent = `正在聆听 (${rt.remaining_sec || 0}s) · 点此结束`;
  } else if (curWakeStatus === "connecting") {
    badge.className = "status-badge amber";
    txt.textContent = "已唤醒 · 接通中";
    meta.textContent = `已听到「${rt.last_triggered_word || mainW}」· 正在连接 MiniCPM-o 5`;
    heroBtn.classList.remove("listening");
    heroLbl.textContent = "正在接通语音 · 点此取消";
  } else if (w.mode === "tap_talk") {
    badge.className = "status-badge";
    txt.textContent = "点按对讲";
    meta.textContent = "硬件静音待机 · 点此按钮说话";
    heroBtn.classList.remove("listening");
    heroLbl.textContent = "点此唤醒语音说话";
  } else if (w.mode === "always_on") {
    badge.className = "status-badge live";
    txt.textContent = "常开对话";
    meta.textContent = "安静车内连续收音中";
    heroBtn.classList.add("listening");
    heroLbl.textContent = "常开对话在线中 · 点此重启";
  } else {
    badge.className = rt.kws_ready ? "status-badge live" : "status-badge amber";
    txt.textContent = rt.kws_ready ? `喊「${mainW}」` : "唤醒启动中";
    meta.textContent = rt.kws_ready ? `NPU 离线监听「${words.slice(0,3).join(" / ")}」· 旁人闲聊 0 误触` : "正在加载板端 NPU 唤醒词引擎...";
    heroBtn.classList.remove("listening");
    heroLbl.textContent = `喊「${mainW}」或点此直接说话`;
  }

  document.querySelectorAll("#modeSeg button").forEach(b => b.classList.toggle("active", b.dataset.mode === w.mode));
  const thr = Number(w.threshold || 0.30);
  document.querySelectorAll("#thrSeg button").forEach(b => b.classList.toggle("active", Math.abs(Number(b.dataset.thr) - thr) < 0.06));

  document.getElementById("wakeChips").innerHTML = (w.compiled || []).map(it => `
    <span class="chip">
      <span>${it.word}</span>
      <span class="py">${it.pinyin || "?"}</span>
      <a class="x" href="javascript:void(0)" onclick="delWake('${it.word}')">×</a>
    </span>
  `).join("");
}

async function refreshState() {
  try {
    const data = await (await fetch("/api/v1/state")).json();
    document.getElementById("connDot").className = "status-dot";
    document.getElementById("connTxt").textContent = "松果 CAM 实时在线";

    const ui = data.ui_state || {};
    curSkin = ui.active_skin || "tuanzi";
    curTuanziState = ui.tuanzi_state || "idle";
    curPendingMuse = ui.pending_muse || null;

    applySkinTheme(curSkin);
    document.getElementById("heroName").textContent = (SKIN_META[curSkin] || SKIN_META.tuanzi).name;
    document.getElementById("heroState").textContent = STATE_ZH[curTuanziState] || curTuanziState;
    if (ui.subtitle_ai) document.getElementById("heroSub").textContent = ui.subtitle_ai;

    // 实时同步头像表情 PNG（找不到某态图时自动回退 idle.png）
    const nextSrc = `/assets/skins/${curSkin}/${curTuanziState}.png`;
    if (nextSrc !== lastAvatarSrc) {
      lastAvatarSrc = nextSrc;
      const img = document.getElementById("avatarImg");
      img.onerror = () => { img.onerror = null; img.src = `/assets/skins/${curSkin}/idle.png`; };
      img.src = nextSrc;
    }

    const mc = Number(ui.moku_count || 0);
    const meritEl = document.getElementById("heroMerit");
    meritEl.style.display = mc > 0 ? "inline-flex" : "none";
    meritEl.textContent = `功德 +${mc}`;
    document.getElementById("mokuLbl").textContent = mc > 0 ? `敲木鱼 (${mc})` : "敲木鱼";
    document.getElementById("exitMokuQuick").style.display = curTuanziState === "moku" ? "inline-flex" : "none";

    const lb = document.getElementById("topLoadBadge");
    lb.textContent = ui.driving_load === "high" ? "高负荷防打扰" : "行驶平稳";
    lb.className = "status-badge" + (ui.driving_load === "high" ? " warn" : "");

    if (data.wake_words) renderWake(data.wake_words);

    const bw = document.getElementById("bannerWrap");
    if (ui.active_hazard) {
      bw.style.display = "block";
      bw.innerHTML = `<div class="banner hazard"><span>高危路障警报：${ui.active_hazard.label_zh || ui.active_hazard.hazard}</span><button class="sm btn-danger" onclick="doPost('/api/v1/hazard/clear',{},'解除警报')">立即解除</button></div>`;
    } else if (ui.pending_muse) {
      const m = ui.pending_muse;
      bw.style.display = "block";
      bw.innerHTML = `<div class="banner muse"><span>Muse 待授权：${m.title}（${m.status === 'awaiting_approval' ? '等待确认' : '高负荷暂缓中'}）</span><div class="row"><button class="sm btn-ok" onclick="doPost('/api/v1/muse/approve',{method:'debug_web',synthesize_audio:false},'Muse授权')">授权执行</button><button class="sm btn-ghost" onclick="doPost('/api/v1/muse/cancel',{synthesize_audio:false},'取消Muse')">取消</button></div></div>`;
    } else {
      bw.style.display = "none";
    }

    if (showRaw) {
      document.getElementById("rawPre").textContent = JSON.stringify({
        skin: curSkin, state: curTuanziState, driving_load: ui.driving_load,
        subtitle_ai: ui.subtitle_ai,
        wake: data.wake_words?.runtime,
        esp32: data.last_esp32_frame,
      }, null, 2);
    }
  } catch (e) {
    document.getElementById("connDot").className = "status-dot off";
    document.getElementById("connTxt").textContent = "连接重连中...";
  }
}

loadSettingsOnce();
refreshState();
setInterval(refreshState, 1400);
</script>
</body>
</html>
"""
