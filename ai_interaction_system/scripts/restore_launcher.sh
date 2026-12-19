#!/usr/bin/env bash
# 一键退出四皮肤触摸展演模式，恢复松果 CAM 原厂桌面首页（方便切 Wi-Fi 或进设置）
set -euo pipefail
pkill -f "pineacam_face_display.py" 2>/dev/null || true
pkill -x "o5-harness-rs" 2>/dev/null || true
pkill -f "feeder_camera.py" 2>/dev/null || true
sleep 1
systemctl start launcher.service
echo "[OK] 已通过 systemd 恢复松果 CAM 原厂桌面首页！"
