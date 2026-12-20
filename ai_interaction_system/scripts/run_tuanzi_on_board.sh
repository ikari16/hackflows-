#!/usr/bin/env bash
# 一键进入「松果 2.4 寸全中文触屏 + 板端 NPU 离线自定义唤醒词(默认「团子」) + O5 实时语音 + StarCone 8工具伴侣」展演模式
set -euo pipefail

# 兼容 systemd-run / 开机自启 / 桌面非登录 Shell，补全 MaixPy / AX630C 动态库路径
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/opt/bin:/opt/usr/bin:/opt/scripts:/soc/bin:/soc/scripts:${PATH:-}"
export LD_LIBRARY_PATH="/usr/local/lib:/usr/lib:/opt/lib:/opt/usr/lib:/soc/lib:${LD_LIBRARY_PATH:-}"

STAR_DIR="/root/starcone"

# ---- 单实例启动锁：图标连点 / 同时点 O5 Harness 与星果副驾时，第二次启动立即退出，避免并发拉起两套服务耗尽 447MB 内存 ----
LOCK_FILE="/tmp/starcone_launch.lock"
LOCK_DIR="/tmp/starcone_launch.lock.d"
if command -v flock >/dev/null 2>&1; then
  # fd 9 会被后台服务继承：锁持续到整套服务退出（restore_launcher.sh 杀进程即释放）
  exec 9>"${LOCK_FILE}"
  if ! flock -n 9; then
    echo "[lock] 星果副驾已在启动/运行中，本次启动请求忽略。"
    exit 0
  fi
else
  # 无 flock 时退化为 mkdir 原子锁 + 陈旧 PID 清理
  if ! mkdir "${LOCK_DIR}" 2>/dev/null; then
    old_pid="$(cat "${LOCK_DIR}/pid" 2>/dev/null || true)"
    if [ -n "${old_pid}" ] && kill -0 "${old_pid}" 2>/dev/null; then
      echo "[lock] 星果副驾已在启动/运行中，本次启动请求忽略。"
      exit 0
    fi
    rm -rf "${LOCK_DIR}"
    mkdir "${LOCK_DIR}" 2>/dev/null || { echo "[lock] 无法获取锁，退出"; exit 0; }
  fi
  echo "$$" > "${LOCK_DIR}/pid"
  trap 'rm -rf "${LOCK_DIR}"' EXIT
fi

mem_avail_mb() { awk '/^MemAvailable:/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 999; }
MEM_LOG="/tmp/starcone_mem.log"
log_mem() { { echo "--- $(date '+%F %T') $1 (MemAvailable=$(mem_avail_mb)MB)"; free -m 2>/dev/null || true; } >> "${MEM_LOG}" 2>&1 || true; }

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

# 启动前回收页缓存，并按可用内存决定是否进入精简模式（STARCONE_LITE=1）
sync || true
echo 1 > /proc/sys/vm/drop_caches 2>/dev/null || true
log_mem "before-launch"
if [ "$(mem_avail_mb)" -lt 90 ]; then
  echo "[mem] 可用内存 <90MB，启用 STARCONE_LITE=1 精简模式"
  export STARCONE_LITE=1
fi

echo "[2/5] 生成防吞字(gateTailMs=1800/duck=0/linear-AEC)的 /root/o5_config.json 与无头配置（注入 9 个车载与四皮肤工具）..."
python3 "${STAR_DIR}/scripts/setup_pineacam_o5.py" --volume 48 --input-volume 60
amixer -c 0 sset 'DAC MUTE' off >/dev/null 2>&1 || true
amixer -c 0 sset 'TX LEFT ANA GAIN' 49 >/dev/null 2>&1 || true
amixer -c 0 sset 'TX RIGHT ANA GAIN' 49 >/dev/null 2>&1 || true
amixer -c 0 sset 'TX LEFT DIG GAIN' 34 >/dev/null 2>&1 || true
amixer -c 0 sset 'TX RIGHT DIG GAIN' 34 >/dev/null 2>&1 || true

echo "[3/5] 启动最新 StarCone 伴侣服务（8080 唤醒词/工具网关 + 8090 网页设置与四皮肤屏）..."
nohup python3 "${STAR_DIR}/scripts/start_car_node.py" --harness-companion --esp32 native > /tmp/starcone.log 2>&1 < /dev/null 9>&- &
# 分阶段启动：等 8080 /health 就绪（最多 15s）再起屏幕与语音，避免多个 Python 同时加载峰值叠加
for _i in $(seq 1 30); do
  if curl -fsS -m 1 -o /dev/null http://127.0.0.1:8080/health 2>/dev/null \
     || python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=1)" 2>/dev/null; then
    break
  fi
  sleep 0.5
done
log_mem "after-car-node"

echo "[4/5] 点亮松果 2.4 寸全中文触屏控制台 (团子 / 灭霸 / 奶蛙 / 塔菲)..."
nohup python3 "${STAR_DIR}/scripts/pineacam_face_display.py" > /tmp/face_display.log 2>&1 < /dev/null 9>&- &
sleep 2
log_mem "after-face-display"

if [ "$(mem_avail_mb)" -lt 60 ]; then
  echo "[mem] 内存紧张，等待回收后再启动语音调度器..."
  export STARCONE_LITE=1
  sync || true
  echo 1 > /proc/sys/vm/drop_caches 2>/dev/null || true
  for _i in 1 2 3 4 5; do
    [ "$(mem_avail_mb)" -ge 60 ] && break
    sleep 2
  done
fi

echo "[5/5] 启动板端 NPU 自定义语音唤醒词调度器（默认唤醒词「团子」，命中即无缝接通 O5 实时语音）..."
nohup python3 "${STAR_DIR}/scripts/starcone_voice_manager.py" > /tmp/voice_manager.log 2>&1 < /dev/null 9>&- &
sleep 4
log_mem "after-voice-manager"

echo "=== 运行进程检查 ==="
ps aux | grep -iE "start_car_node|starcone_voice_manager|starcone_kws_worker|o5-harness-rs|pineacam_face_display" | grep -v grep || true
echo "=== 屏幕日志 ==="
cat /tmp/face_display.log || true
echo "=== NPU 唤醒词调度日志 ==="
cat /tmp/voice_manager.log || true
