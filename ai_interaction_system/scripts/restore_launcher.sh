#!/usr/bin/env bash
# 一键安全退出星果副驾全部后台服务，释放屏幕/镜头/麦克风，返回松果 CAM 默认开机原厂桌面
set -euo pipefail

pkill -f "[p]ineacam_face_display.py" 2>/dev/null || true
pkill -f "[s]tarcone_voice_manager.py" 2>/dev/null || true
pkill -f "[s]tarcone_kws_worker.py" 2>/dev/null || true
pkill -x "o5-harness-rs" 2>/dev/null || true
pkill -f "[s]tarcone_cam_streamer.py" 2>/dev/null || true
pkill -f "[f]eeder_camera.py" 2>/dev/null || true
pkill -f "[s]tarcone_display_feeder.py" 2>/dev/null || true
pkill -f "[s]tart_car_node.py" 2>/dev/null || true
sleep 1.2
# 释放单实例启动锁（flock 锁随服务进程退出自动释放；此处清理文件锁与 mkdir 兜底锁）
rm -rf /tmp/starcone_launch.lock.d /tmp/starcone_launch.lock /tmp/starcone_handoff.lock 2>/dev/null || true
systemctl start launcher.service 2>/dev/null || true
echo "[OK] 已退出星果副驾并返回松果 CAM 原厂开机桌面！"
