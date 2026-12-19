#!/usr/bin/env bash
# 一键退出四皮肤唤醒词展演模式，恢复松果 CAM 原厂桌面首页
set -euo pipefail
pkill -f "[p]ineacam_face_display.py" 2>/dev/null || true
pkill -f "[s]tarcone_voice_manager.py" 2>/dev/null || true
pkill -f "[s]tarcone_kws_worker.py" 2>/dev/null || true
pkill -x "o5-harness-rs" 2>/dev/null || true
pkill -f "[f]eeder_camera.py" 2>/dev/null || true
sleep 1
systemctl start launcher.service
echo "[OK] 已通过 systemd 恢复松果 CAM 原厂桌面首页！"
