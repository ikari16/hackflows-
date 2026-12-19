#!/usr/bin/env bash
# 一键进入「松果 2.4 寸四皮肤表情屏 + 无头 MiniCPM-o 5 全模态语音视觉 + StarCone 8工具伴侣」展演模式
set -euo pipefail

O5_DIR="/maixapp/modelbest/current/apps/map_omni_cam2"
STAR_DIR="/root/starcone"

echo "[1/5] 清理旧的 O5 GUI 与桌面进程，释放 2.4 寸屏幕句柄..."
pkill -f "o5-harness-rs" 2>/dev/null || true
pkill -f "feeder_camera.py" 2>/dev/null || true
pkill -f "feeder_display.py" 2>/dev/null || true
pkill -f "map_omni_cam2/main.py" 2>/dev/null || true
pkill -f "pineacam_face_display.py" 2>/dev/null || true
pkill -f "launcher" 2>/dev/null || true
sleep 1

echo "[2/5] 写入 autoStartSession=true 的 8 工具 /root/o5_config.json..."
python3 "${STAR_DIR}/scripts/setup_pineacam_o5.py" --auto-start

echo "[3/5] 确认 StarCone 伴侣服务运行中..."
if ! pgrep -f "start_car_node.py" >/dev/null; then
  nohup python3 "${STAR_DIR}/scripts/start_car_node.py" --harness-companion --esp32 simulator > /tmp/starcone.log 2>&1 < /dev/null &
  sleep 2
fi

echo "[4/5] 启动无头 O5 Harness (MiniCPM-o 5 实时视频+语音+消回声，不占屏)..."
cd "${O5_DIR}"
nohup ./o5-harness-rs --headless --mode video --config /root/o5_config.json > /tmp/o5_headless.log 2>&1 < /dev/null &

echo "      等待摄像头初始化就绪 (5秒)..."
sleep 5

echo "[5/5] 点亮松果 2.4 寸原生四皮肤表情屏 (团子 / 灭霸 / 奶蛙 / 塔菲)..."
nohup python3 "${STAR_DIR}/scripts/pineacam_face_display.py" > /tmp/face_display.log 2>&1 < /dev/null &
sleep 2

echo "=== 运行进程检查 ==="
ps aux | grep -iE "start_car_node|o5-harness-rs|feeder_camera|pineacam_face_display" | grep -v grep
echo "=== 屏幕日志 ==="
cat /tmp/face_display.log || true
echo "=== 无头 O5 最新日志 ==="
tail -n 15 "${O5_DIR}/o5_harness_rs.log" || true
