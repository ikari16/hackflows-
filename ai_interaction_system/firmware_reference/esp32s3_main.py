"""StarCone 星果 · ESP32-S3 底层感知与灯效固件 (MicroPython V2.3 · 实机接线定版).

实机接线表：
  - MPU6050 / MPU6500: 3V3 / GND / AD0-GND(0x68) / SDA=GPIO8 / SCL=GPIO9
  - TCRT5000 红外接近: 3V3 / GND / OUT=GPIO7
  - KY-037 声音阈值:   3V3 / GND / DO=GPIO10 (可选 AO=GPIO4)
  - 松果 CAM UART2:    松果 U2T -> GPIO18(RX), 松果 U2R -> GPIO17(TX), GND 共地
  - 板载 RGB 灯:       GPIO48 / GPIO38 (+ 预留外接 WS2812 灯环 GPIO6)

通信协议：JSON Lines V2 (115200 8N1)，USB Serial 与松果 UART1 双通道同步镜像。
"""

import json
import math
import sys
import time
import uselect
from machine import ADC, I2C, Pin, UART
import neopixel

# ===== 引脚配置 =====
PIN_WS2812_EXT = 6
NUM_LEDS_EXT = 12
PIN_RGB_ONBOARD_A = 48
PIN_RGB_ONBOARD_B = 38
PIN_TCRT5000 = 7
PIN_I2C_SDA = 8
PIN_I2C_SCL = 9
PIN_KY037_DO = 10
PIN_KY037_AO = 4
PIN_PINECAM_RX = 18  # 接松果 U2T (TX)
PIN_PINECAM_TX = 17  # 接松果 U2R (RX)

# ===== 外设初始化 =====
uart_pine = UART(1, baudrate=115200, tx=Pin(PIN_PINECAM_TX), rx=Pin(PIN_PINECAM_RX), rxbuf=1024)
stdin_poll = uselect.poll()
stdin_poll.register(sys.stdin, uselect.POLLIN)

pin_tcrt = Pin(PIN_TCRT5000, Pin.IN)
pin_ky_do = Pin(PIN_KY037_DO, Pin.IN)
try:
    adc_ky_ao = ADC(Pin(PIN_KY037_AO))
    adc_ky_ao.atten(ADC.ATTN_11DB)
except Exception:
    adc_ky_ao = None

np_ext = neopixel.NeoPixel(Pin(PIN_WS2812_EXT, Pin.OUT), NUM_LEDS_EXT)
np_ob_a = neopixel.NeoPixel(Pin(PIN_RGB_ONBOARD_A, Pin.OUT), 1)
np_ob_b = neopixel.NeoPixel(Pin(PIN_RGB_ONBOARD_B, Pin.OUT), 1)

i2c = I2C(0, scl=Pin(PIN_I2C_SCL), sda=Pin(PIN_I2C_SDA), freq=100000)

# ===== 状态变量 =====
mpu_addr = 0x68
mpu_who = 0x00
mpu_ready = False
last_mpu_retry_ms = 0

cur_state = "IDLE"
cur_emotion = "neutral"
cur_face_cmd = "IDLE"
cur_skin = "tuanzi"
light_mode = "breathe"
target_r, target_g, target_b = 0, 180, 255
light_brightness = 70
light_period_ms = 1800

tcrt_idle = pin_tcrt.value()
tcrt_active = False
tcrt_hold_emitted = False
tcrt_start_ms = 0
last_tcrt_event_ms = 0

ky_idle = pin_ky_do.value()
last_sound_ms = 0
last_imu_shock_ms = 0

last_light_ms = 0
last_telemetry_ms = 0

# 发动机怠速微震动归零识别熄火
ema_ax, ema_ay, ema_az = 0.0, 0.0, 1.0
engine_running_seen = False
engine_active_since_ms = 0
engine_quiet_since_ms = 0

rx_buf_usb = ""
rx_buf_uart = ""


def emit_json(obj):
    line = json.dumps(obj) + "\n"
    try:
        sys.stdout.write(line)
    except Exception:
        pass
    try:
        uart_pine.write(line.encode("utf-8"))
    except Exception:
        pass


def init_mpu_universal():
    global mpu_addr, mpu_who
    for addr in (0x68, 0x69):
        try:
            who = i2c.readfrom_mem(addr, 0x75, 1)[0]
            if who in (0x68, 0x70, 0x71, 0x73, 0x98):
                mpu_addr = addr
                mpu_who = who
                # 唤醒芯片: PWR_MGMT_1 (0x6B) = 0x00
                i2c.writeto_mem(addr, 0x6B, b"\x00")
                time.sleep_ms(20)
                # 量程 ±4G: ACCEL_CONFIG (0x1C) = 0x08 (8192 LSB/g)
                i2c.writeto_mem(addr, 0x1C, b"\x08")
                return True
        except Exception:
            pass
    return False


def read_mpu_accel_g():
    if not mpu_ready:
        return None
    try:
        raw = i2c.readfrom_mem(mpu_addr, 0x3B, 6)
        rx = (raw[0] << 8) | raw[1]
        ry = (raw[2] << 8) | raw[3]
        rz = (raw[4] << 8) | raw[5]
        if rx >= 32768:
            rx -= 65536
        if ry >= 32768:
            ry -= 65536
        if rz >= 32768:
            rz -= 65536
        return (rx / 8192.0, ry / 8192.0, rz / 8192.0)
    except Exception:
        return None


def set_onboard(r, g, b):
    np_ob_a[0] = (r, g, b)
    np_ob_a.write()
    np_ob_b[0] = (r, g, b)
    np_ob_b.write()


def hsv_to_rgb(h, v):
    # h in [0, 360), v in [0, 255]
    h = h % 360
    sector = h // 60
    f = (h % 60) / 60.0
    p = 0
    q = int(v * (1.0 - f))
    t = int(v * f)
    if sector == 0:
        return (v, t, p)
    if sector == 1:
        return (q, v, p)
    if sector == 2:
        return (p, v, t)
    if sector == 3:
        return (p, q, v)
    if sector == 4:
        return (t, p, v)
    return (v, p, q)


def update_lights(now):
    global last_light_ms
    if time.ticks_diff(now, last_light_ms) < 33:
        return
    last_light_ms = now

    scale = light_brightness / 100.0

    if light_mode == "off":
        for i in range(NUM_LEDS_EXT):
            np_ext[i] = (0, 0, 0)
        np_ext.write()
        set_onboard(0, 0, 0)
        return

    if light_mode == "breathe":
        phase = (now % light_period_ms) / float(light_period_ms)
        wave = 0.20 + 0.80 * (0.5 * (1.0 - math.cos(2.0 * math.pi * phase)))
        scale *= wave
    elif light_mode == "blink":
        if (now // 260) % 2 == 1:
            scale = 0.08
    elif light_mode == "alert_brake":
        if (now // 120) % 2 == 1:
            scale = 0.05
    elif light_mode == "alert_hazard":
        phase_a = ((now // 140) % 2 == 0)
        c_red = (int(255 * scale), int(20 * scale), 0)
        c_yel = (int(255 * scale), int(170 * scale), 0)
        for i in range(NUM_LEDS_EXT):
            np_ext[i] = c_red if ((i % 2 == 0) == phase_a) else c_yel
        np_ext.write()
        set_onboard(*(c_red if phase_a else c_yel))
        return

    if light_mode == "rainbow":
        v = int(255 * scale)
        base_h = (now // 10) % 360
        for i in range(NUM_LEDS_EXT):
            np_ext[i] = hsv_to_rgb(base_h + i * (360 // NUM_LEDS_EXT), v)
        np_ext.write()
        set_onboard(*hsv_to_rgb(base_h, v))
        return

    if light_mode == "alert_brake":
        r, g, b = int(255 * scale), int(28 * scale), 0
    else:
        r, g, b = int(target_r * scale), int(target_g * scale), int(target_b * scale)

    for i in range(NUM_LEDS_EXT):
        np_ext[i] = (r, g, b)
    np_ext.write()
    set_onboard(r, g, b)


def handle_json_line(line):
    global cur_state, cur_emotion, cur_face_cmd, cur_skin
    global light_mode, target_r, target_g, target_b, light_brightness, light_period_ms
    try:
        doc = json.loads(line)
    except Exception:
        return
    if not isinstance(doc, dict):
        return

    seq = int(doc.get("seq", 0))
    msg_type = str(doc.get("type", "cmd"))

    if msg_type == "ping":
        emit_json({
            "v": 2,
            "ack": seq,
            "type": "ack",
            "ok": True,
            "mpu_ready": mpu_ready,
            "mpu_who": "0x%02X" % mpu_who,
            "i2c_scan": ["0x%02X" % a for a in i2c.scan()],
        })
        return

    if msg_type == "stop":
        cur_state = "IDLE"
        cur_emotion = "neutral"
        cur_face_cmd = "IDLE"
        light_mode = "breathe"
        target_r, target_g, target_b = 0, 180, 255
        emit_json({"v": 2, "ack": seq, "type": "ack", "ok": True})
        return

    if "state" in doc:
        cur_state = str(doc["state"])
    if "emotion" in doc:
        cur_emotion = str(doc["emotion"])
    if "face_cmd" in doc:
        cur_face_cmd = str(doc["face_cmd"])
    if "skin" in doc:
        cur_skin = str(doc["skin"])

    l = doc.get("light")
    if isinstance(l, dict):
        light_mode = str(l.get("mode", "solid"))
        b_val = int(l.get("brightness", 70))
        light_brightness = 0 if b_val < 0 else (85 if b_val > 85 else b_val)
        p_val = int(l.get("period_ms", 1800))
        light_period_ms = 150 if p_val < 150 else p_val
        rgb = l.get("rgb")
        if isinstance(rgb, list) and len(rgb) >= 3:
            target_r = int(rgb[0]) & 0xFF
            target_g = int(rgb[1]) & 0xFF
            target_b = int(rgb[2]) & 0xFF

    emit_json({"v": 2, "ack": seq, "type": "ack", "ok": True})


def poll_tcrt5000(now):
    global tcrt_active, tcrt_hold_emitted, tcrt_start_ms, last_tcrt_event_ms
    triggered = (pin_tcrt.value() != tcrt_idle)
    if triggered and not tcrt_active:
        tcrt_active = True
        tcrt_hold_emitted = False
        tcrt_start_ms = now
    elif triggered and tcrt_active:
        if (not tcrt_hold_emitted) and time.ticks_diff(now, tcrt_start_ms) >= 650 and time.ticks_diff(now, last_tcrt_event_ms) > 700:
            tcrt_hold_emitted = True
            last_tcrt_event_ms = now
            emit_json({"v": 2, "type": "event", "event": "touch", "data": {"pressed": True, "source": "tcrt5000_hold"}})
    elif (not triggered) and tcrt_active:
        dur = time.ticks_diff(now, tcrt_start_ms)
        tcrt_active = False
        if (not tcrt_hold_emitted) and 35 <= dur < 650 and time.ticks_diff(now, last_tcrt_event_ms) > 600:
            last_tcrt_event_ms = now
            emit_json({"v": 2, "type": "event", "event": "wave", "data": {"distance_mm": 80, "duration_ms": dur, "source": "tcrt5000"}})


def poll_ky037(now):
    global last_sound_ms
    triggered = (pin_ky_do.value() != ky_idle)
    if triggered and time.ticks_diff(now, last_sound_ms) > 550:
        last_sound_ms = now
        ao_val = adc_ky_ao.read() if adc_ky_ao is not None else 0
        if time.ticks_diff(now, last_imu_shock_ms) < 600:
            emit_json({"v": 2, "type": "event", "event": "sound_impact", "data": {"source": "ky037_mpu_fusion", "ao": ao_val}})
        else:
            emit_json({"v": 2, "type": "event", "event": "knock_clap", "data": {"source": "ky037", "ao": ao_val}})


def poll_driving_sensors(now):
    global last_telemetry_ms, mpu_ready, last_mpu_retry_ms
    global ema_ax, ema_ay, ema_az, last_imu_shock_ms
    global engine_running_seen, engine_active_since_ms, engine_quiet_since_ms

    if time.ticks_diff(now, last_telemetry_ms) < 100:
        return
    last_telemetry_ms = now

    if (not mpu_ready) and time.ticks_diff(now, last_mpu_retry_ms) > 3000:
        last_mpu_retry_ms = now
        mpu_ready = init_mpu_universal()

    roll_deg = 0.0
    pitch_deg = 0.0
    ax_g, ay_g, az_g = 0.0, 0.0, 1.0

    accel = read_mpu_accel_g()
    if accel is not None:
        ax_g, ay_g, az_g = accel
        roll_deg = math.atan2(ay_g, az_g) * 57.2958
        pitch_deg = math.atan2(-ax_g, math.sqrt(ay_g * ay_g + az_g * az_g)) * 57.2958

        jitter = abs(ax_g - ema_ax) + abs(ay_g - ema_ay) + abs(az_g - ema_az)
        ema_ax = ema_ax * 0.85 + ax_g * 0.15
        ema_ay = ema_ay * 0.85 + ay_g * 0.15
        ema_az = ema_az * 0.85 + az_g * 0.15

        if jitter > 0.70:
            last_imu_shock_ms = now

        if jitter > 0.035:
            engine_quiet_since_ms = 0
            if engine_active_since_ms == 0:
                engine_active_since_ms = now
            if time.ticks_diff(now, engine_active_since_ms) > 3000:
                engine_running_seen = True
        elif engine_running_seen and jitter < 0.012:
            if engine_quiet_since_ms == 0:
                engine_quiet_since_ms = now
            if time.ticks_diff(now, engine_quiet_since_ms) > 5000:
                engine_running_seen = False
                engine_active_since_ms = 0
                engine_quiet_since_ms = 0
                emit_json({"v": 2, "type": "event", "event": "engine_off", "data": {"reason": "imu_engine_vibration_stop"}})

    emit_json({
        "v": 2,
        "type": "telemetry",
        "data": {
            "distance_mm": 80 if tcrt_active else 800,
            "roll": round(roll_deg, 1),
            "pitch": round(pitch_deg, 1),
            "accel_x": round(ax_g, 2),
            "accel_y": round(ay_g, 2),
            "accel_z": round(az_g, 2),
            "mpu_ready": mpu_ready,
            "vbat": 5.0,
        },
    })


def pump_inputs():
    global rx_buf_usb, rx_buf_uart
    # 1. 松果 UART1 (/dev/ttyS2)
    if uart_pine.any():
        try:
            chunk = uart_pine.read().decode("utf-8", "ignore")
            rx_buf_uart += chunk
            while "\n" in rx_buf_uart:
                line, rx_buf_uart = rx_buf_uart.split("\n", 1)
                line = line.strip()
                if line.startswith("{"):
                    handle_json_line(line)
            if len(rx_buf_uart) > 512:
                rx_buf_uart = ""
        except Exception:
            rx_buf_uart = ""

    # 2. USB CDC (Mac 调试)
    while stdin_poll.poll(0):
        ch = sys.stdin.read(1)
        if not ch:
            break
        if ch == "\n":
            line = rx_buf_usb.strip()
            rx_buf_usb = ""
            if line.startswith("{"):
                handle_json_line(line)
        elif len(rx_buf_usb) < 512:
            rx_buf_usb += ch


def main():
    global mpu_ready
    time.sleep_ms(200)
    mpu_ready = init_mpu_universal()
    scan_hex = ["0x%02X" % a for a in i2c.scan()]
    emit_json({
        "v": 2,
        "type": "boot",
        "fw": "starcone_mp_v2.3",
        "mpu_ready": mpu_ready,
        "mpu_addr": "0x%02X" % mpu_addr,
        "mpu_who": "0x%02X" % mpu_who,
        "i2c_scan": scan_hex,
        "tcrt_idle": tcrt_idle,
        "ky_idle": ky_idle,
    })

    while True:
        now = time.ticks_ms()
        pump_inputs()
        update_lights(now)
        poll_tcrt5000(now)
        poll_ky037(now)
        poll_driving_sensors(now)
        time.sleep_ms(5)


if __name__ == "__main__":
    main()
