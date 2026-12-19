#!/usr/bin/env bash
# 一键把 StarCone 车端服务部署到松果 CAM (默认 10.33.59.1，默认密码 sipeed)
# 用法: bash scripts/deploy_to_pineacam.sh [板子IP]

set -euo pipefail

BOARD_IP="${1:-10.33.59.1}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REMOTE_DIR="/root/starcone"
LOCAL_TAR="/tmp/starcone_deploy_$$.tar.gz"

trap 'rm -f "$LOCAL_TAR"' EXIT

echo "============================================================"
echo " 正在打包并同步 StarCone 到松果 CAM (root@${BOARD_IP}:${REMOTE_DIR})"
echo " 提示：下面会提示两次密码（上传 + 解压），均输入 sipeed"
echo "============================================================"

COPYFILE_DISABLE=1 tar -C "$APP_DIR" \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='cache' \
  --exclude='models' \
  --exclude='config/runtime_profile.json' \
  --exclude='config/reminders.json' \
  --exclude='.DS_Store' \
  -czf "$LOCAL_TAR" .

echo "[1/3] 打包完成 ($(du -h "$LOCAL_TAR" | awk '{print $1}'))，正在上传..."

SSH_OPTS=(
  -o StrictHostKeyChecking=no
  -o UserKnownHostsFile=/dev/null
  -o PubkeyAuthentication=no
  -o PreferredAuthentications=password,keyboard-interactive
)

scp -O "${SSH_OPTS[@]}" "$LOCAL_TAR" "root@${BOARD_IP}:/tmp/starcone_deploy.tar.gz"

echo "[2/3] 上传完成，正在板端解压到 ${REMOTE_DIR} ..."
ssh "${SSH_OPTS[@]}" "root@${BOARD_IP}" "mkdir -p ${REMOTE_DIR} && tar -xzf /tmp/starcone_deploy.tar.gz -C ${REMOTE_DIR} && rm -f /tmp/starcone_deploy.tar.gz && ls -la ${REMOTE_DIR}"

echo ""
echo "[OK] 同步成功！请切到你的 iTerm2 (root@${BOARD_IP}) 执行下一步："
echo "  1) 确保已在松果屏幕首页退出 O5 Harness，并完成联网与扫码绑定 MAP 平台；"
echo "  2) 生成 /root/o5_config.json（注入 8 个车载与四皮肤自定义 HTTP 工具）："
echo "     python3 ${REMOTE_DIR}/scripts/setup_pineacam_o5.py"
echo "  3) 启动 StarCone 伴侣服务（与 O5 Harness 零外设冲突）："
echo "     python3 ${REMOTE_DIR}/scripts/start_car_node.py --harness-companion --esp32 simulator"
echo "  4) 电脑浏览器打开四皮肤动态联动大屏: http://${BOARD_IP}:8090/tuanzi"
