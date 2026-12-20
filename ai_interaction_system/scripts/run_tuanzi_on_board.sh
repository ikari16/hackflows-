#!/usr/bin/env bash
# 一键进入「松果 2.4 寸全中文触屏 + 板端 NPU 离线自定义唤醒词(默认「团子」) + O5 实时语音 + StarCone 8工具伴侣」展演模式
set -euo pipefail

# 兼容 systemd-run / 开机自启 / 桌面非登录 Shell，补全 MaixPy / AX630C 动态库路径
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/opt/bin:/opt/usr/bin:/opt/scripts:/soc/bin:/soc/scripts:${PATH:-}"
export LD_LIBRARY_PATH="/usr/local/lib:/usr/lib:/opt/lib:/opt/usr/lib:/soc/lib:${LD_LIBRARY_PATH:-}"

STAR_DIR="/root/starcone"

echo "[1/5] 停止 launcher.service 与旧进程，彻底释放屏幕、触摸与麦克风句柄..."
systemctl stop launcher.service 2>/dev/null || true
pkill -x "launcher_daemon" 2>/dev/null || true
pkill -x "launcher" 2>/dev/null || true
pkill -f "[s]tarcone_voice_manager.py" 2>/dev/null || true
pkill -f "[s]tarcone_voice_emotion_daemon.py" 2>/dev/null || true
pkill -f "[s]tarcone_kws_worker.py" 2>/dev/null || true
pkill -x "o5-harness-rs" 2>/dev/null || true
pkill -f "[f]eeder_camera.py" 2>/dev/null || true
pkill -f "[f]eeder_display.py" 2>/dev/null || true
pkill -f "[s]tarcone_display_feeder.py" 2>/dev/null || true
pkill -f "[s]tarcone_cam_streamer.py" 2>/dev/null || true
pkill -f "map_omni_cam2/main.py" 2>/dev/null || true
pkill -f "[p]ineacam_face_display.py" 2>/dev/null || true
pkill -f "[s]tart_car_node.py" 2>/dev/null || true
sleep 1.5

echo "[2/5] 生成防吞字(gateTailMs=1800/duck=0/linear-AEC)的 /root/o5_config.json 与无头配置（注入 9 个车载与四皮肤工具）..."
python3 "${STAR_DIR}/scripts/setup_pineacam_o5.py" --volume 48 --input-volume 60
amixer -c 0 sset 'DAC MUTE' off >/dev/null 2>&1 || true
amixer -c 0 sset 'TX LEFT ANA GAIN' 49 >/dev/null 2>&1 || true
amixer -c 0 sset 'TX RIGHT ANA GAIN' 49 >/dev/null 2>&1 || true
amixer -c 0 sset 'TX LEFT DIG GAIN' 34 >/dev/null 2>&1 || true
amixer -c 0 sset 'TX RIGHT DIG GAIN' 34 >/dev/null 2>&1 || true

echo "[3/5] 启动最新 StarCone 伴侣服务（8080 唤醒词/工具网关 + 8090 网页设置与四皮肤屏）..."
nohup python3 "${STAR_DIR}/scripts/start_car_node.py" --harness-companion --esp32 native > /tmp/starcone.log 2>&1 < /dev/null &
sleep 2

echo "[4/5] 点亮松果 2.4 寸全中文触屏控制台 (团子 / 灭霸 / 奶蛙 / 塔菲)..."
nohup python3 "${STAR_DIR}/scripts/pineacam_face_display.py" > /tmp/face_display.log 2>&1 < /dev/null &
sleep 2

echo "[5/5] 启动板端 NPU 自定义语音唤醒词调度器（默认唤醒词「团子」，命中即无缝接通 O5 实时语音）..."
nohup python3 "${STAR_DIR}/scripts/starcone_voice_manager.py" > /tmp/voice_manager.log 2>&1 < /dev/null &
sleep 4

echo "=== 运行进程检查 ==="
ps aux | grep -iE "start_car_node|starcone_voice_manager|starcone_kws_worker|o5-harness-rs|pineacam_face_display" | grep -v grep || true
echo "=== 屏幕日志 ==="
cat /tmp/face_display.log || true
echo "=== NPU 唤醒词调度日志 ==="
cat /tmp/voice_manager.log || true
