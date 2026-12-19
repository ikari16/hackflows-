#!/usr/bin/env bash
# 一键把「松果本机离线路障模型 (ResNet50-V2 · 89.7MB)」+「设置页双引擎自由切换代码」刷入松果 CAM
# 改进：自动优先走 USB (10.33.59.1) 极速传输，带实时进度条，不再干等！
# 用法: bash scripts/install_edge_hazard_to_pineacam.sh [松果IP，默认自动检测 10.33.59.1 / 192.168.43.23]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REMOTE_DIR="/root/starcone"

if [ -n "${1:-}" ]; then
  BOARD_IP="$1"
elif ping -c 1 -W 1 10.33.59.1 >/dev/null 2>&1; then
  BOARD_IP="10.33.59.1"
else
  BOARD_IP="192.168.43.23"
fi

cd "$APP_DIR"

if [ ! -f "assets/edge_models/hazard_edge_v1.onnx" ]; then
  echo "[ERR] 未找到 assets/edge_models/hazard_edge_v1.onnx"
  exit 1
fi

echo "============================================================"
echo " 目标松果 IP: ${BOARD_IP} (优先 USB 10.33.59.1，其次 Wi-Fi 192.168.43.23)"
echo " 第 1 步：创建目录并上传 89.7MB 离线模型（有实时进度条，密码 sipeed）"
echo "============================================================"

SSH_OPTS=(-o StrictHostKeyChecking=no -o ConnectTimeout=5)

ssh "${SSH_OPTS[@]}" "root@${BOARD_IP}" "mkdir -p ${REMOTE_DIR}/assets/edge_models"
scp -O "${SSH_OPTS[@]}" \
  assets/edge_models/hazard_edge_v1.onnx \
  assets/edge_models/hazard_edge_v1.json \
  "root@${BOARD_IP}:${REMOTE_DIR}/assets/edge_models/"

echo "============================================================"
echo " 第 2 步：更新 3 个核心代码文件并重启车端服务"
echo "============================================================"
scp -O "${SSH_OPTS[@]}" \
  robot_ai/brain/hazard_detector.py \
  robot_ai/brain/fsm.py \
  "root@${BOARD_IP}:${REMOTE_DIR}/robot_ai/brain/"
scp -O "${SSH_OPTS[@]}" \
  robot_ai/pinecone/ui_server.py \
  "root@${BOARD_IP}:${REMOTE_DIR}/robot_ai/pinecone/"

ssh "${SSH_OPTS[@]}" "root@${BOARD_IP}" "
  for pid in \$(pgrep -f start_car_node.py || true); do
    [ \"\$pid\" != \"\$\$\" ] && kill \"\$pid\" 2>/dev/null || true
  done
  sleep 1
  nohup python3 ${REMOTE_DIR}/scripts/start_car_node.py --harness-companion --esp32 serial --serial-port /dev/ttyS2 > /tmp/starcone.log 2>&1 < /dev/null &
  sleep 3
  echo '=== 模型文件检查 ==='
  ls -lh ${REMOTE_DIR}/assets/edge_models/
  echo '=== 进程检查 ==='
  pgrep -af start_car_node.py || true
  echo '=== 启动日志最后 12 行 ==='
  tail -n 12 /tmp/starcone.log || true
"

echo ""
echo "[OK] 刷入完成！设置页地址: http://${BOARD_IP}:8090/settings"
