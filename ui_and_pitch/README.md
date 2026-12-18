# 屏幕 UI 动效、路演剧本与 PPT 素材工作区（成员5：济宁下小雨）

## 1. 屏幕表情 UI 快速迭代方式
* 屏幕前端页面直接位于 [`ai_interaction_system/robot_ai/pinecone/ui_server.py`](../ai_interaction_system/robot_ai/pinecone/ui_server.py) 的 `FACE_HTML` 中，访问 `http://<松果IP>:8090/face` 即可全屏预览；
* 只需关注 10 种 `emotion`（`neutral / happy / curious / thinking / shy / proud / dizzy / sleepy / surprised / alert`）与 9 种 `state` 的视觉样式打磨，所有数据同步已由后端自动完成。

## 2. PPT 核心素材直取目录
* 市场竞品对比表（极氪 EVA / CAMI o2 / 70迈 / Meta Muse）、¥399~¥499 低成本 BOM 账本与 **3+1 项专利布局** 直接取自：[`docs/PRODUCT_STRATEGY_AND_PATENTS.md`](../docs/PRODUCT_STRATEGY_AND_PATENTS.md)
* 四幕路演黄金剧本直接取自：[`docs/TEAM_WORKFLOW_AND_HANDOFF.md`](../docs/TEAM_WORKFLOW_AND_HANDOFF.md)

## 3. 比赛现场无线保底操作台
* 提前在手机浏览器收藏 `http://<松果IP>:8090/director`，现场若因嘈杂导致麦克风拾音受影响，可在台下静默一键触发四幕核心演示（含远距路障预警、Muse 授权执行、熄火下车提醒）。
