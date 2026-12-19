#!/usr/bin/env bash
# 一键把 StarCone 车端服务部署到松果 CAM (默认 10.33.59.1，默认密码 sipeed)
# 用法: bash scripts/deploy_to_pineacam.sh [板子IP]

set -euo pipefail

BOARD_IP="${1:-10.33.59.1}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REMOTE_DIR="/root/starcone"

echo "============================================================"
echo " 正在打包并同步 StarCone 到松果 CAM (root@${BOARD_IP}:${REMOTE_DIR})"
echo " 提示：如提示输入密码请输入 sipeed（建议先运行 ssh-copy-id 免密）"
echo "============================================================"

# 用 tar over ssh 避免依赖板端 rsync，自动剔除缓存与敏感配置
tar -C "$APP_DIR" \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='cache' \
  --exclude='models' \
  --exclude='config/runtime_profile.json' \
  --exclude='config/reminders.json' \
  --exclude='.DS_Store' \
  -czf - . | ssh -o StrictHostKeyChecking=no "root@${BOARD_IP}" "mkdir -p ${REMOTE_DIR} && tar -xzf - -C ${REMOTE_DIR}"

echo ""
echo "[OK] 同步完成！请切到你的 iTerm2 (root@${BOARD_IP}) 执行下一步："
echo "  1) 确保已在松果屏幕首页退出 O5 Harness，并完成扫码绑定 MAP 平台与联网；"
echo "  2) 生成 /root/o5_config.json（注入 7 个车载自定义 HTTP 工具与星果人设）："
echo "     python3 ${REMOTE_DIR}/scripts/setup_pineacam_o5.py"
echo "  3) 启动 StarCone 伴侣服务（与 O5 Harness 零硬件冲突）："
echo "     python3 ${REMOTE_DIR}/scripts/start_car_node.py --harness-companion --esp32 simulator"
echo "  4) 在松果屏幕上点开「O5 Harness」->「开始」，直接对话并测工具调用！"
