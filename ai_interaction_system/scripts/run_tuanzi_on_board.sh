#!/usr/bin/env bash
# 一键进入「松果 2.4 寸四皮肤触摸屏 + 无头 MiniCPM-o 5 实时语音视觉 + StarCone 8工具伴侣」展演模式
set -euo pipefail

O5_DIR="/maixapp/modelbest/current/apps/map_omni_cam2"
STAR_DIR="/root/starcone"

echo "[1/5] 停止 launcher.service 与旧进程，彻底释放 2.4 寸屏幕与触摸屏句柄..."
systemctl stop launcher.service 2>/dev/null || true
pkill -x "launcher_daemon" 2>/dev/null || true
pkill -x "launcher" 2>/dev/null || true
pkill -x "o5-harness-rs" 2>/dev/null || true
pkill -f "feeder_camera.py" 2>/dev/null || true
pkill -f "feeder_display.py" 2>/dev/null || true
pkill -f "starcone_display_feeder.py" 2>/dev/null || true
pkill -f "map_omni_cam2/main.py" 2>/dev/null || true
pkill -f "pineacam_face_display.py" 2>/dev/null || true
pkill -f "start_car_node.py" 2>/dev/null || true
sleep 1.5

echo "[2/5] 生成防误触近场+高清晰音量(92)的 /root/o5_config.json（注入 8 个车载与四皮肤工具）..."
python3 "${STAR_DIR}/scripts/setup_pineacam_o5.py" --volume 92 --input-volume 62
amixer -c 0 sset 'TX LEFT DIG GAIN' 28 >/dev/null 2>&1 || true
amixer -c 0 sset 'TX RIGHT DIG GAIN' 28 >/dev/null 2>&1 || true
amixer -c 0 sset 'RX LEFT ANA GAIN' 36 >/dev/null 2>&1 || true
amixer -c 0 sset 'RX RIGHT ANA GAIN' 36 >/dev/null 2>&1 || true
amixer -c 0 sset 'ADC MUTE' on >/dev/null 2>&1 || true

echo "[3/5] 启动最新 StarCone 伴侣服务（8080 工具网关 + 8090 四皮肤网页）..."
nohup python3 "${STAR_DIR}/scripts/start_car_node.py" --harness-companion --esp32 simulator > /tmp/starcone.log 2>&1 < /dev/null &
sleep 2

echo "[4/5] 启动无头 O5 Harness (MiniCPM-o 5 实时视频+语音+消回声门控，不占屏/不占触摸)..."
cd "${O5_DIR}"
nohup ./o5-harness-rs --headless --mode video --config /root/o5_config.json > /tmp/o5_headless.log 2>&1 < /dev/null &

echo "      等待摄像头与语音通道就绪 (5秒)..."
sleep 5

echo "[5/5] 点亮松果 2.4 寸原生四皮肤触摸屏 (团子 / 灭霸 / 奶蛙 / 塔菲)..."
nohup python3 "${STAR_DIR}/scripts/pineacam_face_display.py" > /tmp/face_display.log 2>&1 < /dev/null &
sleep 2

echo "=== 运行进程检查 ==="
ps aux | grep -iE "start_car_node|o5-harness-rs|feeder_camera|pineacam_face_display" | grep -v grep || true
echo "=== 屏幕日志 ==="
cat /tmp/face_display.log || true
echo "=== StarCone 网关日志 ==="
tail -n 10 /tmp/starcone.log || true
echo "=== 无头 O5 最新日志 ==="
tail -n 20 "${O5_DIR}/o5_harness_rs.log" || true
