#!/usr/bin/env bash
# 在松果 CAM (MaixCAM2) 原厂桌面注册「星果副驾」一键启动图标 (/maixapp/apps/starcone_copilot/)
# 完全遵守官方板端规范，不修改 /maixapp/modelbest/ OTA 目录。
# 用法（在松果板端执行）：
#   bash /root/starcone/scripts/install_pineacam_app.sh
# 可选：加 --autostart 同时开启开机自动启动星果副驾（仍可在屏幕「控制->返回原厂桌面」随时退回系统桌面）
set -euo pipefail

STAR_DIR="/root/starcone"
APP_DIR="/maixapp/apps/starcone_copilot"
AUTOSTART="0"
if [[ "${1:-}" == "--autostart" ]]; then
  AUTOSTART="1"
fi

echo "[1/4] 创建官方桌面应用目录: ${APP_DIR}"
mkdir -p "${APP_DIR}/assets"

echo "[2/4] 生成 128x128 哑光黑曜石「星果副驾」桌面图标..."
python3 - <<'PY'
from pathlib import Path
src = Path("/root/starcone/assets/skins/tuanzi/happy.png")
dst = Path("/maixapp/apps/starcone_copilot/assets/icon.png")

done = False
try:
    from PIL import Image, ImageDraw  # type: ignore
    im = Image.open(src).convert("RGBA")
    bg = Image.new("RGBA", (128, 128), (11, 12, 14, 255))
    im.thumbnail((116, 116), Image.LANCZOS)
    ox = (128 - im.width) // 2
    oy = (128 - im.height) // 2
    bg.paste(im, (ox, oy), im)
    # 极简 1px 哑光边框
    draw = ImageDraw.Draw(bg)
    draw.rectangle((1, 1, 126, 126), outline=(55, 62, 74, 255), width=2)
    bg.convert("RGB").save(dst, "PNG")
    done = True
    print("[OK] 已使用 PIL 生成 128x128 图标:", dst)
except Exception as exc:
    print("[INFO] PIL 不可用，尝试 MaixPy image:", exc)

if not done:
    try:
        from maix import image as mx_image  # type: ignore
        img = mx_image.load(str(src))
        if img.width() == 240 and img.height() == 320:
            img = img.crop(0, 40, 240, 240)
        img = img.resize(128, 128)
        img.save(str(dst))
        done = True
        print("[OK] 已使用 MaixPy 生成 128x128 图标:", dst)
    except Exception as exc:
        print("[WARN] MaixPy 图标生成失败，直接复制原图:", exc)
        import shutil
        shutil.copyfile(src, dst)
PY

echo "[3/4] 写入 app.yaml 与免 SSH 一键拉起入口 main.py..."
cat > "${APP_DIR}/app.yaml" <<'YAML'
id: starcone_copilot
name: StarCone Co-Pilot
name[zh]: 星果副驾
version: 2.2.0
icon: assets/icon.png
author: StarCone Team
desc: Gasoline Car AI Action Co-Pilot
desc[zh]: 燃油车 AI 行动副驾
files:
  app.yaml: app.yaml
  assets: assets
  main.py: main.py
YAML

cat > "${APP_DIR}/main.py" <<'PY'
"""松果 CAM 原厂桌面「星果副驾」一键启动器。
点击桌面图标后，脱离 launcher 进程组并在后台启动完整的星果副驾服务：
  - StarCone 8080/8090 核心网关 + 手机车主伴侣页 (/app) + 专业调试台 (/debug)
  - 2.4 寸极简 OLED 主屏 + 二级触控台 (pineacam_face_display.py)
  - AX630C NPU 离线自定义唤醒词「团子」+ O5 实时语音调度器
"""

import shutil
import subprocess
import sys
import time


def main() -> None:
    log_path = "/tmp/starcone_desktop_launch.log"
    # 已在运行则直接退出，防止图标连点/双图标并发拉起两套服务（447MB 内存会被耗尽冻屏）
    try:
        import urllib.request

        with urllib.request.urlopen("http://127.0.0.1:8080/health", timeout=0.6) as r:
            if int(getattr(r, "status", 200)) == 200:
                sys.exit(0)
    except SystemExit:
        raise
    except Exception:
        pass
    run_sh = "/root/starcone/scripts/run_tuanzi_on_board.sh"
    systemd_run = shutil.which("systemd-run")
    launched = False
    if systemd_run:
        unit = f"starcone-desktop-{int(time.time())}"
        res = subprocess.run(
            [
                systemd_run,
                "--no-block",
                "--collect",
                "-p",
                "KillMode=none",
                f"--unit={unit}",
                "/bin/bash",
                "-c",
                f"/bin/bash {run_sh} > {log_path} 2>&1",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3.0,
            check=False,
        )
        launched = res.returncode == 0
    if not launched:
        with open(log_path, "wb") as log_f:
            subprocess.Popen(
                ["/bin/bash", run_sh],
                stdout=log_f,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
    # 稍候 0.4s 让脚本脱离并开始接管屏幕，随后干净退出释放 launcher 槽位
    time.sleep(0.4)
    sys.exit(0)


if __name__ == "__main__":
    main()
PY

echo "[4/4] 刷新松果系统桌面应用注册表 (gen_app_info.py)..."
if [[ -f "/maixapp/apps/gen_app_info.py" ]]; then
  python3 /maixapp/apps/gen_app_info.py
  echo "[OK] 已写入 /maixapp/apps/app.info，桌面图标「星果副驾」注册完成！"
else
  echo "[WARN] 未检测到 /maixapp/apps/gen_app_info.py（可能不在松果板端环境）"
fi

if [[ "${AUTOSTART}" == "1" ]]; then
  echo "[OPTIONAL] 正在配置开机自动启动 systemd 服务 (starcone-copilot.service)..."
  cat > /etc/systemd/system/starcone-copilot.service <<'UNIT'
[Unit]
Description=StarCone Gasoline Car AI Co-Pilot
After=network-online.target multi-user.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStartPre=/bin/sleep 6
ExecStart=/bin/bash /root/starcone/scripts/run_tuanzi_on_board.sh

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable starcone-copilot.service
  echo "[OK] 已启用开机自动启动星果副驾！（若需取消：systemctl disable starcone-copilot.service）"
fi
