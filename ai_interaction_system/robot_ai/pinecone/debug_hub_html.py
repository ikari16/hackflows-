"""星果 StarCone · 工业级车端调试与伴侣控制台（/debug & /console）
设计语言：哑光黑曜石 + 1px 精密分割线 + 纯白高对比交互焦点 + 等宽遥测数据（Polestar / Linear / Teenage Engineering 风格，零廉价霓虹渐变）。
布局适配：桌面端采用左侧固定导航栏 + 单一聚焦工作区；手机端自动切为底部原生 5 标签栏，单手顺手操作。
"""

DEBUG_HUB_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, viewport-fit=cover" />
<meta name="theme-color" content="#0b0c0e" />
<title>STARCONE · 车端控制台</title>
<style>
  :root {
    --bg: #0b0c0e;
    --sidebar: #0f1115;
    --panel: #14171c;
    --panel-2: #1b1f26;
    --panel-hover: #21262f;
    --line: #232730;
    --line-strong: #343a46;
    --text: #f3f5f8;
    --text-2: #a0a8b8;
    --text-3: #666f80;
    --inv-bg: #f3f5f8;
    --inv-text: #0b0c0e;
    --ok: #22c55e;
    --amber: #e69535;
    --danger: #e5484d;
    --mono: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace;
    --sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
  html, body {
    height: 100%; background: var(--bg); color: var(--text);
    font-family: var(--sans); font-size: 14px; line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }
  svg.ic { width: 16px; height: 16px; stroke: currentColor; fill: none; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; flex-shrink: 0; }
  svg.ic.sm { width: 14px; height: 14px; }

  /* 整体骨架：桌面端左侧 232px 固定边栏 + 右侧纯净主工作区 */
  .app { display: flex; min-height: 100vh; }

  .sidebar {
    width: 232px; flex-shrink: 0;
    background: var(--sidebar); border-right: 1px solid var(--line);
    position: sticky; top: 0; height: 100vh;
    display: flex; flex-direction: column; justify-content: space-between;
    padding: 18px 14px;
  }
  .sb-top { display: flex; flex-direction: column; gap: 20px; }
  .brand { display: flex; align-items: center; justify-content: space-between; padding: 2px 6px; }
  .brand-left { display: flex; align-items: center; gap: 9px; }
  .logo-sq {
    width: 24px; height: 24px; border-radius: 6px;
    background: var(--inv-bg); color: var(--inv-text);
    display: grid; place-items: center; font-weight: 800; font-size: 12px; letter-spacing: -0.5px;
  }
  .brand-word { font-size: 13px; font-weight: 700; letter-spacing: 1.2px; }
  .ver-tag { font-family: var(--mono); font-size: 10px; color: var(--text-3); border: 1px solid var(--line); padding: 1px 5px; border-radius: 4px; }

  .dev-card {
    background: var(--panel); border: 1px solid var(--line); border-radius: 10px;
    padding: 10px 12px; display: flex; flex-direction: column; gap: 6px;
  }
  .dev-row { display: flex; align-items: center; justify-content: space-between; font-size: 12px; }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--ok); display: inline-block; margin-right: 6px; }
  .dot.off { background: var(--danger); }
  .dot.amber { background: var(--amber); }
  .mono { font-family: var(--mono); font-variant-numeric: tabular-nums; }

  .nav { display: flex; flex-direction: column; gap: 2px; }
  .nav-item {
    width: 100%; display: flex; align-items: center; gap: 10px;
    padding: 9px 10px; border-radius: 8px; border: 1px solid transparent;
    background: transparent; color: var(--text-2); font-size: 13px; font-weight: 500;
    cursor: pointer; text-align: left; transition: background 0.14s, color 0.14s;
  }
  .nav-item:hover { background: var(--panel); color: var(--text); }
  .nav-item.active { background: var(--panel-2); color: var(--text); border-color: var(--line); font-weight: 600; }

  .sb-foot {
    border-top: 1px solid var(--line); padding-top: 12px;
    display: flex; flex-direction: column; gap: 6px;
  }
  .ext-link {
    display: flex; align-items: center; justify-content: space-between;
    padding: 7px 10px; border-radius: 7px; text-decoration: none;
    color: var(--text-2); font-size: 12px; transition: background 0.14s, color 0.14s;
  }
  .ext-link:hover { background: var(--panel); color: var(--text); }

  /* 手机顶部极简条（仅小屏显示） */
  .mob-header {
    display: none; position: sticky; top: 0; z-index: 30;
    background: rgba(11, 12, 14, 0.92); backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--line); padding: 10px 14px;
    align-items: center; justify-content: space-between;
  }

  /* 主内容区域 */
  .content { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .topbar {
    position: sticky; top: 0; z-index: 20;
    background: rgba(11, 12, 14, 0.88); backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--line);
    padding: 12px 28px; display: flex; align-items: center; justify-content: space-between; gap: 12px;
  }
  .page-hd { font-size: 15px; font-weight: 600; letter-spacing: 0.1px; }
  .top-telemetry { display: flex; align-items: center; gap: 16px; font-size: 12px; color: var(--text-2); }
  .tm-item { display: inline-flex; align-items: center; gap: 6px; }
  .tm-k { color: var(--text-3); }
  .tm-v { color: var(--text); font-weight: 500; }

  .stage {
    width: 100%; max-width: 960px; margin: 0 auto;
    padding: 24px 28px 40px;
    display: flex; flex-direction: column; gap: 20px;
  }

  /* 全局置顶提示条（高危路障 / Muse 待审批） */
  .alert-bar {
    display: none; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    padding: 12px 16px; border-radius: 10px; font-size: 13px;
  }
  .alert-bar.hazard { display: flex; background: rgba(229,72,77,0.12); border: 1px solid rgba(229,72,77,0.45); color: #ffd4d5; }
  .alert-bar.muse { display: flex; background: rgba(230,149,53,0.11); border: 1px solid rgba(230,149,53,0.42); color: #ffe5c2; }

  /* 页面视图切换 */
  .view { display: none; flex-direction: column; gap: 18px; }
  .view.active { display: flex; }

  /* 基础结构组件：简洁、克制、强秩序 */
  .section {
    background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
    overflow: hidden;
  }
  .sec-hd {
    padding: 13px 16px; border-bottom: 1px solid var(--line);
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
  }
  .sec-title { font-size: 13px; font-weight: 600; color: var(--text); }
  .sec-note { font-size: 12px; color: var(--text-3); }
  .sec-body { padding: 16px; display: flex; flex-direction: column; gap: 14px; }

  /* 设置行（类似 Linear / Apple 系统设置） */
  .set-row {
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
    padding: 13px 16px; border-bottom: 1px solid var(--line);
  }
  .set-row:last-child { border-bottom: none; }
  .set-info { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .set-k { font-size: 13.5px; font-weight: 500; color: var(--text); }
  .set-d { font-size: 12px; color: var(--text-3); }
  .set-ctrl { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }

  /* 指标卡片行（4 等分专业仪表） */
  .kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
  .kpi {
    background: var(--panel); border: 1px solid var(--line); border-radius: 10px;
    padding: 13px 14px; display: flex; flex-direction: column; gap: 6px;
  }
  .kpi-k { font-size: 11.5px; color: var(--text-3); }
  .kpi-v { font-size: 18px; font-weight: 600; letter-spacing: -0.3px; display: flex; align-items: center; gap: 6px; }
  .kpi-s { font-size: 11px; color: var(--text-3); }

  /* 总览：左侧小巧实机画面监视器 + 右侧主控面板 */
  .overview-grid { display: grid; grid-template-columns: 280px minmax(0, 1fr); gap: 16px; align-items: stretch; }
  .monitor {
    background: #050608; border: 1px solid var(--line); border-radius: 12px;
    padding: 16px; display: flex; flex-direction: column; justify-content: space-between; gap: 12px;
  }
  .mon-head { display: flex; align-items: center; justify-content: space-between; font-size: 11px; color: var(--text-3); font-family: var(--mono); }
  .mon-screen {
    width: 100%; aspect-ratio: 4 / 3; border-radius: 8px;
    background: #000; border: 1px solid #1d2129;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    position: relative; overflow: hidden; cursor: pointer;
  }
  .mon-screen img { width: 64%; height: auto; object-fit: contain; transition: transform 0.2s ease; }
  .mon-screen.bounce img { transform: scale(0.92) translateY(5px); }
  .mon-hud {
    position: absolute; left: 0; right: 0; bottom: 0;
    background: rgba(11,12,14,0.88); border-top: 1px solid #1e222a;
    padding: 6px 10px; font-size: 11px; color: var(--text-2);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-align: center;
  }
  .mon-sub { font-size: 12px; color: var(--text-2); line-height: 1.45; min-height: 34px; }

  /* 后置实景相机画幅（支持 USB / Wi-Fi 实拍回传 + 远景 ROI 参考框） */
  .cam-grid { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); gap: 14px; align-items: start; }
  .cam-stage {
    position: relative; width: 100%; aspect-ratio: 4 / 3; border-radius: 10px;
    background: #050608; border: 1px solid var(--line-strong); overflow: hidden;
    display: flex; align-items: center; justify-content: center;
  }
  .cam-stage img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .cam-roi {
    position: absolute; top: 22%; left: 8%; width: 84%; height: 56%;
    border: 1.5px dashed rgba(243,245,248,0.52); border-radius: 6px;
    pointer-events: none; transition: opacity 0.16s;
  }
  .cam-roi::after {
    content: "远景道路 ROI 扫描区"; position: absolute; left: 6px; top: 4px;
    font-size: 10px; font-family: var(--mono); color: rgba(243,245,248,0.78);
    background: rgba(11,12,14,0.68); padding: 1px 6px; border-radius: 4px;
  }
  .cam-roi.off { opacity: 0; }
  .cam-badge-tl, .cam-badge-tr {
    position: absolute; top: 8px; padding: 3px 8px; border-radius: 6px;
    font-family: var(--mono); font-size: 11px; color: var(--text);
    background: rgba(11,12,14,0.78); border: 1px solid var(--line-strong);
    backdrop-filter: blur(6px); pointer-events: none;
  }
  .cam-badge-tl { left: 8px; }
  .cam-badge-tr { right: 8px; }
  .cam-empty { color: var(--text-3); font-size: 12.5px; text-align: center; padding: 16px; }
  .cam-strip { display: flex; gap: 8px; overflow-x: auto; padding-top: 2px; }
  .cam-thumb {
    flex: 0 0 92px; border-radius: 7px; overflow: hidden; cursor: pointer;
    border: 1px solid var(--line); background: #000; text-align: left; padding: 0;
    display: flex; flex-direction: column; min-height: auto;
  }
  .cam-thumb:hover { border-color: var(--inv-bg); }
  .cam-thumb.danger { border-color: var(--danger); }
  .cam-thumb img { width: 92px; height: 62px; object-fit: cover; display: block; }
  .cam-thumb span {
    font-size: 10px; color: var(--text-2); padding: 3px 5px;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; width: 100%;
    background: var(--bg); font-family: var(--mono);
  }
  @media (max-width: 860px) { .cam-grid { grid-template-columns: 1fr; } }

  /* 按钮体系：克制高级（纯白实心为主操作，深灰 1px 描边为次操作） */
  button {
    appearance: none; font-family: inherit; font-size: 13px; font-weight: 500;
    color: var(--text); background: var(--panel-2); border: 1px solid var(--line-strong);
    border-radius: 8px; padding: 8px 13px; min-height: 36px; cursor: pointer;
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    transition: background 0.14s, border-color 0.14s, opacity 0.14s;
  }
  button:hover { background: var(--panel-hover); border-color: #485060; }
  button:active { opacity: 0.85; }
  button.primary { background: var(--inv-bg); color: var(--inv-text); border-color: var(--inv-bg); font-weight: 600; }
  button.primary:hover { background: #ffffff; border-color: #ffffff; }
  button.ok { background: rgba(34,197,94,0.14); color: #86efac; border-color: rgba(34,197,94,0.42); font-weight: 600; }
  button.amber { background: rgba(230,149,53,0.14); color: #fbd38d; border-color: rgba(230,149,53,0.42); font-weight: 600; }
  button.danger { background: rgba(229,72,77,0.14); color: #fca5a5; border-color: rgba(229,72,77,0.42); font-weight: 600; }
  button.ghost { background: transparent; border-color: var(--line); color: var(--text-2); }
  button.ghost:hover { color: var(--text); border-color: var(--line-strong); }
  button.sm { min-height: 30px; padding: 4px 10px; font-size: 12px; border-radius: 6px; }
  .btn-link {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    text-decoration: none; font-family: inherit; font-size: 13px; font-weight: 500;
    color: var(--text); background: var(--panel-2); border: 1px solid var(--line-strong);
    border-radius: 8px; padding: 8px 13px; min-height: 36px; cursor: pointer;
    transition: background 0.14s, border-color 0.14s;
  }
  .btn-link:hover { background: var(--panel-hover); border-color: #485060; }
  .btn-link.ok { background: rgba(34,197,94,0.14); color: #86efac; border-color: rgba(34,197,94,0.42); font-weight: 600; }
  .btn-link.sm { min-height: 30px; padding: 4px 10px; font-size: 12px; border-radius: 6px; }

  /* 旅拍相册网格 */
  .media-path-bar {
    font-family: var(--mono); font-size: 11.5px; color: var(--text-2);
    background: var(--bg); border: 1px solid var(--line); border-radius: 8px;
    padding: 8px 11px; line-height: 1.55; word-break: break-all;
  }
  .dbg-photo-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(175px, 1fr)); gap: 10px;
  }
  .dbg-photo-card {
    background: var(--bg); border: 1px solid var(--line); border-radius: 9px;
    overflow: hidden; display: flex; flex-direction: column;
  }
  .dbg-photo-card a.thumb-wrap { display: block; aspect-ratio: 4 / 3; background: #000; overflow: hidden; }
  .dbg-photo-card img { width: 100%; height: 100%; object-fit: cover; display: block; transition: transform 0.18s; }
  .dbg-photo-card a.thumb-wrap:hover img { transform: scale(1.03); }
  .dbg-photo-body { padding: 8px 9px; display: flex; flex-direction: column; gap: 6px; }
  .dbg-photo-title { font-size: 12px; font-weight: 600; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .dbg-photo-meta { font-family: var(--mono); font-size: 10.5px; color: var(--text-3); }

  /* 分段控制器 */
  .seg {
    display: inline-flex; background: var(--bg); border: 1px solid var(--line);
    border-radius: 8px; padding: 3px; gap: 2px;
  }
  .seg button {
    min-height: 28px; padding: 4px 11px; border: none; background: transparent;
    color: var(--text-3); font-size: 12px; border-radius: 6px;
  }
  .seg button:hover { color: var(--text); }
  .seg button.active { background: var(--inv-bg); color: var(--inv-text); font-weight: 600; }

  /* 皮肤紧凑横向选择项 */
  .skin-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
  .skin-btn {
    padding: 8px 10px; border-radius: 9px; background: var(--bg); border: 1px solid var(--line);
    display: flex; align-items: center; gap: 8px; cursor: pointer; color: var(--text-2);
    font-size: 12.5px; font-weight: 500; transition: all 0.14s;
  }
  .skin-btn:hover { border-color: var(--line-strong); color: var(--text); }
  .skin-btn.active { border-color: var(--inv-bg); background: var(--panel-2); color: var(--text); font-weight: 600; }
  .skin-btn img { width: 26px; height: 26px; border-radius: 50%; object-fit: cover; background: #000; border: 1px solid var(--line); flex-shrink: 0; }

  /* 表单控件 */
  input[type="text"], input[type="password"], select {
    width: 100%; min-height: 36px; padding: 7px 11px; border-radius: 8px;
    border: 1px solid var(--line-strong); background: var(--bg); color: var(--text);
    font-family: inherit; font-size: 13px; outline: none;
  }
  input:focus, select:focus { border-color: var(--inv-bg); }
  input[type="range"] {
    -webkit-appearance: none; appearance: none; width: 100%; height: 4px;
    border-radius: 999px; background: var(--line-strong); outline: none; cursor: pointer;
  }
  input[type="range"]::-webkit-slider-thumb {
    -webkit-appearance: none; width: 16px; height: 16px; border-radius: 50%;
    background: var(--inv-bg); border: 2px solid var(--bg); cursor: pointer;
  }

  .row { display: flex; align-items: center; gap: 8px; }
  .g2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .g3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
  .wrap { display: flex; flex-wrap: wrap; gap: 7px; }
  .lbl { display: block; font-size: 12px; color: var(--text-3); margin-bottom: 6px; }

  /* 唤醒词标签 */
  .tag {
    display: inline-flex; align-items: center; gap: 7px;
    padding: 5px 10px; border-radius: 7px; font-size: 12.5px;
    background: var(--bg); border: 1px solid var(--line-strong); color: var(--text);
  }
  .tag .py { font-family: var(--mono); font-size: 11px; color: var(--text-3); }
  .tag a { color: var(--text-3); text-decoration: none; font-size: 14px; line-height: 1; }
  .tag a:hover { color: var(--danger); }

  /* 声音情绪实时感知组件（哑光工业风） */
  .ve-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: var(--panel-2); border: 1px solid var(--line-strong); color: var(--text);
  }
  .ve-pill.is-danger { background: rgba(229,72,77,0.16); border-color: rgba(229,72,77,0.48); color: #fca5a5; }
  .ve-pill.is-amber { background: rgba(230,149,53,0.16); border-color: rgba(230,149,53,0.48); color: #fbd38d; }
  .ve-pill.is-ok { background: rgba(34,197,94,0.15); border-color: rgba(34,197,94,0.45); color: #86efac; }
  .ve-pill.is-cool { background: rgba(96,165,250,0.14); border-color: rgba(96,165,250,0.42); color: #93c5fd; }
  .ve-quote {
    font-size: 13px; color: var(--text); line-height: 1.5;
    padding: 8px 11px; border-radius: 8px;
    background: var(--panel); border-left: 2px solid var(--line-strong);
  }
  .ve-demo-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 7px; }
  .ve-prob-list { display: flex; flex-direction: column; gap: 6px; }
  .ve-prob-row { display: grid; grid-template-columns: 74px minmax(0, 1fr) 44px; align-items: center; gap: 10px; font-size: 12px; }
  .ve-prob-lbl { color: var(--text-2); white-space: nowrap; }
  .ve-prob-row.top .ve-prob-lbl { color: var(--text); font-weight: 600; }
  .ve-prob-track { height: 6px; border-radius: 999px; background: var(--panel-2); overflow: hidden; border: 1px solid var(--line); }
  .ve-prob-fill { height: 100%; width: 0%; border-radius: 999px; background: #525c6e; transition: width 0.28s ease; }
  .ve-prob-pct { font-family: var(--mono); font-size: 11px; color: var(--text-3); text-align: right; font-variant-numeric: tabular-nums; }
  .ve-prob-row.top .ve-prob-pct { color: var(--text); font-weight: 600; }

  /* 灯光色点（哑光克制） */
  .swatch {
    width: 24px; height: 24px; min-height: 24px; padding: 0; border-radius: 50%;
    border: 1.5px solid rgba(255,255,255,0.22);
  }
  .swatch.s-orange { background: #e87a30; }
  .swatch.s-blue { background: #3b9eff; }
  .swatch.s-mint { background: #34c78e; }
  .swatch.s-off { background: #1c2028; color: var(--text-3); font-size: 11px; }

  /* Muse 手机联调步骤卡 */
  .bridge-box {
    background: var(--bg); border: 1px solid var(--line); border-radius: 10px;
    padding: 13px 14px; display: flex; flex-direction: column; gap: 10px;
  }
  .bridge-title { font-size: 13px; font-weight: 600; display: flex; align-items: center; justify-content: space-between; }
  .bridge-links { display: flex; flex-wrap: wrap; gap: 8px; }
  .bridge-links a {
    display: inline-flex; align-items: center; gap: 6px; text-decoration: none;
    padding: 7px 12px; border-radius: 8px; font-size: 12.5px; font-weight: 500;
    background: var(--panel-2); border: 1px solid var(--line-strong); color: var(--text);
  }
  .bridge-links a:hover { border-color: var(--inv-bg); }

  /* 结构化事件表 */
  .log-table { font-family: var(--mono); font-size: 12px; max-height: 240px; overflow-y: auto; }
  .log-tr {
    display: grid; grid-template-columns: 72px 86px minmax(0, 1fr); gap: 10px;
    padding: 8px 14px; border-bottom: 1px solid var(--line); align-items: baseline;
  }
  .log-tr:last-child { border-bottom: none; }
  .log-t { color: var(--text-3); }
  .log-tag { color: var(--text); font-weight: 600; }
  .log-msg { color: var(--text-2); font-family: var(--sans); word-break: break-word; }
  .raw-pre {
    display: none; padding: 14px; background: #08090c;
    font-family: var(--mono); font-size: 11.5px; color: #a7c5eb;
    max-height: 260px; overflow: auto; white-space: pre-wrap; word-break: break-all;
  }

  /* 轻提示 Toast */
  .toast {
    position: fixed; bottom: 24px; right: 24px; z-index: 90;
    padding: 9px 15px; border-radius: 8px; font-size: 12.5px; font-weight: 500;
    background: var(--inv-bg); color: var(--inv-text);
    box-shadow: 0 10px 30px rgba(0,0,0,0.45);
    opacity: 0; transform: translateY(8px); pointer-events: none; transition: all 0.18s ease;
  }
  .toast.show { opacity: 1; transform: translateY(0); }
  .toast.err { background: var(--danger); color: #fff; }

  /* 手机底部原生标签栏 */
  .mob-nav {
    display: none; position: fixed; left: 0; right: 0; bottom: 0; z-index: 50;
    background: rgba(15, 17, 21, 0.96); backdrop-filter: blur(14px);
    border-top: 1px solid var(--line);
    padding: 6px 6px calc(6px + env(safe-area-inset-bottom));
    grid-template-columns: repeat(5, 1fr); gap: 2px;
  }
  .mob-nav button {
    flex-direction: column; gap: 3px; min-height: 46px; padding: 5px 2px;
    background: transparent; border: none; border-radius: 8px;
    color: var(--text-3); font-size: 10.5px; font-weight: 500;
  }
  .mob-nav button.active { color: var(--text); font-weight: 600; background: var(--panel-2); }

  @media (max-width: 860px) {
    .sidebar, .topbar { display: none; }
    .mob-header { display: flex; }
    .mob-nav { display: grid; }
    .stage { padding: 14px 12px calc(76px + env(safe-area-inset-bottom)); gap: 14px; }
    .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .overview-grid, .g2, .g3 { grid-template-columns: 1fr; }
    .skin-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .set-row { flex-direction: column; align-items: stretch; gap: 10px; }
    .set-ctrl { justify-content: flex-start; flex-wrap: wrap; }
    .toast { right: auto; left: 50%; bottom: calc(74px + env(safe-area-inset-bottom)); transform: translate(-50%, 8px); }
    .toast.show { transform: translate(-50%, 0); }
  }
</style>
</head>
<body>

<div class="toast" id="toast"></div>

<div class="app">
  <!-- 桌面固定左侧栏 -->
  <aside class="sidebar">
    <div class="sb-top">
      <div class="brand">
        <div class="brand-left">
          <div class="logo-sq">SC</div>
          <span class="brand-word">STARCONE</span>
        </div>
        <span class="ver-tag">V2.0</span>
      </div>

      <div class="dev-card">
        <div class="dev-row">
          <span><span class="dot" id="sbDot"></span><strong id="sbConn">在线</strong></span>
          <span class="mono" style="color:var(--text-3);font-size:11px;" id="sbHost">PineCam</span>
        </div>
        <div class="dev-row" style="color:var(--text-2);">
          <span>语音状态</span>
          <span id="sbWake" style="color:var(--text);">喊「团子」</span>
        </div>
      </div>

      <nav class="nav" id="deskNav">
        <button class="nav-item active" data-v="overview" onclick="goView('overview')">
          <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>
          总览控制
        </button>
        <button class="nav-item" data-v="voice" onclick="goView('voice')">
          <svg class="ic" viewBox="0 0 24 24"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/></svg>
          语音与唤醒词
        </button>
        <button class="nav-item" data-v="muse" onclick="goView('muse')">
          <svg class="ic" viewBox="0 0 24 24"><rect x="5" y="2" width="14" height="20" rx="2"/><line x1="12" y1="18" x2="12.01" y2="18"/></svg>
          Muse 手机联动
        </button>
        <button class="nav-item" data-v="vehicle" onclick="goView('vehicle')">
          <svg class="ic" viewBox="0 0 24 24"><path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 0 0 2 12v4c0 .6.4 1 1 1h2"/><circle cx="7" cy="17" r="2"/><circle cx="17" cy="17" r="2"/></svg>
          车载安全演练
        </button>
        <button class="nav-item" data-v="system" onclick="goView('system')">
          <svg class="ic" viewBox="0 0 24 24"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>
          系统与日志
        </button>
      </nav>
    </div>

    <div class="sb-foot">
      <a class="ext-link" href="/app"><span>车主手机伴侣页</span><span class="mono">↗</span></a>
      <a class="ext-link" href="/tuanzi"><span>四皮肤纯享大屏</span><span class="mono">↗</span></a>
      <a class="ext-link" href="/settings"><span>完整配置清单</span><span class="mono">↗</span></a>
      <a class="ext-link" href="/journal"><span>今日出行手账</span><span class="mono">↗</span></a>
    </div>
  </aside>

  <div class="content">
    <!-- 手机顶部栏 -->
    <header class="mob-header">
      <div class="brand-left">
        <div class="logo-sq">SC</div>
        <span class="brand-word">STARCONE</span>
      </div>
      <div class="row" style="gap:7px;">
        <span style="font-size:12px;color:var(--text-2);"><span class="dot" id="mobDot"></span><span id="mobWake">喊「团子」</span></span>
        <a href="/app" style="font-size:12px;color:var(--text);text-decoration:none;border:1px solid var(--line-strong);padding:4px 8px;border-radius:6px;">车主页</a>
        <a href="/tuanzi" style="font-size:12px;color:var(--text);text-decoration:none;border:1px solid var(--line-strong);padding:4px 8px;border-radius:6px;">大屏</a>
        <button class="danger sm" style="min-height:26px;padding:3px 8px;font-size:11.5px;" onclick="exitToLauncher()">退出桌面</button>
      </div>
    </header>

    <!-- 桌面顶栏 -->
    <header class="topbar">
      <div class="page-hd" id="pageTitle">总览控制</div>
      <div class="top-telemetry">
        <span class="tm-item"><span class="tm-k">形象</span><span class="tm-v" id="tmSkin">团子</span></span>
        <span class="tm-item"><span class="tm-k">状态</span><span class="tm-v" id="tmState">待机</span></span>
        <span class="tm-item"><span class="tm-k">负荷</span><span class="tm-v" id="tmLoad">平稳</span></span>
        <span class="tm-item"><span class="tm-k">音量</span><span class="tm-v mono" id="tmVol">80%</span></span>
        <button class="danger sm" style="margin-left:4px;border-color:rgba(229,72,77,0.68);background:rgba(229,72,77,0.22);color:#ffd0d2;" onclick="exitToLauncher()">退出回开机桌面</button>
      </div>
    </header>

    <main class="stage">
      <!-- 动态警报 / Muse 待授权置顶条 -->
      <div class="alert-bar" id="alertBar"></div>

      <!-- ==================== 视图 1：总览控制 ==================== -->
      <div class="view active" id="v-overview">
        <div class="kpi-grid">
          <div class="kpi">
            <span class="kpi-k">语音通道</span>
            <span class="kpi-v" id="kpiWake">喊「团子」</span>
            <span class="kpi-s" id="kpiWakeSub">NPU 离线待机</span>
          </div>
          <div class="kpi">
            <span class="kpi-k">当前形象</span>
            <span class="kpi-v" id="kpiSkin">团子</span>
            <span class="kpi-s" id="kpiState">待机</span>
          </div>
          <div class="kpi">
            <span class="kpi-k">驾驶平稳度</span>
            <span class="kpi-v mono" id="kpiSmooth">100</span>
            <span class="kpi-s" id="kpiLoad">低负荷 · 安全</span>
          </div>
          <div class="kpi">
            <span class="kpi-k">云端 MCP & 机器人</span>
            <span class="kpi-v mono" id="kpiCloud">0 · 0</span>
            <span class="kpi-s" id="kpiCloudSub">点左侧「Muse」接入</span>
          </div>
        </div>

        <div class="overview-grid">
          <!-- 左：实机 2.4 寸屏 + 团子后置实景相机双视窗 -->
          <div style="display:flex;flex-direction:column;gap:12px;">
            <div class="monitor">
              <div class="mon-head">
                <span>PINECAM 2.4" LIVE</span>
                <span id="monStateCode">IDLE</span>
              </div>
              <div class="mon-screen" id="monScreen" title="点击互动（摸头 / 敲木鱼）" onclick="onMonitorTap()">
                <img id="monImg" src="/assets/skins/tuanzi/idle.png" alt="实时表情" />
                <div class="mon-hud" id="monHud">喊「团子」唤醒 · 音量 80%</div>
              </div>
              <div class="mon-sub" id="monSub">系统就绪，等待语音唤醒或指令输入。</div>
            </div>

            <div class="monitor">
              <div class="mon-head">
                <span>REAR CAMERA · 团子实景</span>
                <span id="ovCamLink">Wi-Fi / USB</span>
              </div>
              <div class="cam-stage" style="cursor:pointer;" onclick="goView('vehicle')" title="点击进入大画幅拍照识别与巡检台">
                <span class="cam-badge-tl" id="ovCamMeta">等待抓拍</span>
                <img id="ovCamImg" src="" alt="团子后置实景" style="display:none;" />
                <div class="cam-empty" id="ovCamEmpty">正在连接团子后置镜头...</div>
              </div>
              <div class="row" style="justify-content:space-between;">
                <button class="sm primary" onclick="realCameraScanVeh()">拍照识别</button>
                <button class="sm" id="ovLiveBtn" onclick="toggleLiveFeed()">实时流 15fps</button>
                <button class="sm ghost" onclick="goView('vehicle')">巡检台 →</button>
              </div>
            </div>
          </div>

          <!-- 右：高频操作主面板 -->
          <div class="section">
            <div class="sec-hd">
              <span class="sec-title">实时控制</span>
              <div class="row">
                <button class="sm primary" id="ovWakeBtn" onclick="toggleWakeBtn()">手动唤醒语音</button>
                <button class="sm ghost" onclick="doPost('/api/v1/hazard/clear',{},'解除警报')">清警报</button>
              </div>
            </div>
            <div class="sec-body">
              <div>
                <span class="lbl">一键驾驶场景模式</span>
                <div class="wrap" id="sceneModeRow">
                  <button class="sm" data-smode="highway_guard" onclick="applyMode('highway_guard')">长途护航</button>
                  <button class="sm" data-smode="traffic_relax" onclick="applyMode('traffic_relax')">堵车解压</button>
                  <button class="sm primary" data-smode="demo_booth" onclick="applyMode('demo_booth')">展厅演示</button>
                  <button class="sm" data-smode="night_care" onclick="applyMode('night_care')">夜间护眼</button>
                </div>
              </div>

              <div>
                <span class="lbl">形象切换</span>
                <div class="skin-grid" id="skinGrid">
                  <div class="skin-btn active" data-skin="tuanzi" onclick="setSkin('tuanzi')"><img src="/assets/skins/tuanzi/idle.png" /><span>团子</span></div>
                  <div class="skin-btn" data-skin="thanos" onclick="setSkin('thanos')"><img src="/assets/skins/thanos/idle.png" /><span>紫金灭霸</span></div>
                  <div class="skin-btn" data-skin="naiwa" onclick="setSkin('naiwa')"><img src="/assets/skins/naiwa/idle.png" /><span>抽象奶蛙</span></div>
                  <div class="skin-btn" data-skin="taffy" onclick="setSkin('taffy')"><img src="/assets/skins/taffy/idle.png" /><span>永雏塔菲</span></div>
                </div>
              </div>

              <div>
                <span class="lbl">互动与快捷指令</span>
                <div class="wrap">
                  <button class="amber sm" id="ovMokuBtn" onclick="knockMoku()">敲木鱼</button>
                  <button class="sm ghost" id="ovExitMoku" style="display:none;" onclick="doPost('/api/v1/moku/exit',{synthesize_audio:false},'退出木鱼')">退出木鱼</button>
                  <button class="sm" onclick="sensor('touch',{pressed:true},'摸头互动')">摸头互动</button>
                  <button class="sm" onclick="doPost('/api/v1/drowsy',{synthesize_audio:false},'防困提醒')">防困醒醒</button>
                  <button class="sm" onclick="doPost('/api/v1/parking/engine_off',{trigger:'console',synthesize_audio:false},'熄火下车清单')">熄火下车清单</button>
                  <button class="sm" onclick="quickText('帮我写个待办：到公司后发项目报价')">云端写待办</button>
                  <button class="sm" onclick="quickText('快到家了帮我提前打开家里客厅空调')">车家开空调</button>
                  <button class="sm ok" onclick="jumpToMediaGallery()">旅拍相册 &amp; 导出 →</button>
                  <button class="sm ghost" onclick="goView('muse')">配置云端 MCP →</button>
                </div>
              </div>

              <div class="g2">
                <div>
                  <div class="row" style="justify-content:space-between;margin-bottom:6px;">
                    <span class="lbl" style="margin:0;">板端硬件扬声器音量</span>
                    <span class="mono" style="font-size:12px;" id="volVal">80%</span>
                  </div>
                  <input type="range" id="volRange" min="0" max="100" step="5" value="80" oninput="onVolInput(this.value)" onchange="applyVol(this.value)" />
                </div>
                <div>
                  <span class="lbl">车内氛围灯（ESP32）</span>
                  <div class="row">
                    <button class="swatch s-orange" title="落日橙" onclick="setLight('breathe','落日橙',72)"></button>
                    <button class="swatch s-blue" title="冰蓝提神" onclick="setLight('solid','冰蓝',82)"></button>
                    <button class="swatch s-mint" title="薄荷绿" onclick="setLight('breathe','薄荷绿',65)"></button>
                    <button class="swatch s-off" title="关灯" onclick="setLight('off','#000000',0)">×</button>
                  </div>
                </div>
              </div>

              <div>
                <span class="lbl">指令终端（直接测试对话、导航、记物品与 Muse 代理）</span>
                <div class="row">
                  <input type="text" id="cmdInput" placeholder="输入指令，例如：帮我给老婆发消息说晚到20分钟 / 导航去杭州" onkeydown="if(event.key==='Enter')sendCmd()" />
                  <button class="primary" onclick="sendCmd()">发送</button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ==================== 视图 2：语音与唤醒词 ==================== -->
      <div class="view" id="v-voice">
        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">唤醒引擎与防误触策略</span>
            <div class="row">
              <button class="sm primary" onclick="wakeAct('wake')">立即唤醒</button>
              <button class="sm ghost" onclick="wakeAct('sleep')">结束对话</button>
            </div>
          </div>
          <div class="set-row">
            <div class="set-info">
              <span class="set-k">语音触发模式</span>
              <span class="set-d">展厅或副驾聊天场景推荐使用「喊词唤醒」，由板端 NPU 离线过滤旁人闲聊</span>
            </div>
            <div class="set-ctrl">
              <div class="seg" id="modeSeg">
                <button data-mode="wake_word" onclick="setWakePatch({mode:'wake_word'})">喊词唤醒</button>
                <button data-mode="tap_talk" onclick="setWakePatch({mode:'tap_talk'})">点按对讲</button>
                <button data-mode="always_on" onclick="setWakePatch({mode:'always_on'})">常开对话</button>
              </div>
            </div>
          </div>
          <div class="set-row">
            <div class="set-info">
              <span class="set-k">唤醒词判定阈值</span>
              <span class="set-d">数值越低越容易唤醒，数值越高抗环境干扰越强</span>
            </div>
            <div class="set-ctrl">
              <div class="seg" id="thrSeg">
                <button data-thr="0.2" onclick="setWakePatch({threshold:0.20})">灵敏 0.20</button>
                <button data-thr="0.3" onclick="setWakePatch({threshold:0.30})">标准 0.30</button>
                <button data-thr="0.45" onclick="setWakePatch({threshold:0.45})">严格 0.45</button>
              </div>
            </div>
          </div>
          <div class="set-row">
            <div class="set-info">
              <span class="set-k">对话静默休眠时间</span>
              <span class="set-d">唤醒后若持续有对话会自动续期；无人说话超过此时长自动回归离线待机</span>
            </div>
            <div class="set-ctrl">
              <div class="seg" id="toSeg">
                <button data-to="15" onclick="setWakePatch({session_timeout_sec:15})">15s</button>
                <button data-to="24" onclick="setWakePatch({session_timeout_sec:24})">24s</button>
                <button data-to="45" onclick="setWakePatch({session_timeout_sec:45})">45s</button>
              </div>
            </div>
          </div>
        </div>

        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">自定义触发词列表（默认「团子」· 0.5s 热重载至 NPU）</span>
            <button class="sm ghost" onclick="setWakePatch({action:'reset_default'})">恢复默认</button>
          </div>
          <div class="sec-body">
            <div class="row">
              <input type="text" id="wakeInput" placeholder="输入任意 ≥2 字中文词（支持逗号添加多个，如：灭霸, 塔菲, 小宝贝）" onkeydown="if(event.key==='Enter')addWake()" />
              <button class="primary" onclick="addWake()">添加</button>
            </div>
            <div class="wrap" id="wakeTags"></div>
            <div>
              <span class="lbl">快捷预设</span>
              <div class="wrap" id="wakePresets"></div>
            </div>
          </div>
        </div>

        <!-- 7 类实时声音情绪感知（8.49MB 端侧离线 ONNX + 18 条团子中文语音安抚） -->
        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">声音情绪实时感知（7 类车载情绪 · 端侧 ONNX）</span>
            <span class="sec-note mono" id="veEngineBadge">8.49MB 离线 ONNX</span>
          </div>
          <div class="set-row">
            <div class="set-info">
              <span class="set-k">推理引擎与联动开关</span>
              <span class="set-d" id="veModelSub">MobileNetV2 蒸馏模型 · 断网离线独立运行，支持联动团子表情、木鱼/提神灯与中文回应</span>
            </div>
            <div class="set-ctrl" style="flex-wrap:wrap;">
              <select id="veEngineSel" onchange="saveVoiceEmotionCfg({engine:this.value})" style="width:auto;min-width:154px;min-height:32px;padding:4px 9px;font-size:12px;">
                <option value="edge">8.49MB 离线 ONNX</option>
                <option value="gx10">GX10 WavLM GPU</option>
                <option value="auto">自动协同 (GX10+ONNX)</option>
              </select>
              <button class="sm ok" id="veAutoReactBtn" onclick="toggleVeFlag('auto_react')">自动表情联动：开</button>
              <button class="sm ok" id="veSpeakReplyBtn" onclick="toggleVeFlag('speak_reply')">喇叭语音回应：开</button>
            </div>
          </div>
          <div class="sec-body">
            <div class="bridge-box">
              <div class="bridge-title" style="flex-wrap:wrap;gap:8px;">
                <div class="row" style="flex-wrap:wrap;">
                  <span class="ve-pill" id="veEmoPill">平静待机 · --%</span>
                  <span class="mono" style="font-size:11.5px;color:var(--text-3);" id="veEmoMeta">等待感知 · 端侧离线就绪</span>
                </div>
                <span class="mono" style="font-size:11px;color:var(--text-3);" id="veEmoStateTag">TUANZI: IDLE</span>
              </div>
              <div class="ve-quote" id="veReplyQuote">「等待松果麦克风采集或点击下方真声样本，一键体验团子 7 类情绪安抚。」</div>
            </div>

            <div class="row" style="flex-wrap:wrap;">
              <button class="primary" id="veBoardMicBtn" onclick="runBoardMicEmotion()">松果麦录 3 秒感知</button>
              <button id="veBrowserMicBtn" onclick="toggleBrowserMicEmotion()">电脑/手机麦持续监听</button>
              <span class="mono" style="font-size:11.5px;color:var(--text-3);" id="veMicStatus">就绪 · 支持板端 3s 直录或浏览器 16kHz 实时流</span>
            </div>

            <div>
              <span class="lbl">7 类真声样本一键实测（真实车载录音样本 → 端侧推理 + 团子语音回应）</span>
              <div class="ve-demo-grid">
                <button class="sm ok" onclick="runEmotionDemo('happy')">开心愉悦</button>
                <button class="sm danger" onclick="runEmotionDemo('angry_stress')">烦躁路怒→木鱼</button>
                <button class="sm" onclick="runEmotionDemo('sad')">低落叹气</button>
                <button class="sm amber" onclick="runEmotionDemo('tired_yawn')">困倦哈欠→提神</button>
                <button class="sm danger" onclick="runEmotionDemo('surprised_alert')">惊呼预警</button>
                <button class="sm" onclick="runEmotionDemo('confused_question')">疑惑提问</button>
                <button class="sm ghost" onclick="runEmotionDemo('neutral_ambient')">平静待机</button>
              </div>
            </div>

            <div>
              <span class="lbl">7 类情绪实时概率分布</span>
              <div class="ve-prob-list" id="veProbBars">
                <div class="ve-prob-row" id="veRow_angry_stress"><span class="ve-prob-lbl">烦躁路怒</span><div class="ve-prob-track"><div class="ve-prob-fill" id="veBar_angry_stress"></div></div><span class="ve-prob-pct" id="vePct_angry_stress">0.0%</span></div>
                <div class="ve-prob-row" id="veRow_tired_yawn"><span class="ve-prob-lbl">困倦哈欠</span><div class="ve-prob-track"><div class="ve-prob-fill" id="veBar_tired_yawn"></div></div><span class="ve-prob-pct" id="vePct_tired_yawn">0.0%</span></div>
                <div class="ve-prob-row" id="veRow_happy"><span class="ve-prob-lbl">开心愉悦</span><div class="ve-prob-track"><div class="ve-prob-fill" id="veBar_happy"></div></div><span class="ve-prob-pct" id="vePct_happy">0.0%</span></div>
                <div class="ve-prob-row" id="veRow_sad"><span class="ve-prob-lbl">低落叹气</span><div class="ve-prob-track"><div class="ve-prob-fill" id="veBar_sad"></div></div><span class="ve-prob-pct" id="vePct_sad">0.0%</span></div>
                <div class="ve-prob-row" id="veRow_surprised_alert"><span class="ve-prob-lbl">惊呼预警</span><div class="ve-prob-track"><div class="ve-prob-fill" id="veBar_surprised_alert"></div></div><span class="ve-prob-pct" id="vePct_surprised_alert">0.0%</span></div>
                <div class="ve-prob-row" id="veRow_confused_question"><span class="ve-prob-lbl">疑惑提问</span><div class="ve-prob-track"><div class="ve-prob-fill" id="veBar_confused_question"></div></div><span class="ve-prob-pct" id="vePct_confused_question">0.0%</span></div>
                <div class="ve-prob-row" id="veRow_neutral_ambient"><span class="ve-prob-lbl">平静待机</span><div class="ve-prob-track"><div class="ve-prob-fill" id="veBar_neutral_ambient"></div></div><span class="ve-prob-pct" id="vePct_neutral_ambient">0.0%</span></div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ==================== 视图 3：云端 MCP 与机器人账号联动桥 ==================== -->
      <div class="view" id="v-muse">
        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">Muse 云端行动中枢（驾驶负荷门控 → 云端 MCP / 机器人账号真实执行）</span>
            <span class="sec-note" id="museStateTxt">无待办事务</span>
          </div>
          <div class="sec-body">
            <div class="wrap">
              <button class="sm" onclick="quickText('帮我给老婆发个消息说前方堵车晚到20分钟')">报平安 · 家人消息</button>
              <button class="sm" onclick="quickText('帮我写个待办：明天上午9点给客户发项目报价')">写云端日程/待办</button>
              <button class="sm" onclick="quickText('快到家了帮我提前打开家里客厅空调')">车家互联 · 开空调</button>
              <button class="sm" onclick="quickText('查一下杭州今天实时天气')">查实时行车天气</button>
              <button class="sm" onclick="quickText('10秒后提醒我前方进服务区休息')">测试 10s 定时提醒</button>
              <button class="sm" onclick="quickText('帮我在目的地附近订个湘菜馆两人位')">联动 ETA 订餐厅</button>
            </div>
            <div class="row" style="flex-wrap:wrap;">
              <button class="ok" onclick="doPost('/api/v1/muse/approve',{method:'console_approve',synthesize_audio:false},'Muse授权')">授权并执行云端通道</button>
              <button class="ghost" onclick="sensor('wave',{distance_mm:95},'挥手盲操授权')">模拟 VL53L0X 挥手授权</button>
              <button class="ghost" onclick="doPost('/api/v1/muse/cancel',{synthesize_audio:false},'取消Muse')">取消当前任务</button>
            </div>

            <!-- 手机直达 + 最新真实回执 -->
            <div class="bridge-box">
              <div class="bridge-title">
                <span>实时云端回执 & 手机直达入口</span>
                <span class="mono" style="font-size:11px;color:var(--text-3);" id="bridgeBadge">待命中</span>
              </div>
              <div style="font-size:12.5px;color:var(--text-2);" id="bridgeDesc">
                接入下方任意标准 MCP Server 或机器人账号后，挥手授权将直接执行真实云端调用并推送至手机/群聊/智能家居。
              </div>
              <div class="bridge-links" id="bridgeLinks">
                <a id="lnkSms" href="sms:?body=%E5%89%8D%E6%96%B9%E5%A0%B5%E8%BD%A6%E7%95%A5%E6%99%9A20%E5%88%86%E9%92%9F%E5%88%B0%EF%BC%8C%E6%94%BE%E5%BF%83%E3%80%82">拉起手机发短信</a>
                <a id="lnkAmap" href="https://uri.amap.com/search?keyword=%E6%B9%98%E8%8F%9C%E9%A6%86" target="_blank">拉起高德地图</a>
                <a id="lnkFood" href="https://h5.waimai.meituan.com/waimai/mindex/home" target="_blank">拉起美团自提</a>
              </div>
            </div>
          </div>
        </div>

        <!-- 云端标准 MCP Server 生态接入（Streamable HTTP + 动态 tools/list） -->
        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">云端无线 MCP Server 接入（通用扩展至千款互联网 App）</span>
            <span class="sec-note mono" id="mcpCountBadge">0 服务 · 0 工具</span>
          </div>
          <div class="sec-body">
            <div>
              <span class="lbl">一键填入主流 MCP 生态模板</span>
              <div class="wrap" id="mcpPresetBtns"></div>
            </div>
            <div class="g2">
              <div>
                <span class="lbl">MCP 服务名称</span>
                <input type="text" id="mcpNameIn" placeholder="例如：高德地图 MCP / 飞书日历 MCP / Zapier MCP" />
              </div>
              <div>
                <span class="lbl">标准 MCP HTTP Endpoint URL</span>
                <input type="text" id="mcpUrlIn" placeholder="https://mcp.amap.com/mcp?key=你的Key 或 http://IP:8900/mcp" />
              </div>
              <div>
                <span class="lbl">Bearer Token / API Secret（可选）</span>
                <input type="password" id="mcpTokIn" placeholder="无需 Token 可留空" />
              </div>
              <div>
                <span class="lbl">自动路由适用场景</span>
                <select id="mcpBindSel">
                  <option value="all">全部场景自动匹配（推荐）</option>
                  <option value="navigate_or_poi,book_restaurant">导航 / 沿途餐厅 / 天气</option>
                  <option value="create_todo_or_event,send_message">日程待办 / 文档 / 发消息</option>
                  <option value="smart_home_action">车家互联 / 智能家居</option>
                  <option value="order_delivery">顺路自提 / 外卖自动化</option>
                </select>
              </div>
            </div>
            <div class="row">
              <button class="primary" onclick="addMcpServer()">接入并自动发现工具 (tools/list)</button>
              <button class="ghost sm" onclick="loadMcpHub()">刷新列表</button>
            </div>
            <div id="mcpServerList" style="display:flex;flex-direction:column;gap:9px;"></div>
          </div>
        </div>

        <!-- 多平台真实机器人账号接入（10大互联网平台原生协议） -->
        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">多平台机器人账号接入（飞书 / 企微 / 钉钉 / 微信直推 / Bark / Telegram / 车家互联）</span>
            <span class="sec-note mono" id="botCountBadge">0 个账号</span>
          </div>
          <div class="sec-body">
            <div class="g2">
              <div>
                <span class="lbl">平台类型</span>
                <select id="botPlatSel" onchange="onBotPlatChange()">
                  <option value="feishu_app" selected>飞书官方应用机器人（App ID + Secret · 自动续期永不过期）</option>
                  <option value="feishu_user">飞书个人账号直发（本人头像，需 User Token + ID）</option>
                  <option value="feishu">飞书群机器人（自定义 Webhook，支持加签）</option>
                  <option value="wecom">企业微信群机器人（Markdown）</option>
                  <option value="dingtalk">钉钉群机器人（支持加签）</option>
                  <option value="serverchan">Server酱（合规直推个人微信）</option>
                  <option value="pushplus">PushPlus（直推微信/家庭群）</option>
                  <option value="bark">Bark（iPhone 锁屏极速弹窗）</option>
                  <option value="telegram">Telegram Bot 账号</option>
                  <option value="discord">Discord Webhook</option>
                  <option value="home_assistant">Home Assistant（车家互联控家电）</option>
                  <option value="generic">Zapier / n8n / Make / IFTTT 通用 Webhook</option>
                </select>
              </div>
              <div>
                <span class="lbl">账号备注名</span>
                <input type="text" id="botNameIn" placeholder="如：家庭飞书群 / 我的微信直推 / 家里客厅空调" />
              </div>
              <div>
                <span class="lbl" id="botUrlLbl">Webhook URL / Bot Token</span>
                <input type="text" id="botUrlIn" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/xxxx" />
              </div>
              <div>
                <span class="lbl">自动分发标签</span>
                <select id="botTagSel">
                  <option value="all">全部通知均推送</option>
                  <option value="family">仅家人/报平安/订餐 (family)</option>
                  <option value="work">仅工作群/日程待办 (work)</option>
                  <option value="home">仅车家互联指令 (home)</option>
                  <option value="self">仅个人提醒/自提码 (self)</option>
                </select>
              </div>
              <div>
                <span class="lbl" id="botSecretLbl">加签 Secret / Bearer Token（可选）</span>
                <input type="password" id="botSecretIn" placeholder="未开启加签可留空" />
              </div>
              <div>
                <span class="lbl" id="botExtraLbl">扩展参数（Telegram ChatID / PushPlus 群组码，可选）</span>
                <input type="text" id="botExtraIn" placeholder="飞书/企微/Bark 可留空" />
              </div>
            </div>
            <div class="row">
              <button class="primary" onclick="addRobotChannel()">保存机器人账号</button>
              <button class="ghost sm" onclick="loadMcpHub()">刷新</button>
            </div>
            <div id="botChannelList" style="display:flex;flex-direction:column;gap:8px;"></div>
          </div>
        </div>

        <!-- 高德导航 Key + 兼容旧版 Webhook -->
        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">高德地图 Web 服务 Key & 实时云端执行日志</span>
            <button class="sm primary" onclick="saveChannels()">保存高德 Key</button>
          </div>
          <div class="sec-body">
            <div class="g2">
              <div>
                <span class="lbl">高德地图 Web 服务 Key（解锁真实路线与沿途加油站）</span>
                <input type="password" id="amapInput" placeholder="留空则使用内置路网兜底" />
              </div>
              <div>
                <span class="lbl">兼容快捷单通道 Webhook（可选）</span>
                <input type="text" id="hookInput" placeholder="可直接使用上方多平台机器人账号替代" />
              </div>
            </div>
            <div class="log-table" id="mcpLogTable" style="border:1px solid var(--line);border-radius:8px;max-height:160px;"></div>
          </div>
        </div>
      </div>

      <!-- ==================== 视图 4：车载安全演练与实景巡检 ==================== -->
      <div class="view" id="v-vehicle">
        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">团子后置相机实景 · 拍照识别与自动巡检台（Wi-Fi / USB 直收画面）</span>
            <span class="sec-note mono" id="vehPatrolBadge">巡检关闭</span>
          </div>
          <div class="sec-body">
            <div class="cam-grid">
              <div>
                <div class="cam-stage">
                  <img id="vehCamImg" src="" alt="团子后置实拍画面" style="display:none;" />
                  <div class="cam-roi" id="vehCamRoi"></div>
                  <span class="cam-badge-tl" id="vehCamLinkBadge">LINK: 检测中</span>
                  <span class="cam-badge-tr" id="vehCamSeqBadge">SEQ #0</span>
                  <div class="cam-empty" id="vehCamEmpty">正在接收团子后置相机画面，或点击右侧「拍照识别」即刻抓拍</div>
                </div>
              </div>

              <div style="display:flex;flex-direction:column;gap:10px;">
                <div class="g2">
                  <button class="primary" id="vehRealScanBtn" onclick="realCameraScanVeh()">拍照并识别路障</button>
                  <button id="vehPatrolBtn" onclick="togglePatrolVeh()">开启自动巡检 (每 2s)</button>
                  <button id="vehLiveBtn" onclick="toggleLiveFeed()">开启高清实时流 (15fps)</button>
                  <button class="ghost" onclick="refreshCamPreviewVeh()">手动拍一帧</button>
                </div>
                <div class="row" style="flex-wrap:wrap;justify-content:space-between;">
                  <div class="row" style="gap:6px;flex-wrap:wrap;">
                    <span class="mono" style="font-size:11.5px;color:var(--text-3);">巡检间隔</span>
                    <select id="patrolIntervalSel" onchange="onPatrolIntervalChange(this.value)" style="width:auto;min-width:136px;min-height:30px;padding:3px 9px;font-size:12px;">
                      <option value="1">1s（极速）</option>
                      <option value="1.5">1.5s（高频）</option>
                      <option value="2" selected>2s（推荐）</option>
                      <option value="3">3s（均衡）</option>
                      <option value="5">5s（省电）</option>
                    </select>
                  </div>
                  <div class="row" style="gap:6px;">
                    <button class="sm ghost" id="vehRoiBtn" onclick="toggleRoiOverlay()">隐藏 ROI 框</button>
                    <button class="sm ok" onclick="doPost('/api/v1/hazard/clear',{},'解除路障警报')">解除警报</button>
                  </div>
                </div>

                <div class="bridge-box" style="gap:6px;">
                  <div class="bridge-title">
                    <span>远距路障识别引擎（单机离线优先）</span>
                    <span class="mono" style="font-size:11px;color:var(--ok);" id="vehEdgeBadge">MobileNetV2</span>
                  </div>
                  <select id="vehHazardModeSel" onchange="saveHazardEngineMode(this.value)">
                    <option value="local_first">松果本机离线优先（MobileNetV2 · ~300ms）</option>
                    <option value="local_only">纯本机离线模式（断网/无超算）</option>
                    <option value="hybrid">双引擎协同（本机快筛 + 云端复核）</option>
                    <option value="vlm_first">联网 VLM 大模型优先（GX10 / 云端）</option>
                  </select>
                  <div class="mono" style="font-size:11px;color:var(--text-3);" id="vehEdgeStats">加载模型状态中...</div>
                </div>

                <div class="bridge-box" style="gap:6px;">
                  <div class="bridge-title">
                    <span>最新视觉识别结论</span>
                    <span class="mono" style="font-size:11px;color:var(--text-3);" id="vehCamTime">--:--:--</span>
                  </div>
                  <div style="font-size:12.5px;color:var(--text-2);line-height:1.5;" id="vehCamMeta">
                    已就绪：点击「拍照并识别路障」或开启「自动巡检」，团子后置镜头拍到的画面会通过当前 Wi-Fi 或 USB 通道实时回传到左侧画幅。
                  </div>
                </div>

                <div class="bridge-box" style="gap:7px;">
                  <div class="bridge-title">
                    <span>团子相机直连通道（Wi-Fi / USB 均可直收画面）</span>
                    <span class="mono" style="font-size:11px;color:var(--ok);" id="camConnMode">本机直采</span>
                  </div>
                  <div class="mono" style="font-size:11px;color:var(--text-3);line-height:1.6;" id="camNetLinks">
                    USB 直连：http://10.33.59.1:8090/debug · Wi-Fi：检测中...
                  </div>
                  <div class="row">
                    <input type="text" id="remoteCamIn" placeholder="跨机拉流（可选）：填 10.33.59.1:8090 或松果 Wi-Fi IP，留空用本机镜头" />
                    <button class="sm" onclick="saveRemoteCam()">切换源</button>
                  </div>
                </div>
              </div>
            </div>

            <div>
              <span class="lbl">最近实拍与巡检帧（点击可回看）</span>
              <div class="cam-strip" id="vehCamStrip">
                <span style="font-size:12px;color:var(--text-3);">暂无历史抓拍帧</span>
              </div>
            </div>
          </div>
        </div>

        <!-- 车载行车记录仪（与 15fps 实时流共享后置镜头，循环录影 + 碰撞/路障自动锁存） -->
        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">车载行车记录仪（循环录影 · 急刹/碰撞/路障自动锁存 · 在线回放与 MP4 导出）</span>
            <span class="sec-note mono" id="dashBadge">待机 · 0 段</span>
          </div>
          <div class="sec-body">
            <div class="row" style="flex-wrap:wrap;">
              <button class="danger" id="dashRecBtn" onclick="toggleDashcam()">开始循环录影 (12fps)</button>
              <button class="amber" onclick="lockDashcamCurrent()">紧急锁定当前段</button>
              <select id="dashSegSel" style="width:auto;min-width:120px;">
                <option value="15">15 秒/段（演示快切）</option>
                <option value="30" selected>30 秒/段（推荐）</option>
                <option value="60">60 秒/段（长途）</option>
              </select>
              <button class="sm ghost" onclick="stopReplayMode()" id="dashStopPlayBtn" style="display:none;">退出回放</button>
              <span class="mono" style="font-size:12px;color:var(--text-3);margin-left:auto;" id="dashStorageLbl">已用 0.00 MB</span>
            </div>

            <!-- 在线回放画幅（点击任意片段即可在本页零卡顿播放） -->
            <div id="dashReplayBox" style="display:none;flex-direction:column;gap:8px;background:var(--bg);border:1px solid var(--line-strong);border-radius:10px;padding:10px;">
              <div class="row" style="justify-content:space-between;">
                <span class="mono" style="font-size:12px;color:var(--text);" id="dashReplayTitle">录像回放中</span>
                <button class="sm ghost" onclick="stopReplayMode()">关闭回放</button>
              </div>
              <img id="dashReplayImg" src="" alt="行车记录仪回放" style="width:100%;max-width:560px;aspect-ratio:4/3;object-fit:cover;border-radius:8px;background:#000;border:1px solid var(--line);" />
            </div>

            <div class="media-path-bar" id="dashDirHint" style="padding:6px 10px;font-size:11px;">
              录像保存目录：<span class="mono">/root/starcone/cache/dashcam/</span>（支持下方单段「导出 MP4」或「旅拍相册导出中心」一键打包 ZIP）
            </div>

            <div id="dashClipsList" style="display:flex;flex-direction:column;gap:8px;">
              <div style="font-size:12.5px;color:var(--text-3);">暂无录像片段 —— 点击「开始循环录影」即可与 15fps 实时流同时录像，急刹/声振碰撞/路障预警自动永久锁定防覆盖。</div>
            </div>
          </div>
        </div>

        <!-- 旅拍相册 & 行车录像导出中心 -->
        <div class="section" id="dbgMediaSection">
          <div class="sec-hd">
            <span class="sec-title">旅拍相册 &amp; 行车录像导出中心（查看原图 · 单张下载 · 全量 ZIP 打包）</span>
            <span class="sec-note mono" id="dbgMediaBadge">0 张照片 · 0 段录像</span>
          </div>
          <div class="sec-body">
            <div class="media-path-bar" id="dbgStorageDirs">
              照片存储目录：/root/starcone/cache/snapshots/ &nbsp;|&nbsp; 录像存储目录：/root/starcone/cache/dashcam/
            </div>
            <div class="row" style="flex-wrap:wrap;">
              <button class="primary" id="dbgSnapPhotoBtn" onclick="takeTravelPhoto()">立刻拍一张旅拍</button>
              <button onclick="loadDebugMediaGallery(true)">刷新相册</button>
              <a class="btn-link ok" href="/api/v1/media/export_zip" download="starcone_media_export.zip">一键打包导出全部 (ZIP)</a>
            </div>
            <div class="dbg-photo-grid" id="dbgPhotoGrid">
              <div style="font-size:12.5px;color:var(--text-3);grid-column:1/-1;">正在加载松果旅拍照片...</div>
            </div>
          </div>
        </div>

        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">远距非标突发路障快速演练（展台一键演示）</span>
            <button class="sm ok" onclick="doPost('/api/v1/hazard/clear',{},'解除路障警报')">解除警报</button>
          </div>
          <div class="sec-body">
            <div class="g2">
              <button class="danger" onclick="doPost('/api/v1/hazard/scan',{simulated_hazard:'landslide',synthesize_audio:false},'山体滑坡')">触发：山体滑坡预警</button>
              <button class="amber" onclick="doPost('/api/v1/hazard/scan',{simulated_hazard:'fallen_tree',synthesize_audio:false},'路面倒树')">触发：路面倒树预警</button>
              <button onclick="doPost('/api/v1/hazard/scan',{simulated_hazard:'rockfall',synthesize_audio:false},'塌方落石')">触发：塌方落石预警</button>
              <button onclick="doPost('/api/v1/hazard/scan',{simulated_hazard:'flooded_road',synthesize_audio:false},'深积水')">触发：深积水断路预警</button>
            </div>
          </div>
        </div>

        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">松果原生硬件传感器遥测（零外接 ESP32 · LSM6DSOW 六轴 IMU + cw2015 电量 + 板载警示灯）</span>
            <span class="sec-note mono" id="rollLabel">ROLL 0°</span>
          </div>
          <div class="sec-body">
            <div class="bridge-box" style="padding:10px 12px;">
              <div class="row" style="justify-content:space-between;flex-wrap:wrap;gap:8px;font-size:12px;">
                <span class="mono" id="nativeImuTxt" style="color:var(--text);">姿态：ROLL 0.0° · PITCH 0.0° · ACC (0.00, 0.00, 1.00g)</span>
                <span class="mono" id="nativeBatTxt" style="color:var(--ok);">电量：-- V</span>
              </div>
            </div>
            <div class="wrap">
              <button class="danger sm" onclick="sensor('hard_brake',{accel_x:-0.88,roll:2},'急刹车')">模拟急刹车 (锁录像)</button>
              <button class="danger sm" onclick="sensor('sound_impact',{source:'ky037_mpu_fusion'},'声振冲击')">声振冲击预警</button>
              <button class="amber sm" onclick="sensor('rough_bump',{roll:38,shake:true},'颠簸高负荷')">模拟剧烈颠簸</button>
              <button class="amber sm" onclick="sensor('knock_clap',{source:'ky037'},'敲台面木鱼')">敲木鱼解压</button>
              <button class="sm" onclick="sensor('proximity',{distance_mm:260},'上车迎宾')">上车迎宾</button>
              <button class="sm" onclick="quickText('查一下前面最近的加油站服务区')">查沿途加油站</button>
              <button class="sm" onclick="sensor('engine_off',{reason:'imu_engine_vibration_stop'},'IMU熄火识别')">IMU/断电熄火识别</button>
            </div>
            <div>
              <div class="row" style="justify-content:space-between;margin-bottom:6px;">
                <span class="lbl" style="margin:0;">过弯侧倾角模拟（≥16° 自动触发高负荷暂缓打扰）</span>
                <button class="sm ghost" onclick="sendRoll(0)">回正 0°</button>
              </div>
              <input type="range" id="rollRange" min="-35" max="35" value="0" oninput="sendRoll(this.value)" />
            </div>
          </div>
        </div>
      </div>

      <!-- ==================== 视图 5：系统与日志 ==================== -->
      <div class="view" id="v-system">
        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">模型路由与下车物品快记</span>
          </div>
          <div class="set-row">
            <div class="set-info">
              <span class="set-k">优先大模型商（热切换免重启）</span>
              <span class="set-d">默认优先松果内置 MiniCPM / MAP，可切换至华硕 GX10 或云端模型商</span>
            </div>
            <div class="set-ctrl" style="min-width:230px;">
              <select id="providerSel" onchange="saveQuickProvider()"></select>
            </div>
          </div>
          <div class="set-row">
            <div class="set-info">
              <span class="set-k">远距路障识别引擎（默认松果本机离线 MobileNetV2）</span>
              <span class="set-d">脱离超算与外网时 ~300ms 独立预警；联网可切换双引擎协同或 VLM 大模型</span>
            </div>
            <div class="set-ctrl" style="min-width:230px;">
              <select id="sysHazardModeSel" onchange="saveHazardEngineMode(this.value)">
                <option value="local_first">松果本机离线优先</option>
                <option value="local_only">纯本机离线模式</option>
                <option value="hybrid">双引擎协同</option>
                <option value="vlm_first">联网 VLM 优先</option>
              </select>
            </div>
          </div>
          <div class="set-row">
            <div class="set-info">
              <span class="set-k">临时添加下车防遗忘物品</span>
              <span class="set-d">熄火停稳时随常带物品清单一同播报并自动清空</span>
            </div>
            <div class="set-ctrl" style="min-width:250px;">
              <input type="text" id="tempItemInput" placeholder="如：后备箱伴手礼" onkeydown="if(event.key==='Enter')addTempItem()" />
              <button class="primary sm" onclick="addTempItem()">添加</button>
            </div>
          </div>
          <div class="set-row" style="border-top:1px solid rgba(230,74,78,0.28);margin-top:6px;padding-top:14px;">
            <div class="set-info">
              <span class="set-k" style="color:#ff9496;">退出星果副驾 · 返回松果默认开机界面</span>
              <span class="set-d">安全关闭星果服务并释放屏幕/镜头/麦克风，约 2 秒后恢复松果 CAM 原厂桌面（之后点桌面「星果副驾」或「O5 Harness」可重新进入）</span>
            </div>
            <div class="set-ctrl">
              <button class="danger sm" onclick="exitToLauncher()">退出到原厂桌面</button>
            </div>
          </div>
        </div>

        <div class="section">
          <div class="sec-hd">
            <span class="sec-title">实时调试事件与 ESP32 协议帧</span>
            <div class="row">
              <button class="sm ghost" id="rawBtn" onclick="toggleRaw()">查看原始 JSON</button>
              <button class="sm ghost" onclick="clearLogs()">清空</button>
            </div>
          </div>
          <div class="log-table" id="logTable">
            <div class="log-tr"><span class="log-t">--:--:--</span><span class="log-tag">SYSTEM</span><span class="log-msg">控制台已就绪，实时轮询松果 CAM 网关...</span></div>
          </div>
          <pre class="raw-pre" id="rawPre">{}</pre>
        </div>
      </div>
    </main>
  </div>
</div>

<!-- 手机端底部 5 标签导航 -->
<nav class="mob-nav" id="mobNav">
  <button class="active" data-v="overview" onclick="goView('overview')">
    <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>
    总览
  </button>
  <button data-v="voice" onclick="goView('voice')">
    <svg class="ic" viewBox="0 0 24 24"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/></svg>
    唤醒
  </button>
  <button data-v="muse" onclick="goView('muse')">
    <svg class="ic" viewBox="0 0 24 24"><rect x="5" y="2" width="14" height="20" rx="2"/><line x1="12" y1="18" x2="12.01" y2="18"/></svg>
    Muse
  </button>
  <button data-v="vehicle" onclick="goView('vehicle')">
    <svg class="ic" viewBox="0 0 24 24"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/></svg>
    演练
  </button>
  <button data-v="system" onclick="goView('system')">
    <svg class="ic" viewBox="0 0 24 24"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>
    系统
  </button>
</nav>

<script>
const SKIN_ZH = {tuanzi:"团子", thanos:"紫金灭霸", naiwa:"抽象奶蛙", taffy:"永雏塔菲"};
const STATE_ZH = {idle:"待机", happy:"开心", shy:"害羞", moku:"敲木鱼", obstacle:"高危警报", drowsy:"防困醒醒", thinking:"思考中", listening:"聆听中", speaking:"播报中", sleeping:"休眠"};
const VIEW_TITLES = {overview:"总览控制", voice:"语音与唤醒词", muse:"Muse 手机联动", vehicle:"车载安全演练", system:"系统与日志"};

let logs = [];
let showRaw = false;
let volDragging = false;
let curSkin = "tuanzi";
let curTuanziState = "idle";
let curWakeStatus = "standby";
let curPendingMuse = null;
let curPatrolEnabled = false;
let curPatrolIntervalSec = 2.0;
let patrolSelDirty = false;
let stateRefreshing = false;
let curDashRecording = false;
let liveStreamActive = false;
let liveFeedBusy = false;
let lastAvatarSrc = "";
let lastSnapSeq = -1;
let showRoiBox = true;

document.getElementById("sbHost").textContent = location.hostname || "PineCam";

function goView(v) {
  document.querySelectorAll(".view").forEach(el => el.classList.toggle("active", el.id === "v-" + v));
  document.querySelectorAll("#deskNav .nav-item, #mobNav button").forEach(b => b.classList.toggle("active", b.dataset.v === v));
  document.getElementById("pageTitle").textContent = VIEW_TITLES[v] || "控制台";
  if (liveStreamActive) attachLiveStreamToActiveView(v);
  if (v === "vehicle") loadDebugMediaGallery(false);
  window.scrollTo({top: 0, behavior: "instant"});
}
window.switchMobTab = goView;

function jumpToMediaGallery() {
  goView("vehicle");
  setTimeout(() => {
    const el = document.getElementById("dbgMediaSection");
    if (el) el.scrollIntoView({behavior: "smooth", block: "start"});
  }, 60);
}

function toast(msg, isErr=false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = "toast show" + (isErr ? " err" : "");
  clearTimeout(window._tt);
  window._tt = setTimeout(() => el.classList.remove("show"), 2300);
}

function addLog(tag, msg) {
  const t = new Date().toTimeString().slice(0, 8);
  logs.unshift({t, tag, msg});
  if (logs.length > 24) logs.pop();
  document.getElementById("logTable").innerHTML = logs.map(x =>
    `<div class="log-tr"><span class="log-t">${x.t}</span><span class="log-tag">${x.tag}</span><span class="log-msg">${x.msg}</span></div>`
  ).join("");
}
function clearLogs() { logs = []; document.getElementById("logTable").innerHTML = ""; }
function toggleRaw() {
  showRaw = !showRaw;
  document.getElementById("logTable").style.display = showRaw ? "none" : "block";
  document.getElementById("rawPre").style.display = showRaw ? "block" : "none";
  document.getElementById("rawBtn").textContent = showRaw ? "事件列表" : "查看原始 JSON";
}

async function doPost(path, payload, label="操作") {
  try {
    const res = await fetch(path, {
      method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(payload)
    });
    const data = await res.json();
    const reply = data.ui_state?.subtitle_ai || data.spoken_reply || data.parking_reminder?.speech || (data.ok ? "已执行" : (data.error || "失败"));
    addLog(label, reply);
    toast(data.ok === false ? (data.error || "执行失败") : `${label}已生效`, data.ok === false);
    if (data.muse_task) updatePhoneBridge(data.muse_task);
    refreshState();
    return data;
  } catch (e) {
    toast("连接异常: " + e.message, true);
  }
}

function updatePhoneBridge(task) {
  if (!task) return;
  const del = task.receipt && task.receipt.delivery;
  document.getElementById("bridgeBadge").textContent =
    task.status === "executed"
      ? (del && del.delivered ? `云端真实送达 (${del.delivered_count})` : "已授权 · 手机直达")
      : "待授权";
  document.getElementById("bridgeDesc").textContent =
    `最新任务：${task.title || ""} — ${(task.receipt && task.receipt.summary) || task.summary || task.confirm_speech || ""}`;
  const msg = encodeURIComponent(task.params?.content || task.summary || "路上略堵，稍晚到。");
  document.getElementById("lnkSms").href = `sms:?body=${msg}`;
  if (task.params?.cuisine) {
    document.getElementById("lnkAmap").href = `https://uri.amap.com/search?keyword=${encodeURIComponent(task.params.cuisine)}`;
  }
}

let _mcpPresets = [];
let _botPresets = [];

function fillMcpPreset(idx) {
  const p = _mcpPresets[idx];
  if (!p) return;
  document.getElementById("mcpNameIn").value = p.name;
  document.getElementById("mcpUrlIn").placeholder = p.url_placeholder;
  document.getElementById("mcpTokIn").placeholder = p.auth_hint || "Bearer Token（可选）";
  const bindStr = (p.bind_intents || ["all"]).join(",");
  const sel = document.getElementById("mcpBindSel");
  for (const opt of sel.options) {
    if (opt.value === bindStr) sel.value = bindStr;
  }
  toast(`已套用「${p.name}」模板，请粘贴真实 URL 后点接入`);
}

function onBotPlatChange() {
  const plat = document.getElementById("botPlatSel").value;
  const p = _botPresets.find(x => x.platform === plat);
  if (!p) return;
  document.getElementById("botUrlIn").placeholder = p.url_placeholder;
  document.getElementById("botSecretLbl").textContent = p.secret_label || "加签 Secret / Bearer Token（可选）";
  document.getElementById("botExtraLbl").textContent = p.extra_label || "扩展参数（可选）";
}

async function addMcpServer() {
  const name = document.getElementById("mcpNameIn").value.trim();
  const url = document.getElementById("mcpUrlIn").value.trim();
  const auth_token = document.getElementById("mcpTokIn").value.trim();
  const bind_intents = document.getElementById("mcpBindSel").value;
  if (!url) { toast("请填写标准 MCP HTTP URL", true); return; }
  toast("正在与 MCP Server 握手并发现工具...");
  const res = await doPost("/api/v1/mcp/servers", {name, url, auth_token, bind_intents, auto_discover: true}, "接入MCP");
  if (res && res.ok) {
    document.getElementById("mcpNameIn").value = "";
    document.getElementById("mcpUrlIn").value = "";
    document.getElementById("mcpTokIn").value = "";
    loadMcpHub();
  }
}

async function testMcpServer(id) {
  toast("正在执行 initialize + tools/list...");
  await doPost("/api/v1/mcp/servers/test", {id}, "MCP发现");
  loadMcpHub();
}

async function delMcpServer(id) {
  await doPost("/api/v1/mcp/servers/delete", {id}, "删除MCP");
  loadMcpHub();
}

async function invokeMcpToolPrompt(serverId, serverName, toolName) {
  const raw = prompt(`调用 ${serverName} :: ${toolName}\n请输入 JSON 参数（留空为 {}）：`, "{}");
  if (raw === null) return;
  let args = {};
  try { args = raw.trim() ? JSON.parse(raw) : {}; } catch (e) { toast("JSON 格式有误", true); return; }
  const res = await doPost("/api/v1/mcp/call", {server_id: serverId, tool_name: toolName, arguments: args, direct: true}, `MCP:${toolName}`);
  if (res && res.ok) {
    alert(`MCP 返回 (${res.latency_ms}ms):\n\n${res.text || JSON.stringify(res.raw, null, 2)}`);
  }
  loadMcpHub();
}

async function addRobotChannel() {
  const platform = document.getElementById("botPlatSel").value;
  const name = document.getElementById("botNameIn").value.trim();
  const url = document.getElementById("botUrlIn").value.trim();
  const secret = document.getElementById("botSecretIn").value.trim();
  const extra = document.getElementById("botExtraIn").value.trim();
  const tags = document.getElementById("botTagSel").value;
  if (!url) { toast("请填写 Webhook URL 或 Token", true); return; }
  const res = await doPost("/api/v1/mcp/channels", {platform, name, url, secret, extra, tags}, "添加机器人");
  if (res && res.ok) {
    document.getElementById("botNameIn").value = "";
    document.getElementById("botUrlIn").value = "";
    document.getElementById("botSecretIn").value = "";
    document.getElementById("botExtraIn").value = "";
    loadMcpHub();
  }
}

async function testRobotChannel(id) {
  toast("正在发送真实测试消息...");
  await doPost("/api/v1/mcp/channels/test", {id}, "机器人实测");
  loadMcpHub();
}

async function delRobotChannel(id) {
  await doPost("/api/v1/mcp/channels/delete", {id}, "删除机器人");
  loadMcpHub();
}

async function loadMcpHub() {
  try {
    const h = await (await fetch("/api/v1/mcp/state")).json();
    if (!h || !h.ok) return;
    _mcpPresets = h.mcp_presets || [];
    _botPresets = h.channel_presets || [];

    const pWrap = document.getElementById("mcpPresetBtns");
    if (pWrap && !pWrap.dataset.inited) {
      pWrap.dataset.inited = "1";
      pWrap.innerHTML = _mcpPresets.map((p, i) =>
        `<button class="sm ghost" onclick="fillMcpPreset(${i})">+ ${p.name}</button>`
      ).join("");
    }

    document.getElementById("mcpCountBadge").textContent = `${h.enabled_mcp_count || 0} 服务 · ${h.total_discovered_tools || 0} 工具`;
    document.getElementById("botCountBadge").textContent = `${h.enabled_channel_count || 0} 个账号`;

    const sList = document.getElementById("mcpServerList");
    const servers = h.mcp_servers || [];
    sList.innerHTML = servers.length ? servers.map(s => `
      <div class="bridge-box">
        <div class="bridge-title">
          <span>${s.name} <span class="mono" style="font-size:11px;color:${s.last_status==='online'?'var(--ok)':'var(--text-3)'};">[${s.last_status} · ${s.tools_count} 工具]</span></span>
          <div class="row">
            <button class="sm ghost" onclick="testMcpServer('${s.id}')">握手发现</button>
            <button class="sm danger" onclick="delMcpServer('${s.id}')">删除</button>
          </div>
        </div>
        <div class="mono" style="font-size:11.5px;color:var(--text-3);word-break:break-all;">${s.url}${s.has_token ? ' · Token:' + s.token_masked : ''}</div>
        ${s.last_error ? `<div style="font-size:12px;color:var(--danger);">${s.last_error}</div>` : ''}
        <div class="wrap">
          ${(s.tools || []).map(t => `<button class="sm" title="${(t.description||'').replace(/"/g,'')}" onclick="invokeMcpToolPrompt('${s.id}','${s.name.replace(/'/g,'')}','${t.name}')">▶ ${t.name}</button>`).join("") || '<span style="font-size:12px;color:var(--text-3);">点击「握手发现」动态拉取该 MCP Server 全部可用工具</span>'}
        </div>
      </div>
    `).join("") : '<div style="font-size:12.5px;color:var(--text-3);">尚未接入云端 MCP Server —— 选一个上方模板填入 URL 即可自动发现工具。</div>';

    const cList = document.getElementById("botChannelList");
    const chans = h.robot_channels || [];
    cList.innerHTML = chans.length ? chans.map(c => `
      <div class="bridge-box" style="padding:10px 12px;">
        <div class="bridge-title">
          <span>${c.name} <span class="mono" style="font-size:11px;color:var(--text-3);">[${c.platform} · 标签:${(c.tags||[]).join(',')}]</span></span>
          <div class="row">
            <button class="sm ok" onclick="testRobotChannel('${c.id}')">发实测消息</button>
            <button class="sm danger" onclick="delRobotChannel('${c.id}')">删除</button>
          </div>
        </div>
        <div class="mono" style="font-size:11.5px;color:var(--text-3);word-break:break-all;">${c.url_preview || c.url}${c.last_error ? ' · 错误:' + c.last_error : ''}</div>
      </div>
    `).join("") : '<div style="font-size:12.5px;color:var(--text-3);">尚未配置机器人账号 —— 支持同时添加飞书、企微、Server酱微信、Bark、Home Assistant 等多个通道。</div>';

    const logEl = document.getElementById("mcpLogTable");
    const ex = h.execution_logs || [];
    logEl.innerHTML = ex.length ? ex.map(x => `
      <div class="log-tr">
        <span class="log-t">${x.time_str}</span>
        <span class="log-tag" style="color:${x.ok?'var(--ok)':'var(--danger)'};">${x.kind}</span>
        <span class="log-msg">${x.target} (${x.latency_ms}ms) — ${x.detail}</span>
      </div>
    `).join("") : '<div class="log-tr"><span class="log-t">--:--:--</span><span class="log-tag">CLOUD</span><span class="log-msg">暂无云端 MCP / 机器人真实调用记录</span></div>';
  } catch (e) {}
}

function setSkin(skin) { doPost("/api/v1/skin", {skin, synthesize_audio:false}, "SKIN"); }
function applyMode(mode) { doPost("/api/v1/mode", {mode, synthesize_audio:false}, "MODE"); }

function detectLinkLabel() {
  const h = location.hostname || "";
  if (h.startsWith("10.33.") || h.startsWith("169.254.")) return `USB 直连 · ${h}`;
  if (h === "127.0.0.1" || h === "localhost") return `本机 · ${h}`;
  return `Wi-Fi 局域网 · ${h || "PineCam"}`;
}

function applyCameraImageToViews(url, metaLabel, seqNum, byteLen) {
  const bust = url.startsWith("blob:") ? url : (url + (url.includes("?") ? "&" : "?") + "t=" + Date.now());
  const vimg = document.getElementById("vehCamImg");
  const oimg = document.getElementById("ovCamImg");
  if (vimg) {
    vimg.src = bust;
    vimg.style.display = "block";
    const emp = document.getElementById("vehCamEmpty");
    if (emp) emp.style.display = "none";
  }
  if (oimg) {
    oimg.src = bust;
    oimg.style.display = "block";
    const oemp = document.getElementById("ovCamEmpty");
    if (oemp) oemp.style.display = "none";
  }
  const kb = byteLen ? ` · ${(byteLen / 1024).toFixed(1)}KB` : "";
  const linkTxt = detectLinkLabel() + kb;
  const lb = document.getElementById("vehCamLinkBadge");
  if (lb) lb.textContent = linkTxt;
  const oLink = document.getElementById("ovCamLink");
  if (oLink) oLink.textContent = detectLinkLabel();
  const oMeta = document.getElementById("ovCamMeta");
  if (oMeta) oMeta.textContent = metaLabel || `SEQ #${seqNum || 0}${kb}`;
  const sb = document.getElementById("vehCamSeqBadge");
  if (sb && seqNum !== undefined) sb.textContent = `SEQ #${seqNum}`;
  const tm = document.getElementById("vehCamTime");
  if (tm) tm.textContent = new Date().toTimeString().slice(0, 8);
}

function renderCamStrip(list) {
  const el = document.getElementById("vehCamStrip");
  if (!el) return;
  if (!list || !list.length) {
    el.innerHTML = '<span style="font-size:12px;color:var(--text-3);">暂无历史抓拍帧</span>';
    return;
  }
  el.innerHTML = list.map(it => `
    <button class="cam-thumb ${it.is_danger ? 'danger' : ''}" onclick="applyCameraImageToViews('${it.url}','${(it.label||'').replace(/'/g,'')}',${it.seq},${it.bytes||0})">
      <img src="${it.url}?seq=${it.seq}" loading="lazy" />
      <span>${it.time_str} ${it.label || ''}</span>
    </button>
  `).join("");
}

async function loadCameraInfo() {
  try {
    const info = await (await fetch("/api/v1/camera/info")).json();
    if (!info || !info.ok) return;
    const net = info.network || {};
    const usb = (net.usb_ips && net.usb_ips.length) ? net.usb_ips.map(ip => `http://${ip}:8090/debug`).join(" / ") : "http://10.33.59.1:8090/debug";
    const wifi = (net.wifi_ips && net.wifi_ips.length) ? net.wifi_ips.map(ip => `http://${ip}:8090/debug`).join(" / ") : location.origin + "/debug";
    const nl = document.getElementById("camNetLinks");
    if (nl) nl.textContent = `USB 直连：${usb}  |  Wi-Fi 联网：${wifi}`;
    const cm = document.getElementById("camConnMode");
    if (cm) cm.textContent = info.remote_camera_url ? `远程拉流 (${info.remote_camera_url})` : "松果本机镜头直采";
    const rIn = document.getElementById("remoteCamIn");
    if (rIn && !rIn.value && info.remote_camera_url) rIn.value = info.remote_camera_url;
    if (info.recent_snapshots) renderCamStrip(info.recent_snapshots);
    if (info.last_snapshot_url) {
      lastSnapSeq = info.snapshot_seq || 0;
      applyCameraImageToViews(info.last_snapshot_url, info.last_summary || "已同步实拍", info.snapshot_seq, info.last_capture_bytes);
    } else if (info.camera_available) {
      refreshCamPreviewVeh(true);
    }
  } catch (e) {}
}

async function saveRemoteCam() {
  const val = document.getElementById("remoteCamIn").value.trim();
  await doPost("/api/v1/camera/source", {remote_camera_url: val}, val ? "切换远程相机源" : "切回本机镜头");
  loadCameraInfo();
  refreshCamPreviewVeh(true);
}

function toggleRoiOverlay() {
  showRoiBox = !showRoiBox;
  const roi = document.getElementById("vehCamRoi");
  const btn = document.getElementById("vehRoiBtn");
  if (roi) roi.classList.toggle("off", !showRoiBox);
  if (btn) btn.textContent = showRoiBox ? "隐藏 ROI 框" : "显示 ROI 框";
}

function attachLiveStreamToActiveView(viewName) {
  const vimg = document.getElementById("vehCamImg");
  const oimg = document.getElementById("ovCamImg");
  const curV = viewName || (document.querySelector(".view.active")?.id || "v-overview").replace("v-", "");
  const streamUrl = "/api/v1/camera/stream?fps=15&t=" + Date.now();
  const snapUrl = "/api/v1/snapshots/latest_road.jpg?t=" + Date.now();
  if (curV === "vehicle") {
    if (oimg) oimg.src = snapUrl;
    if (vimg) { vimg.src = streamUrl; vimg.style.display = "block"; const emp = document.getElementById("vehCamEmpty"); if (emp) emp.style.display = "none"; }
  } else if (curV === "overview") {
    if (vimg) vimg.src = snapUrl;
    if (oimg) { oimg.src = streamUrl; oimg.style.display = "block"; const oemp = document.getElementById("ovCamEmpty"); if (oemp) oemp.style.display = "none"; }
  } else {
    if (vimg) vimg.src = snapUrl;
    if (oimg) oimg.src = snapUrl;
  }
}

function toggleLiveFeed() {
  const btn = document.getElementById("vehLiveBtn");
  const ovBtn = document.getElementById("ovLiveBtn");
  const vimg = document.getElementById("vehCamImg");
  const oimg = document.getElementById("ovCamImg");
  if (liveStreamActive) {
    liveStreamActive = false;
    if (btn) { btn.textContent = "开启高清实时流 (15fps)"; btn.className = ""; }
    if (ovBtn) { ovBtn.textContent = "实时流 15fps"; ovBtn.className = "sm"; }
    const sb = document.getElementById("vehCamSeqBadge");
    if (sb) sb.textContent = `SEQ #${Math.max(0, lastSnapSeq)}`;
    const oMeta = document.getElementById("ovCamMeta");
    if (oMeta) oMeta.textContent = "已暂停实时流";
    if (vimg) vimg.src = "/api/v1/snapshots/latest_road.jpg?t=" + Date.now();
    if (oimg) oimg.src = "/api/v1/snapshots/latest_road.jpg?t=" + Date.now();
    toast("已停止高清实时流（3秒后自动释放镜头）");
  } else {
    liveStreamActive = true;
    attachLiveStreamToActiveView();
    if (btn) { btn.textContent = "停止实时流 (LIVE 15fps)"; btn.className = "ok"; }
    if (ovBtn) { ovBtn.textContent = "LIVE · 停止"; ovBtn.className = "sm ok"; }
    const lb = document.getElementById("vehCamLinkBadge");
    if (lb) lb.textContent = `${detectLinkLabel()} · LIVE`;
    const sb = document.getElementById("vehCamSeqBadge");
    if (sb) sb.textContent = "LIVE 15FPS";
    const oMeta = document.getElementById("ovCamMeta");
    if (oMeta) oMeta.textContent = "LIVE 15FPS";
    toast("已开启团子后置镜头 15fps 高清实时流（拍照识别毫秒级零卡顿）");
  }
}

async function realCameraScanVeh() {
  const b = document.getElementById("vehRealScanBtn");
  if (b) { b.textContent = "团子实拍分析中..."; b.disabled = true; }
  try {
    const data = await doPost("/api/v1/hazard/scan", {synthesize_audio:false}, "真镜头扫描");
    const hr = data && data.hazard_result;
    const url = (data && data.snapshot_url) ? data.snapshot_url : "/api/v1/camera/preview";
    lastSnapSeq = (data && data.snapshot_seq) || (lastSnapSeq + 1);
    if (!liveStreamActive) {
      applyCameraImageToViews(url, hr ? `${hr.label_zh} · ${hr.latency_ms}ms` : "实拍完成", lastSnapSeq);
    }
    if (hr) {
      document.getElementById("vehCamMeta").textContent = `实拍结果：${hr.label_zh} · 耗时 ${hr.latency_ms}ms · 引擎 ${hr.engine} — ${hr.detail}`;
    }
    loadCameraInfo();
    loadDebugMediaGallery(false);
  } finally {
    if (b) { b.textContent = "拍照并识别路障"; b.disabled = false; }
  }
}

function escDbgHtml(s) {
  return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

async function takeTravelPhoto() {
  const btn = document.getElementById("dbgSnapPhotoBtn");
  if (btn) { btn.disabled = true; btn.textContent = "正在抓拍旅拍..."; }
  try {
    const res = await doPost("/api/v1/journal/photo", {note: "控制台旅拍留影"}, "旅拍照片");
    if (res && res.ok && res.photo) {
      toast(`旅拍成功：${res.photo.filename} (${res.photo.size_kb || 0}KB)`);
      if (res.photo.url && !liveStreamActive) {
        applyCameraImageToViews(res.photo.url, `旅拍 · ${res.photo.time_str || ""}`, lastSnapSeq + 1, res.photo.bytes || 0);
      }
      await loadDebugMediaGallery(false);
    }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "立刻拍一张旅拍"; }
  }
}

async function loadDebugMediaGallery(showNotice=false) {
  try {
    const data = await (await fetch("/api/v1/media/photos")).json();
    if (!data || !data.ok) return;
    const photos = data.photos || [];
    const clips = data.dashcam_clips || [];
    const dirs = data.storage_dirs || {};
    const pDir = dirs.photos || "/root/starcone/cache/snapshots";
    const dDir = dirs.dashcam || "/root/starcone/cache/dashcam";

    const badge = document.getElementById("dbgMediaBadge");
    if (badge) badge.textContent = `${photos.length} 张照片 · ${clips.length} 段录像`;
    const sdEl = document.getElementById("dbgStorageDirs");
    if (sdEl) sdEl.textContent = `照片存储目录：${pDir}/  |  录像存储目录：${dDir}/`;
    const dhEl = document.getElementById("dashDirHint");
    if (dhEl) dhEl.innerHTML = `录像保存目录：<span class="mono">${escDbgHtml(dDir)}/</span>（支持下方单段「导出 MP4」或「旅拍相册导出中心」一键打包 ZIP）`;

    const grid = document.getElementById("dbgPhotoGrid");
    if (grid) {
      grid.innerHTML = photos.length ? photos.map(p => {
        const kb = p.size_kb !== undefined ? p.size_kb : Math.round((p.bytes || 0) / 1024);
        const cap = p.category || p.filename || "旅拍";
        const dlUrl = p.download_url || (`/api/v1/media/download/photo/${encodeURIComponent(p.filename || "")}`);
        return `
          <div class="dbg-photo-card">
            <a class="thumb-wrap" href="${escDbgHtml(p.url)}" target="_blank" title="点击新窗口查看原图">
              <img src="${escDbgHtml(p.url)}" loading="lazy" alt="${escDbgHtml(cap)}" />
            </a>
            <div class="dbg-photo-body">
              <div class="dbg-photo-title" title="${escDbgHtml(p.filename || cap)}">${escDbgHtml(cap)}</div>
              <div class="dbg-photo-meta">${escDbgHtml(p.time_str || "--:--")} · ${kb}KB</div>
              <div class="row" style="gap:6px;">
                <a class="btn-link sm" style="flex:1;" href="${escDbgHtml(p.url)}" target="_blank">查看</a>
                <a class="btn-link sm ok" style="flex:1;" href="${escDbgHtml(dlUrl)}" download="${escDbgHtml(p.filename || "photo.jpg")}">导出原图</a>
              </div>
            </div>
          </div>`;
      }).join("") : '<div style="font-size:12.5px;color:var(--text-3);grid-column:1/-1;">暂无旅拍照片 —— 点击上方「立刻拍一张旅拍」或使用「拍照并识别路障」自动保存至本机相册。</div>';
    }
    if (showNotice) toast(`相册已刷新：${photos.length} 张照片 · ${clips.length} 段录像`);
  } catch (e) {
    if (showNotice) toast("刷新相册失败", true);
  }
}
function fmtIntervalSec(sec) {
  const n = parseFloat(sec);
  if (!Number.isFinite(n) || n <= 0) return "2s";
  return (Math.abs(n - Math.round(n)) < 0.05 ? String(Math.round(n)) : n.toFixed(1)) + "s";
}
function getSelectedPatrolInterval() {
  const sel = document.getElementById("patrolIntervalSel");
  const n = parseFloat(sel ? sel.value : curPatrolIntervalSec);
  return Number.isFinite(n) && n > 0 ? n : 2.0;
}
function syncPatrolIntervalSelect(liveIv) {
  const sel = document.getElementById("patrolIntervalSel");
  if (!sel || document.activeElement === sel) return;
  let matched = null;
  for (const opt of sel.options) {
    if (Math.abs(parseFloat(opt.value) - liveIv) < 0.05) {
      matched = opt.value;
      break;
    }
  }
  if (matched !== null) {
    sel.value = matched;
  } else {
    let custom = sel.querySelector('option[data-custom="1"]');
    if (!custom) {
      custom = document.createElement("option");
      custom.dataset.custom = "1";
      sel.appendChild(custom);
    }
    custom.value = String(liveIv);
    custom.textContent = `${fmtIntervalSec(liveIv)}（自定义）`;
    sel.value = custom.value;
  }
}
function togglePatrolVeh() {
  const iv = getSelectedPatrolInterval();
  curPatrolIntervalSec = iv;
  patrolSelDirty = false;
  const nxt = !curPatrolEnabled;
  doPost(
    "/api/v1/hazard/patrol",
    {enabled: nxt, interval_sec: iv},
    nxt ? `开启自动巡检 (每 ${fmtIntervalSec(iv)})` : "关闭自动巡检"
  );
}
function onPatrolIntervalChange(val) {
  const iv = parseFloat(val);
  if (!Number.isFinite(iv) || iv <= 0) return;
  curPatrolIntervalSec = iv;
  patrolSelDirty = true;
  const ivText = fmtIntervalSec(iv);
  const pbtn = document.getElementById("vehPatrolBtn");
  if (pbtn && !curPatrolEnabled) {
    pbtn.textContent = `开启自动巡检 (每 ${ivText})`;
  }
  if (curPatrolEnabled) {
    doPost("/api/v1/hazard/patrol", {enabled: true, interval_sec: iv}, `巡检间隔调整为每 ${ivText}`).finally(() => {
      patrolSelDirty = false;
    });
  } else {
    toast(`自动巡检间隔已设为每 ${ivText}（开启后生效）`);
  }
}

async function toggleDashcam() {
  if (curDashRecording) {
    await doPost("/api/v1/dashcam/stop", {}, "停止行车记录仪");
  } else {
    const seg = Number(document.getElementById("dashSegSel")?.value || 30);
    await doPost("/api/v1/dashcam/start", {segment_sec: seg, fps: 12}, `开始循环录影 (${seg}s/段)`);
  }
}

async function lockDashcamCurrent() {
  await doPost("/api/v1/dashcam/lock", {reason: "手动紧急锁定"}, "紧急锁定录像");
}

async function toggleClipLock(cid) {
  await doPost("/api/v1/dashcam/lock", {clip_id: cid, reason: "手动锁定"}, "切换锁定状态");
}

async function delDashClip(cid) {
  await doPost("/api/v1/dashcam/delete", {clip_id: cid}, "删除录像");
}

function playDashClip(cid, timeStr, dur) {
  const box = document.getElementById("dashReplayBox");
  const img = document.getElementById("dashReplayImg");
  const title = document.getElementById("dashReplayTitle");
  const stopBtn = document.getElementById("dashStopPlayBtn");
  if (box && img) {
    box.style.display = "flex";
    if (stopBtn) stopBtn.style.display = "inline-flex";
    if (title) title.textContent = `▶ 正在回放 ${cid} (${timeStr} · ${dur}s)`;
    img.src = `/api/v1/dashcam/play/${cid}?t=${Date.now()}`;
  }
}

function stopReplayMode() {
  const box = document.getElementById("dashReplayBox");
  const img = document.getElementById("dashReplayImg");
  const stopBtn = document.getElementById("dashStopPlayBtn");
  if (img) img.src = "";
  if (box) box.style.display = "none";
  if (stopBtn) stopBtn.style.display = "none";
}

function renderDashcam(dc) {
  if (!dc) return;
  curDashRecording = Boolean(dc.recording);
  const badge = document.getElementById("dashBadge");
  const btn = document.getElementById("dashRecBtn");
  const stor = document.getElementById("dashStorageLbl");
  if (badge) {
    if (curDashRecording) {
      const lk = dc.current_locked ? ` · 已锁定(${dc.current_lock_reason || '紧急'})` : "";
      badge.textContent = `● REC ${dc.current_duration_sec || 0}s (${dc.current_frames || 0}帧)${lk}`;
      badge.style.color = "var(--danger)";
    } else {
      badge.textContent = `待机 · ${dc.clips_count || 0} 段 (${dc.locked_count || 0} 锁定)`;
      badge.style.color = "var(--text-3)";
    }
  }
  if (btn) {
    btn.textContent = curDashRecording ? `停止录影 (● REC ${Math.floor(dc.current_duration_sec || 0)}s)` : "开始循环录影 (12fps)";
    btn.className = curDashRecording ? "ok" : "danger";
  }
  if (stor) stor.textContent = `已用 ${dc.storage_mb || 0} MB · 循环上限 ${dc.max_normal_clips || 12} 段`;

  const listEl = document.getElementById("dashClipsList");
  if (!listEl) return;
  const clips = dc.clips || [];
  const sig = clips.map(c => `${c.id}:${c.locked}:${c.has_mp4}`).join("|");
  if (listEl.dataset.sig === sig) return;
  listEl.dataset.sig = sig;
  listEl.innerHTML = clips.length ? clips.map(c => `
    <div class="bridge-box" style="flex-direction:row;align-items:center;gap:12px;padding:9px 11px;flex-wrap:wrap;${c.locked ? 'border-color:rgba(230,149,53,0.6);' : ''}">
      <img src="${c.thumb_url}" style="width:96px;height:68px;object-fit:cover;border-radius:6px;background:#000;border:1px solid var(--line);flex-shrink:0;cursor:pointer;" onclick="playDashClip('${c.id}','${c.time_str}',${c.duration_sec})" />
      <div style="flex:1;min-width:170px;">
        <div style="font-size:13px;font-weight:600;color:var(--text);">
          ${c.locked ? '🔒 [紧急锁定] ' : ''}${c.time_str}
          <span class="mono" style="font-size:11px;color:var(--text-3);font-weight:400;">${c.duration_sec}s · ${c.fps}fps · ${(c.size_bytes/1024/1024).toFixed(2)}MB</span>
        </div>
        <div style="font-size:11.5px;color:var(--text-3);margin-top:3px;">
          ${c.locked ? ('锁定原因：' + (c.lock_reason || '手动紧急锁存') + '（防循环覆盖）') : ('普通循环录像片段 · ' + c.id)}
        </div>
      </div>
      <div class="row" style="flex-wrap:wrap;">
        <button class="sm primary" onclick="playDashClip('${c.id}','${c.time_str}',${c.duration_sec})">▶ 回放</button>
        <a href="${c.download_url || ('/api/v1/dashcam/download/' + encodeURIComponent(c.id))}" download class="btn-link sm ok">⬇ 导出 MP4</a>
        <button class="sm ${c.locked ? 'amber' : 'ghost'}" onclick="toggleClipLock('${c.id}')">${c.locked ? '解锁' : '锁定'}</button>
        <button class="sm danger" onclick="delDashClip('${c.id}')">删</button>
      </div>
    </div>
  `).join("") : '<div style="font-size:12.5px;color:var(--text-3);">暂无录像片段 —— 点击「开始循环录影」即可与 15fps 实时流同时录像，急刹/声振碰撞/路障预警自动永久锁定防覆盖。</div>';
}
async function refreshCamPreviewVeh(silent=false) {
  if (liveFeedBusy) return;
  liveFeedBusy = true;
  try {
    const resp = await fetch("/api/v1/camera/preview?t=" + Date.now(), {cache: "no-store"});
    if (resp.ok) {
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      const prev = window._lastBlobUrl;
      window._lastBlobUrl = objUrl;
      applyCameraImageToViews(objUrl, "实时实景帧", lastSnapSeq + 1, blob.size);
      if (prev) setTimeout(() => URL.revokeObjectURL(prev), 3000);
      if (!silent) toast(`已收到团子后置实拍画面 (${(blob.size / 1024).toFixed(1)}KB)`);
    }
  } catch (e) {
    if (!silent) toast("获取画面失败", true);
  } finally {
    liveFeedBusy = false;
  }
}
function knockMoku() {
  const m = document.getElementById("monScreen");
  m.classList.remove("bounce"); void m.offsetWidth; m.classList.add("bounce");
  doPost("/api/v1/moku", {synthesize_audio:false}, "MOKU");
}
function onMonitorTap() {
  if (curPendingMuse) doPost("/api/v1/muse/approve", {method:"monitor_tap", synthesize_audio:false}, "MUSE");
  else if (curTuanziState === "moku") knockMoku();
  else sensor("touch", {pressed:true}, "TOUCH");
}
function toggleWakeBtn() {
  wakeAct((curWakeStatus === "listening" || curWakeStatus === "connecting") ? "sleep" : "wake");
}
function sensor(event, data, label) { doPost("/api/v1/sensor/event", {type:"event", event, data, synthesize_audio:false}, label); }
function quickText(text) { doPost("/api/v1/interact/text", {text, synthesize_audio:false}, "CMD"); }
function sendCmd() {
  const el = document.getElementById("cmdInput");
  const txt = el.value.trim();
  if (!txt) return;
  el.value = "";
  quickText(txt);
}
function setLight(mode, color, brightness) {
  doPost("/api/v1/harness/tool/control_cabin_light", {mode, color, brightness}, "LIGHT");
}

function onVolInput(v) {
  volDragging = true;
  document.getElementById("volVal").textContent = v + "%";
  document.getElementById("tmVol").textContent = v + "%";
}
async function applyVol(v) {
  volDragging = false;
  const val = Math.max(0, Math.min(100, Number(v)));
  document.getElementById("volRange").value = val;
  document.getElementById("volVal").textContent = val + "%";
  document.getElementById("tmVol").textContent = val + "%";
  await doPost("/api/v1/hardware/volume", {volume: val}, `VOL ${val}%`);
}

function sendRoll(v) {
  document.getElementById("rollRange").value = v;
  document.getElementById("rollLabel").textContent = `ROLL ${v}°`;
  fetch("/api/v1/sensor/event", {
    method: "POST", headers: {"Content-Type":"application/json"},
    body: JSON.stringify({type:"telemetry", data:{roll:Number(v), accel_x:0, accel_y:Number(v)/42, accel_z:1.0, distance_mm:700, vbat:5.0}, synthesize_audio:false})
  }).then(() => refreshState());
}

async function setWakePatch(patch) {
  const data = await doPost("/api/v1/wake_words", patch, "WAKE");
  if (data && data.ok) renderWake(data);
}
async function addWake() {
  const el = document.getElementById("wakeInput");
  const word = el.value.trim();
  if (!word) return;
  const data = await doPost("/api/v1/wake_words", {action:"add", word}, "ADD_WORD");
  if (data && data.ok) { el.value = ""; renderWake(data); }
}
async function delWake(word) {
  const data = await doPost("/api/v1/wake_words", {action:"remove", word}, "DEL_WORD");
  if (data && data.ok) renderWake(data);
}
async function wakeAct(action) {
  const data = await doPost("/api/v1/wake_words/action", {action}, action === "wake" ? "WAKE_ON" : "WAKE_OFF");
  if (data && data.ok) renderWake(data);
}

async function loadSettingsOnce() {
  try {
    const s = await (await fetch("/api/v1/settings")).json();
    const sel = document.getElementById("providerSel");
    sel.innerHTML = "";
    for (const p of (s.providers || [])) {
      const o = document.createElement("option");
      o.value = p.id; o.textContent = p.label + (p.configured ? " (就绪)" : "");
      if (p.id === s.active_provider) o.selected = true;
      sel.appendChild(o);
    }
    const off = document.createElement("option");
    off.value = "offline"; off.textContent = "纯离线兜底模式";
    if (s.active_provider === "offline") off.selected = true;
    sel.appendChild(off);
    document.getElementById("hookInput").value = s.muse_agent?.webhook_url || "";
    if (s.hazard_vision) {
      renderHazardVisionMeta(s.hazard_vision);
    }
    if (s.voice_emotion) {
      renderVoiceEmotion(s.voice_emotion);
    }
  } catch (e) {}
  try {
    const v = await (await fetch("/api/v1/hardware/volume")).json();
    if (v && v.ok && !volDragging) {
      document.getElementById("volRange").value = v.volume;
      document.getElementById("volVal").textContent = v.volume + "%";
      document.getElementById("tmVol").textContent = v.volume + "%";
    }
  } catch (e) {}
}

function renderHazardVisionMeta(hv) {
  if (!hv) return;
  const mode = hv.engine_mode || "local_first";
  const s1 = document.getElementById("vehHazardModeSel");
  const s2 = document.getElementById("sysHazardModeSel");
  if (s1) s1.value = mode;
  if (s2) s2.value = mode;
  const lm = hv.local_model || {};
  const badge = document.getElementById("vehEdgeBadge");
  const stats = document.getElementById("vehEdgeStats");
  if (lm.installed) {
    if (badge) { badge.textContent = `${lm.arch || "MobileNetV2"} · ${lm.size_mb || 0}MB`; badge.style.color = "var(--ok)"; }
    if (stats) stats.textContent = `离线就绪 · 7类 ${(Number(lm.accuracy_7class||0)*100).toFixed(1)}% · 召回 ${(Number(lm.danger_recall||0)*100).toFixed(1)}% · 误报 ${(Number(lm.false_alarm_rate||0)*100).toFixed(1)}%`;
  } else {
    if (badge) { badge.textContent = "未检测到本机模型"; badge.style.color = "var(--amber)"; }
    if (stats) stats.textContent = "请运行 scripts/install_edge_hazard_to_pineacam.sh 刷入";
  }
}

async function saveHazardEngineMode(mode) {
  const res = await doPost("/api/v1/settings", {hazard_vision: {engine_mode: mode}}, "路障引擎");
  if (res && res.hazard_vision) renderHazardVisionMeta(res.hazard_vision);
}

async function saveQuickProvider() {
  await doPost("/api/v1/settings", {active_provider: document.getElementById("providerSel").value}, "PROVIDER");
}
async function exitToLauncher() {
  if (!confirm("确认退出星果副驾并返回松果 CAM 原厂开机桌面？\n（退出后网页控制台会断开，之后点桌面「星果副驾」或「O5 Harness」即可重新进入）")) return;
  try {
    const res = await doPost("/api/v1/system/exit_to_launcher", {}, "SYSTEM");
    toast((res && res.message) || "正在返回松果原厂开机桌面...");
  } catch (e) {
    toast("已发送退出指令，松果正在切回原厂桌面");
  }
}
async function addTempItem() {
  const el = document.getElementById("tempItemInput");
  const name = el.value.trim();
  if (!name) return;
  el.value = "";
  await doPost("/api/v1/reminders", {action:"add_temp", name, location:""}, "REMINDER");
}
async function saveChannels() {
  const webhook_url = document.getElementById("hookInput").value.trim();
  const amap_key = document.getElementById("amapInput").value.trim();
  const patch = {muse_agent:{webhook_url}};
  if (amap_key) patch.navigation = {amap_key};
  await doPost("/api/v1/settings", patch, "CHANNEL");
}

function renderWake(w) {
  if (!w) return;
  const rt = w.runtime || {};
  const words = w.words || ["团子"];
  const mainW = words[0] || "团子";
  curWakeStatus = rt.wake_status || "standby";

  let shortTxt = `喊「${mainW}」`;
  let subTxt = rt.kws_ready ? "NPU 离线监听中" : "唤醒启动中";
  let btnTxt = "手动唤醒语音";

  if (curWakeStatus === "listening") {
    shortTxt = `聆听 ${rt.remaining_sec || 0}s`;
    subTxt = "MiniCPM-o 5 实时对话中";
    btnTxt = `结束对话 (${rt.remaining_sec || 0}s)`;
  } else if (curWakeStatus === "connecting") {
    shortTxt = "接通语音中";
    subTxt = `命中「${rt.last_triggered_word || mainW}」`;
    btnTxt = "取消连接";
  } else if (w.mode === "tap_talk") {
    shortTxt = "点按对讲";
    subTxt = "待机静音防误触";
  } else if (w.mode === "always_on") {
    shortTxt = "常开对话";
    subTxt = "连续近场收音";
  }

  document.getElementById("sbWake").textContent = shortTxt;
  document.getElementById("mobWake").textContent = shortTxt;
  document.getElementById("kpiWake").textContent = shortTxt;
  document.getElementById("kpiWakeSub").textContent = subTxt;
  document.getElementById("ovWakeBtn").textContent = btnTxt;
  document.getElementById("monHud").textContent = `${shortTxt} · 音量 ${document.getElementById("volVal").textContent}`;

  document.querySelectorAll("#modeSeg button").forEach(b => b.classList.toggle("active", b.dataset.mode === w.mode));
  const thr = Number(w.threshold || 0.30);
  document.querySelectorAll("#thrSeg button").forEach(b => b.classList.toggle("active", Math.abs(Number(b.dataset.thr) - thr) < 0.06));
  const to = Number(w.session_timeout_sec || 24);
  document.querySelectorAll("#toSeg button").forEach(b => b.classList.toggle("active", Number(b.dataset.to) === to));

  document.getElementById("wakeTags").innerHTML = (w.compiled || []).map(it => `
    <span class="tag">
      <span>${it.word}</span>
      <span class="py">${it.pinyin || "?"}</span>
      <a href="javascript:void(0)" onclick="delWake('${it.word}')">×</a>
    </span>
  `).join("");

  const activeSet = new Set(words);
  document.getElementById("wakePresets").innerHTML = (w.presets || []).map(p => `
    <button class="sm ${activeSet.has(p) ? 'primary' : 'ghost'}" onclick="setWakePatch({action:'toggle',word:'${p}'})">${activeSet.has(p) ? '✓ ' : '+ '}${p}</button>
  `).join("");
}

async function refreshState() {
  if (stateRefreshing) return;
  stateRefreshing = true;
  try {
    const data = await (await fetch("/api/v1/state")).json();
    document.getElementById("sbDot").className = "dot";
    document.getElementById("mobDot").className = "dot";
    document.getElementById("sbConn").textContent = "在线";

    const ui = data.ui_state || {};
    curSkin = ui.active_skin || "tuanzi";
    curTuanziState = ui.tuanzi_state || "idle";
    curPendingMuse = ui.pending_muse || null;

    const skinName = SKIN_ZH[curSkin] || curSkin;
    const stateName = STATE_ZH[curTuanziState] || curTuanziState;
    document.getElementById("tmSkin").textContent = skinName;
    document.getElementById("tmState").textContent = stateName;
    document.getElementById("kpiSkin").textContent = skinName;
    document.getElementById("kpiState").textContent = stateName;
    document.getElementById("monStateCode").textContent = curTuanziState.toUpperCase();
    document.getElementById("kpiSmooth").textContent = data.smoothness_score ?? 100;
    const mh = data.mcp_hub || {};
    const kpiCloud = document.getElementById("kpiCloud");
    const kpiCloudSub = document.getElementById("kpiCloudSub");
    if (kpiCloud) kpiCloud.textContent = `${mh.enabled_mcp_count || 0} MCP · ${mh.enabled_channel_count || 0} 群`;
    if (kpiCloudSub) kpiCloudSub.textContent = `已发现 ${mh.total_discovered_tools || 0} 个外部工具`;
    document.getElementById("ovMokuBtn").textContent = (ui.moku_count || 0) > 0 ? `敲木鱼 (${ui.moku_count})` : "敲木鱼";
    document.getElementById("ovExitMoku").style.display = curTuanziState === "moku" ? "inline-flex" : "none";

    const high = ui.driving_load === "high";
    document.getElementById("tmLoad").textContent = high ? "高负荷" : "平稳";
    document.getElementById("kpiLoad").textContent = high ? "高负荷 · 暂停打扰" : "低负荷 · 安全";

    const sen = data.sensor || {};
    const imuEl = document.getElementById("nativeImuTxt");
    const batEl = document.getElementById("nativeBatTxt");
    const rl = document.getElementById("rollLabel");
    if (imuEl && sen.roll_deg !== undefined) {
      imuEl.textContent = `姿态：ROLL ${Number(sen.roll_deg||0).toFixed(1)}° · PITCH ${Number(sen.pitch_deg||0).toFixed(1)}° · ACC (${Number(sen.accel_x_g||0).toFixed(2)}, ${Number(sen.accel_y_g||0).toFixed(2)}, ${Number(sen.accel_z_g||1).toFixed(2)}g)`;
    }
    if (rl && sen.roll_deg !== undefined) rl.textContent = `ROLL ${Number(sen.roll_deg||0).toFixed(1)}°`;
    if (batEl && sen.vbat !== undefined) {
      batEl.textContent = `供电/电池：${Number(sen.vbat||0).toFixed(2)} V`;
    }

    if (ui.subtitle_ai) document.getElementById("monSub").textContent = ui.subtitle_ai;

    const nextSrc = `/assets/skins/${curSkin}/${curTuanziState}.png`;
    if (nextSrc !== lastAvatarSrc) {
      lastAvatarSrc = nextSrc;
      const img = document.getElementById("monImg");
      img.onerror = () => { img.onerror = null; img.src = `/assets/skins/${curSkin}/idle.png`; };
      img.src = nextSrc;
    }

    document.querySelectorAll("#skinGrid .skin-btn").forEach(el => el.classList.toggle("active", el.dataset.skin === curSkin));
    const am = data.active_mode || "demo_booth";
    document.querySelectorAll("#sceneModeRow button").forEach(b => {
      b.classList.toggle("primary", b.dataset.smode === am);
    });
    const pt = data.patrol || {};
    curPatrolEnabled = Boolean(pt.enabled);
    const liveIv = parseFloat(pt.interval_sec);
    if (Number.isFinite(liveIv) && liveIv > 0) {
      if (curPatrolEnabled || !patrolSelDirty) {
        curPatrolIntervalSec = liveIv;
        syncPatrolIntervalSelect(liveIv);
      }
    }
    const activeIv = (curPatrolEnabled && Number.isFinite(liveIv) && liveIv > 0) ? liveIv : getSelectedPatrolInterval();
    const ivText = fmtIntervalSec(activeIv);
    const pb = document.getElementById("vehPatrolBadge");
    const pbtn = document.getElementById("vehPatrolBtn");
    if (pb) pb.textContent = curPatrolEnabled ? `自动巡检中 · 每 ${ivText} (${pt.scan_count || 0}次)` : (pt.last_summary || `巡检关闭 · 每 ${ivText}`);
    if (pbtn) {
      pbtn.textContent = curPatrolEnabled ? `关闭自动巡检 (每 ${ivText})` : `开启自动巡检 (每 ${ivText})`;
      pbtn.className = curPatrolEnabled ? "ok" : "";
    }
    const snap = pt.last_snapshot_url || ui.last_snapshot_url || "";
    const seq = Number(pt.snapshot_seq || 0);
    if (snap && seq > 0 && seq !== lastSnapSeq) {
      lastSnapSeq = seq;
      if (!liveStreamActive) {
        applyCameraImageToViews(snap, pt.last_summary || "自动巡检同步", seq, pt.last_capture_bytes);
      }
      if (pt.last_summary) {
        const metaEl = document.getElementById("vehCamMeta");
        if (metaEl) metaEl.textContent = `最新巡检/实拍：${pt.last_summary} · 引擎 ${pt.last_engine || "-"}`;
      }
      if (pt.recent_snapshots) renderCamStrip(pt.recent_snapshots);
    }
    if (data.dashcam) renderDashcam(data.dashcam);
    if (data.wake_words) renderWake(data.wake_words);
    if (data.voice_emotion) renderVoiceEmotion(data.voice_emotion);

    document.getElementById("museStateTxt").textContent = curPendingMuse ? `待授权：${curPendingMuse.title}` : "无待办事务";
    if (curPendingMuse) updatePhoneBridge(curPendingMuse);

    const ab = document.getElementById("alertBar");
    if (ui.active_hazard) {
      ab.className = "alert-bar hazard";
      ab.innerHTML = `<span>高危路障预警：${ui.active_hazard.label_zh || ui.active_hazard.hazard}</span><button class="sm danger" onclick="doPost('/api/v1/hazard/clear',{},'解除警报')">解除警报</button>`;
    } else if (curPendingMuse) {
      ab.className = "alert-bar muse";
      ab.innerHTML = `<span>Muse 待授权：${curPendingMuse.title}</span><div class="row"><button class="sm primary" onclick="doPost('/api/v1/muse/approve',{method:'console',synthesize_audio:false},'Muse授权')">授权执行</button><button class="sm ghost" onclick="doPost('/api/v1/muse/cancel',{synthesize_audio:false},'取消Muse')">取消</button></div>`;
    } else {
      ab.className = "alert-bar";
      ab.innerHTML = "";
    }

    if (showRaw) {
      document.getElementById("rawPre").textContent = JSON.stringify({
        skin: curSkin, state: curTuanziState, driving_load: ui.driving_load,
        subtitle_ai: ui.subtitle_ai, wake: data.wake_words?.runtime, esp32: data.last_esp32_frame,
      }, null, 2);
    }
  } catch (e) {
    document.getElementById("sbDot").className = "dot off";
    document.getElementById("mobDot").className = "dot off";
    document.getElementById("sbConn").textContent = "离线";
  } finally {
    stateRefreshing = false;
  }
}

const VE_CLASSES = [
  {key:"angry_stress", zh:"烦躁路怒", pill:"is-danger", color:"var(--danger)"},
  {key:"tired_yawn", zh:"困倦哈欠", pill:"is-amber", color:"var(--amber)"},
  {key:"happy", zh:"开心愉悦", pill:"is-ok", color:"var(--ok)"},
  {key:"sad", zh:"低落叹气", pill:"is-cool", color:"#60a5fa"},
  {key:"surprised_alert", zh:"惊呼预警", pill:"is-danger", color:"var(--danger)"},
  {key:"confused_question", zh:"疑惑提问", pill:"is-cool", color:"#c084fc"},
  {key:"neutral_ambient", zh:"平静待机", pill:"", color:"var(--inv-bg)"}
];
const VE_MAP = Object.fromEntries(VE_CLASSES.map(c => [c.key, c]));

let veState = {enabled: true, engine: "edge", auto_react: true, speak_reply: true, edge_ready: false, busy: false};
let veBoardBusy = false;
let veMicActive = false;
let veAudioCtx = null;
let veMediaStream = null;
let veProcessor = null;
let veZeroGain = null;
let veMicTimer = null;
let veMicInFlight = false;
const VE_RING_CAP = 16000 * 3;
let veRing = new Float32Array(VE_RING_CAP);
let veRingPos = 0;
let veRingFilled = 0;

function renderVoiceEmotion(ve) {
  if (!ve) return;
  if (ve.enabled !== undefined) veState.enabled = Boolean(ve.enabled);
  if (ve.engine) veState.engine = ve.engine;
  if (ve.auto_react !== undefined) veState.auto_react = Boolean(ve.auto_react);
  if (ve.speak_reply !== undefined) veState.speak_reply = Boolean(ve.speak_reply);
  if (ve.edge_ready !== undefined) veState.edge_ready = Boolean(ve.edge_ready);
  veState.busy = Boolean(ve.busy);

  const mm = ve.model_meta || {};
  const sz = mm.size_mb ? `${Number(mm.size_mb).toFixed(2)}MB` : "8.49MB";
  const badge = document.getElementById("veEngineBadge");
  if (badge) {
    if (veState.engine === "gx10") {
      badge.textContent = "GX10 WavLM GPU";
      badge.style.color = "var(--ok)";
    } else if (veState.engine === "auto") {
      badge.textContent = `自动协同 · GX10 / ${sz} ONNX`;
      badge.style.color = "var(--ok)";
    } else {
      badge.textContent = veState.edge_ready ? `${sz} 离线 ONNX` : "ONNX 待就绪";
      badge.style.color = veState.edge_ready ? "var(--ok)" : "var(--amber)";
    }
  }
  const sub = document.getElementById("veModelSub");
  if (sub && mm.model_file) {
    const acc = mm.accuracy ? ` · ${(Number(mm.accuracy) * 100).toFixed(1)}% acc` : "";
    const ms = mm.avg_ms ? ` · ~${Math.round(Number(mm.avg_ms))}ms` : "";
    sub.textContent = `${mm.model_file} (${sz}${acc}${ms}) · 7 类车载情绪离线识别与团子联动`;
  }

  const sel = document.getElementById("veEngineSel");
  if (sel && document.activeElement !== sel && veState.engine) {
    sel.value = veState.engine;
  }
  const arBtn = document.getElementById("veAutoReactBtn");
  if (arBtn) {
    arBtn.textContent = veState.auto_react ? "自动表情联动：开" : "自动表情联动：关";
    arBtn.className = veState.auto_react ? "sm ok" : "sm ghost";
  }
  const spBtn = document.getElementById("veSpeakReplyBtn");
  if (spBtn) {
    spBtn.textContent = veState.speak_reply ? "喇叭语音回应：开" : "喇叭语音回应：关";
    spBtn.className = veState.speak_reply ? "sm ok" : "sm ghost";
  }

  const r = ve.last_result;
  if (r && r.emotion) {
    const meta = VE_MAP[r.emotion] || {zh: r.zh_label || r.emotion, pill: "", color: "var(--inv-bg)"};
    const confPct = r.confidence !== undefined ? `${(Number(r.confidence) * 100).toFixed(0)}%` : "--%";
    const pill = document.getElementById("veEmoPill");
    if (pill) {
      pill.textContent = `${r.zh_label || meta.zh} · ${confPct}`;
      pill.className = "ve-pill" + (meta.pill ? " " + meta.pill : "");
    }
    const emoMeta = document.getElementById("veEmoMeta");
    if (emoMeta) {
      const ms = r.latency_ms !== undefined ? `${Math.round(Number(r.latency_ms))}ms` : "--ms";
      const eng = r.engine || veState.engine || "edge";
      emoMeta.textContent = `耗时 ${ms} · 引擎 ${eng}${r.triggered ? " · 已触发联动" : ""}`;
    }
    const stTag = document.getElementById("veEmoStateTag");
    if (stTag) {
      const tst = (r.tuanzi_state || "idle").toUpperCase();
      stTag.textContent = r.esp_cmd ? `TUANZI: ${tst} · ESP: ${r.esp_cmd}` : `TUANZI: ${tst}`;
    }
    const q = document.getElementById("veReplyQuote");
    if (q && r.reply_text) {
      q.textContent = `「${r.reply_text}」`;
    }

    const probs = r.probs || {};
    let topKey = r.emotion;
    let topVal = -1;
    for (const c of VE_CLASSES) {
      const p = Number(probs[c.key] || 0);
      if (p > topVal) { topVal = p; topKey = c.key; }
    }
    for (const c of VE_CLASSES) {
      const p = Math.max(0, Math.min(1, Number(probs[c.key] || 0)));
      const bar = document.getElementById("veBar_" + c.key);
      const pct = document.getElementById("vePct_" + c.key);
      const row = document.getElementById("veRow_" + c.key);
      const isTop = (c.key === topKey && topVal > 0);
      if (bar) {
        bar.style.width = `${(p * 100).toFixed(1)}%`;
        bar.style.background = isTop ? c.color : "#4c5668";
      }
      if (pct) pct.textContent = `${(p * 100).toFixed(1)}%`;
      if (row) row.classList.toggle("top", isTop);
    }
  }
}

async function saveVoiceEmotionCfg(patch) {
  const res = await doPost("/api/v1/voice_emotion/config", patch, "声音情绪配置");
  if (res && (res.voice_emotion || res.engine)) {
    renderVoiceEmotion(res.voice_emotion || res);
  }
}

function toggleVeFlag(flag) {
  const nextVal = !veState[flag];
  veState[flag] = nextVal;
  saveVoiceEmotionCfg({[flag]: nextVal});
}

async function runEmotionDemo(sample) {
  const label = (VE_MAP[sample] && VE_MAP[sample].zh) || sample;
  toast(`正在分析真声样本：${label}...`);
  const res = await doPost("/api/v1/voice_emotion/demo", {sample, speak: veState.speak_reply}, `情绪样本:${label}`);
  if (res && res.voice_emotion) renderVoiceEmotion(res.voice_emotion);
  else if (res && (res.result || res.last_result)) renderVoiceEmotion({last_result: res.result || res.last_result});
}

async function runBoardMicEmotion() {
  if (veBoardBusy) return;
  veBoardBusy = true;
  const btn = document.getElementById("veBoardMicBtn");
  const st = document.getElementById("veMicStatus");
  if (btn) { btn.disabled = true; btn.textContent = "松果麦录 3 秒感知中..."; }
  if (st) st.textContent = "正在通过松果板载麦克风采集 3.0s 音频...";
  try {
    const res = await doPost("/api/v1/voice_emotion/mic_scan", {duration_sec: 3.0, speak: veState.speak_reply}, "松果麦感知");
    if (res && res.voice_emotion) renderVoiceEmotion(res.voice_emotion);
    else if (res && (res.result || res.last_result)) renderVoiceEmotion({last_result: res.result || res.last_result});
    if (st) st.textContent = "松果麦 3.0s 感知完成";
  } finally {
    veBoardBusy = false;
    if (btn) { btn.disabled = false; btn.textContent = "松果麦录 3 秒感知"; }
  }
}

function veDownsampleTo16k(input, srcRate) {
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

function veEncodeWav16k(samples) {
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

function veUint8ToBase64(bytes) {
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

function veSnapshotRing() {
  if (veRingFilled < 19200) return null;
  const out = new Float32Array(veRingFilled);
  if (veRingFilled < VE_RING_CAP) {
    out.set(veRing.subarray(0, veRingFilled));
  } else {
    const first = VE_RING_CAP - veRingPos;
    out.set(veRing.subarray(veRingPos), 0);
    out.set(veRing.subarray(0, veRingPos), first);
  }
  return out;
}

function stopBrowserMicEmotion(silent=false) {
  veMicActive = false;
  veMicInFlight = false;
  if (veMicTimer) { clearInterval(veMicTimer); veMicTimer = null; }
  if (veProcessor) { try { veProcessor.disconnect(); } catch (e) {} veProcessor = null; }
  if (veZeroGain) { try { veZeroGain.disconnect(); } catch (e) {} veZeroGain = null; }
  if (veMediaStream) { try { veMediaStream.getTracks().forEach(t => t.stop()); } catch (e) {} veMediaStream = null; }
  if (veAudioCtx) { try { veAudioCtx.close(); } catch (e) {} veAudioCtx = null; }
  const btn = document.getElementById("veBrowserMicBtn");
  const st = document.getElementById("veMicStatus");
  if (btn) { btn.textContent = "电脑/手机麦持续监听"; btn.className = ""; }
  if (st && !silent) st.textContent = "已停止浏览器麦克风监听";
}

async function toggleBrowserMicEmotion() {
  if (veMicActive) {
    stopBrowserMicEmotion();
    toast("已停止电脑/手机麦持续监听");
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast("当前 HTTP 局域网环境浏览器禁用了本机麦，请直接使用「松果麦录 3 秒感知」（纯 HTTP 可用）", true);
    const st = document.getElementById("veMicStatus");
    if (st) st.textContent = "提示：HTTP 局域网无法调用浏览器麦，请点左侧「松果麦录 3 秒感知」";
    return;
  }
  try {
    veMediaStream = await navigator.mediaDevices.getUserMedia({audio: true});
    const AC = window.AudioContext || window.webkitAudioContext;
    veAudioCtx = new AC();
    if (veAudioCtx.state === "suspended") await veAudioCtx.resume();
    const src = veAudioCtx.createMediaStreamSource(veMediaStream);
    veProcessor = veAudioCtx.createScriptProcessor(4096, 1, 1);
    veZeroGain = veAudioCtx.createGain();
    veZeroGain.gain.value = 0;
    veRing = new Float32Array(VE_RING_CAP);
    veRingPos = 0;
    veRingFilled = 0;

    veProcessor.onaudioprocess = (ev) => {
      if (!veMicActive) return;
      const pcm16k = veDownsampleTo16k(ev.inputBuffer.getChannelData(0), veAudioCtx.sampleRate);
      for (let i = 0; i < pcm16k.length; i++) {
        veRing[veRingPos] = pcm16k[i];
        veRingPos = (veRingPos + 1) % VE_RING_CAP;
        if (veRingFilled < VE_RING_CAP) veRingFilled++;
      }
    };
    src.connect(veProcessor);
    veProcessor.connect(veZeroGain);
    veZeroGain.connect(veAudioCtx.destination);

    veMicActive = true;
    const btn = document.getElementById("veBrowserMicBtn");
    const st = document.getElementById("veMicStatus");
    if (btn) { btn.textContent = "停止麦监听 (● LIVE)"; btn.className = "ok"; }
    if (st) st.textContent = "持续监听中：16kHz 滚动 3.0s 窗口，每 2.2s 推送一次分析...";
    toast("已开启浏览器麦克风持续情绪监听（每 2.2s 分析）");

    veMicTimer = setInterval(async () => {
      if (!veMicActive || veMicInFlight) return;
      const snap = veSnapshotRing();
      if (!snap) return;
      veMicInFlight = true;
      try {
        const wavB64 = veUint8ToBase64(veEncodeWav16k(snap));
        const res = await fetch("/api/v1/voice_emotion/analyze", {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({wav_base64: wavB64, speak: veState.speak_reply})
        });
        const data = await res.json();
        if (data && data.voice_emotion) renderVoiceEmotion(data.voice_emotion);
        else if (data && (data.result || data.last_result)) renderVoiceEmotion({last_result: data.result || data.last_result});
      } catch (e) {
        // Keep streaming silently on transient hiccup
      } finally {
        veMicInFlight = false;
      }
    }, 2200);
  } catch (e) {
    stopBrowserMicEmotion(true);
    toast("无法打开浏览器麦克风，请改用「松果麦录 3 秒感知」（纯 HTTP 免权限）", true);
    const st = document.getElementById("veMicStatus");
    if (st) st.textContent = "浏览器麦权限受限或非 HTTPS，请点左侧「松果麦录 3 秒感知」";
  }
}

loadSettingsOnce();
loadMcpHub();
loadCameraInfo();
loadDebugMediaGallery(false);
refreshState();
setInterval(refreshState, 750);
</script>
</body>
</html>
"""
