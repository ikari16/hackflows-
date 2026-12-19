/*
 * ESP32-S3 燃油车 AI 副驾底层感知与氛围灯固件 (V2.3 · 实机接线定版)
 * ---------------------------------------------------------------------------------
 * 实机接线表（已核对）：
 *   1. MPU6050 / MPU6500 (6560): 3V3 / GND / AD0-GND(0x68) / SDA=GPIO8 / SCL=GPIO9
 *        - 原生 I2C 免库驱动（兼容 WHO_AM_I 0x68/0x70/0x71/0x73）+ 开机总线扫描 + 断线重探
 *        - 10Hz 上报 telemetry（重力眼神 + 驾驶负荷门控 + 急刹锁存行车记录仪）
 *        - 发动机怠速微震动归零 5 秒自动上报 event: engine_off（零破线识别燃油车熄火）
 *   2. TCRT5000 红外接近/挥手传感器: 3V3 / GND / OUT=GPIO7
 *        - 开机自动校准静止电平；快速挥手(<600ms) -> event: wave（Muse 免视授权 / 迎宾）
 *        - 持续贴近/轻按(>=600ms) -> event: touch（摸头解压 / TOUCHED 表情）
 *   3. KY-037 声音阈值传感器: 3V3 / GND / DO=GPIO10（可选 AO=GPIO4）
 *        - 与 IMU 在 600ms 内同震 -> event: sound_impact（声振双模碰撞预警 + 自动锁存录像）
 *        - 单独敲台面/拍手 -> event: knock_clap（免触屏敲电子木鱼功德 +1）
 *   4. 松果 CAM 硬件串口直连 (UART2): 松果 U2T -> ESP32 GPIO18(RX), 松果 U2R -> ESP32 GPIO17(TX), GND 共地
 *        - 双串口同步镜像：USB Serial (接 Mac 调试) 与 Serial1 (接松果 /dev/ttyS2) 同时收发 JSON Lines V2！
 *   5. RGB 灯光：同时驱动板载 RGB (GPIO48 / GPIO38) 与预留外接灯环 (GPIO6)，30Hz 限频防干扰串口/I2C。
 */

#include <Arduino.h>
#include <ArduinoJson.h>
#include <Adafruit_NeoPixel.h>
#include <Wire.h>
#include <math.h>

// ===== 硬件启用开关（按当前实机接线默认全开） =====
#define ENABLE_MPU_IMU
#define ENABLE_TCRT5000
#define ENABLE_KY037
// #define ENABLE_VL53L0X  // 如后续外接 VL53L0X 激光测距，取消注释即可

#ifdef ENABLE_VL53L0X
#include <Adafruit_VL53L0X.h>
Adafruit_VL53L0X lox;
#endif

// ===== 实机引脚定义 =====
static const int PIN_WS2812_EXT    = 6;    // 预留外接灯环（当前空）
static const int NUM_LEDS_EXT      = 12;
static const int PIN_RGB_ONBOARD_A = 48;   // ESP32-S3 DevKitC-1 v1.0 板载 RGB
static const int PIN_RGB_ONBOARD_B = 38;   // ESP32-S3 DevKitC-1 v1.1 / 兼容板板载 RGB
static const int PIN_TCRT5000      = 7;    // TCRT5000 OUT
static const int PIN_I2C_SDA       = 8;    // MPU6050/6500 SDA
static const int PIN_I2C_SCL       = 9;    // MPU6050/6500 SCL
static const int PIN_KY037_DO      = 10;   // KY-037 DO
static const int PIN_KY037_AO      = 4;    // KY-037 AO（诊断用）
static const int PIN_PINECAM_RX    = 18;   // 接松果 U2T (TX)
static const int PIN_PINECAM_TX    = 17;   // 接松果 U2R (RX)

// MPU6050 / MPU6500 状态
static uint8_t mpuAddr = 0x68;
static uint8_t mpuWhoAmI = 0x00;
static bool mpuReady = false;
static uint32_t lastMpuRetryMs = 0;

// 下行协议同步状态
String curState   = "IDLE";
String curEmotion = "neutral";
String curFaceCmd = "IDLE";
String curSkin    = "tuanzi";
String lightMode  = "breathe";
uint8_t targetR = 0, targetG = 180, targetB = 255;
uint8_t lightBrightness = 70;
uint32_t lightPeriodMs  = 1800;

Adafruit_NeoPixel stripExt(NUM_LEDS_EXT, PIN_WS2812_EXT, NEO_GRB + NEO_KHZ800);
Adafruit_NeoPixel rgbOnboardA(1, PIN_RGB_ONBOARD_A, NEO_GRB + NEO_KHZ800);
Adafruit_NeoPixel rgbOnboardB(1, PIN_RGB_ONBOARD_B, NEO_GRB + NEO_KHZ800);

// 传感器状态与防抖
int tcrtIdleLevel = LOW;
bool tcrtActive = false;
bool tcrtHoldEmitted = false;
uint32_t tcrtStartMs = 0;
uint32_t lastTcrtEventMs = 0;

int kyIdleLevel = LOW;
uint32_t lastSoundMs = 0;
uint32_t lastImuShockMs = 0;

uint32_t lastLightMs = 0;
uint32_t lastTelemetryMs = 0;
uint32_t lastWaveMs = 0;
uint32_t lastProxMs = 0;

// 发动机怠速微震动归零识别熄火
float emaAx = 0.0f, emaAy = 0.0f, emaAz = 1.0f;
bool engineRunningSeen = false;
uint32_t engineActiveSinceMs = 0;
uint32_t engineQuietSinceMs = 0;

String rxBufUsb = "";
String rxBufUart = "";

int clampInt(int v, int lo, int hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

// 双串口镜像发送：USB (Mac 调试) + Serial1 (松果 /dev/ttyS2)
void emitLine(const String& line) {
  Serial.println(line);
  Serial1.println(line);
}

void sendAck(int seq, bool ok) {
  char buf[96];
  snprintf(buf, sizeof(buf), "{\"v\":2,\"ack\":%d,\"type\":\"ack\",\"ok\":%s}", seq, ok ? "true" : "false");
  emitLine(String(buf));
}

// ===== 通用原生 I2C 驱动：同时兼容 MPU6050 (0x68) 与 MPU6500/6560 (0x70) / MPU9250 (0x71) =====
bool initMpuUniversal() {
  uint8_t addrs[2] = {0x68, 0x69};
  for (int i = 0; i < 2; i++) {
    uint8_t a = addrs[i];
    Wire.beginTransmission(a);
    Wire.write(0x75);  // WHO_AM_I
    if (Wire.endTransmission(false) == 0 && Wire.requestFrom((int)a, 1) == 1) {
      uint8_t who = Wire.read();
      if (who == 0x68 || who == 0x70 || who == 0x71 || who == 0x73 || who == 0x98) {
        mpuAddr = a;
        mpuWhoAmI = who;
        // 唤醒芯片：PWR_MGMT_1 (0x6B) = 0x00
        Wire.beginTransmission(mpuAddr);
        Wire.write(0x6B);
        Wire.write(0x00);
        Wire.endTransmission(true);
        delay(20);
        // 加速度量程 ±4G：ACCEL_CONFIG (0x1C) = 0x08 (8192 LSB/g)
        Wire.beginTransmission(mpuAddr);
        Wire.write(0x1C);
        Wire.write(0x08);
        Wire.endTransmission(true);
        return true;
      }
    }
  }
  return false;
}

String scanI2cSummary() {
  String found = "";
  for (uint8_t addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      if (found.length() > 0) found += ",";
      char hexBuf[8];
      snprintf(hexBuf, sizeof(hexBuf), "0x%02X", addr);
      found += hexBuf;
    }
  }
  return found.length() > 0 ? found : "none";
}

bool readMpuAccelG(float& axG, float& ayG, float& azG) {
  if (!mpuReady) return false;
  Wire.beginTransmission(mpuAddr);
  Wire.write(0x3B);  // ACCEL_XOUT_H
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)mpuAddr, 6) != 6) return false;
  int16_t rawX = (Wire.read() << 8) | Wire.read();
  int16_t rawY = (Wire.read() << 8) | Wire.read();
  int16_t rawZ = (Wire.read() << 8) | Wire.read();
  axG = rawX / 8192.0f;
  ayG = rawY / 8192.0f;
  azG = rawZ / 8192.0f;
  return true;
}

void handleJsonLine(const String& line) {
  JsonDocument doc;
  if (deserializeJson(doc, line)) return;

  int seq = doc["seq"] | 0;
  String type = doc["type"] | "cmd";

  if (type == "ping") {
    char buf[160];
    snprintf(
      buf, sizeof(buf),
      "{\"v\":2,\"ack\":%d,\"type\":\"ack\",\"ok\":true,\"mpu_ready\":%s,\"mpu_who\":\"0x%02X\"}",
      seq, mpuReady ? "true" : "false", mpuWhoAmI
    );
    emitLine(String(buf));
    return;
  }

  if (type == "stop") {
    curState = "IDLE";
    curEmotion = "neutral";
    curFaceCmd = "IDLE";
    lightMode = "breathe";
    targetR = 0; targetG = 180; targetB = 255;
    sendAck(seq, true);
    return;
  }

  if (!doc["state"].isNull()) curState = doc["state"].as<String>();
  if (!doc["emotion"].isNull()) curEmotion = doc["emotion"].as<String>();
  if (!doc["face_cmd"].isNull()) curFaceCmd = doc["face_cmd"].as<String>();
  if (!doc["skin"].isNull()) curSkin = doc["skin"].as<String>();

  if (!doc["light"].isNull()) {
    JsonObject l = doc["light"];
    lightMode = l["mode"] | "solid";
    lightBrightness = clampInt(l["brightness"] | 70, 0, 85);
    lightPeriodMs = l["period_ms"] | 1800;
    if (lightPeriodMs < 150) lightPeriodMs = 150;
    JsonArray rgb = l["rgb"].as<JsonArray>();
    if (rgb.size() >= 3) {
      targetR = rgb[0];
      targetG = rgb[1];
      targetB = rgb[2];
    }
  }
  sendAck(seq, true);
}

void showOnboardColor(uint8_t r, uint8_t g, uint8_t b) {
  rgbOnboardA.setPixelColor(0, rgbOnboardA.Color(r, g, b));
  rgbOnboardA.show();
  rgbOnboardB.setPixelColor(0, rgbOnboardB.Color(r, g, b));
  rgbOnboardB.show();
}

void updateLights() {
  uint32_t now = millis();
  if (now - lastLightMs < 33) return;  // 30Hz 限频，避免 WS2812 关中断干扰串口与 I2C
  lastLightMs = now;

  float scale = (lightBrightness / 100.0f);

  if (lightMode == "off") {
    stripExt.clear();
    stripExt.show();
    showOnboardColor(0, 0, 0);
    return;
  }

  if (lightMode == "breathe") {
    float phase = (now % lightPeriodMs) / (float)lightPeriodMs;
    float wave = 0.20f + 0.80f * (0.5f * (1.0f - cosf(2.0f * PI * phase)));
    scale *= wave;
  } else if (lightMode == "blink") {
    if ((now / 260) % 2 == 1) scale = 0.08f;
  } else if (lightMode == "alert_brake") {
    if ((now / 120) % 2 == 1) scale = 0.05f;
  } else if (lightMode == "alert_hazard") {
    bool phaseA = ((now / 140) % 2 == 0);
    for (int i = 0; i < NUM_LEDS_EXT; i++) {
      bool isRed = ((i % 2 == 0) == phaseA);
      stripExt.setPixelColor(i, isRed
        ? stripExt.Color((uint8_t)(255 * scale), (uint8_t)(20 * scale), 0)
        : stripExt.Color((uint8_t)(255 * scale), (uint8_t)(170 * scale), 0)
      );
    }
    stripExt.show();
    if (phaseA) {
      showOnboardColor((uint8_t)(255 * scale), (uint8_t)(20 * scale), 0);
    } else {
      showOnboardColor((uint8_t)(255 * scale), (uint8_t)(170 * scale), 0);
    }
    return;
  }

  uint8_t obR = (uint8_t)(targetR * scale);
  uint8_t obG = (uint8_t)(targetG * scale);
  uint8_t obB = (uint8_t)(targetB * scale);

  for (int i = 0; i < NUM_LEDS_EXT; i++) {
    if (lightMode == "rainbow") {
      uint16_t hue = (uint16_t)((now * 18 + i * (65535 / NUM_LEDS_EXT)) & 0xFFFF);
      uint32_t c = stripExt.ColorHSV(hue, 255, (uint8_t)(255 * scale));
      stripExt.setPixelColor(i, c);
      if (i == 0) {
        obR = (c >> 16) & 0xFF;
        obG = (c >> 8) & 0xFF;
        obB = c & 0xFF;
      }
    } else if (lightMode == "alert_brake") {
      obR = (uint8_t)(255 * scale);
      obG = (uint8_t)(28 * scale);
      obB = 0;
      stripExt.setPixelColor(i, stripExt.Color(obR, obG, obB));
    } else {
      stripExt.setPixelColor(i, stripExt.Color(obR, obG, obB));
    }
  }
  stripExt.show();
  showOnboardColor(obR, obG, obB);
}

// ===== TCRT5000 红外接近/挥手 (GPIO 7) =====
void pollTcrt5000() {
#ifdef ENABLE_TCRT5000
  uint32_t now = millis();
  bool triggered = (digitalRead(PIN_TCRT5000) != tcrtIdleLevel);

  if (triggered && !tcrtActive) {
    tcrtActive = true;
    tcrtHoldEmitted = false;
    tcrtStartMs = now;
  } else if (triggered && tcrtActive) {
    // 持续贴近 >= 650ms 视为「摸头/轻按」-> touch
    if (!tcrtHoldEmitted && (now - tcrtStartMs >= 650) && (now - lastTcrtEventMs > 700)) {
      tcrtHoldEmitted = true;
      lastTcrtEventMs = now;
      emitLine("{\"v\":2,\"type\":\"event\",\"event\":\"touch\",\"data\":{\"pressed\":true,\"source\":\"tcrt5000_hold\"}}");
    }
  } else if (!triggered && tcrtActive) {
    uint32_t dur = now - tcrtStartMs;
    tcrtActive = false;
    // 短促挥手 (35ms ~ 649ms) -> wave（Muse 挥手免视授权 / 迎宾）
    if (!tcrtHoldEmitted && dur >= 35 && dur < 650 && (now - lastTcrtEventMs > 600)) {
      lastTcrtEventMs = now;
      char buf[128];
      snprintf(buf, sizeof(buf), "{\"v\":2,\"type\":\"event\",\"event\":\"wave\",\"data\":{\"distance_mm\":80,\"duration_ms\":%lu,\"source\":\"tcrt5000\"}}", (unsigned long)dur);
      emitLine(String(buf));
    }
  }
#endif
}

// ===== KY-037 声音阈值 (DO=GPIO 10) =====
void pollKy037Sound() {
#ifdef ENABLE_KY037
  uint32_t now = millis();
  bool triggered = (digitalRead(PIN_KY037_DO) != kyIdleLevel);
  if (triggered && (now - lastSoundMs > 550)) {
    lastSoundMs = now;
    int aoVal = analogRead(PIN_KY037_AO);
    char buf[140];
    if (now - lastImuShockMs < 600) {
      snprintf(buf, sizeof(buf), "{\"v\":2,\"type\":\"event\",\"event\":\"sound_impact\",\"data\":{\"source\":\"ky037_mpu_fusion\",\"ao\":%d}}", aoVal);
    } else {
      snprintf(buf, sizeof(buf), "{\"v\":2,\"type\":\"event\",\"event\":\"knock_clap\",\"data\":{\"source\":\"ky037\",\"ao\":%d}}", aoVal);
    }
    emitLine(String(buf));
  }
#endif
}

// ===== 10Hz 遥测 + MPU6050/6500 熄火检测 =====
void pollDrivingSensors() {
  uint32_t now = millis();
  if (now - lastTelemetryMs < 100) return;
  lastTelemetryMs = now;

  int distanceMm = tcrtActive ? 80 : 800;
  float rollDeg = 0.0f, pitchDeg = 0.0f;
  float axG = 0.0f, ayG = 0.0f, azG = 1.0f;

#ifdef ENABLE_VL53L0X
  VL53L0X_RangingMeasurementData_t measure;
  lox.rangingTest(&measure, false);
  if (measure.RangeStatus != 4) {
    distanceMm = (int)measure.RangeMilliMeter;
    if (distanceMm > 20 && distanceMm < 150 && (now - lastWaveMs > 2000)) {
      lastWaveMs = now;
      char buf[112];
      snprintf(buf, sizeof(buf), "{\"v\":2,\"type\":\"event\",\"event\":\"wave\",\"data\":{\"distance_mm\":%d}}", distanceMm);
      emitLine(String(buf));
    } else if (distanceMm >= 150 && distanceMm < 380 && (now - lastProxMs > 12000)) {
      lastProxMs = now;
      char buf[112];
      snprintf(buf, sizeof(buf), "{\"v\":2,\"type\":\"event\",\"event\":\"proximity\",\"data\":{\"distance_mm\":%d}}", distanceMm);
      emitLine(String(buf));
    }
  }
#endif

#ifdef ENABLE_MPU_IMU
  if (!mpuReady && (now - lastMpuRetryMs > 3000)) {
    lastMpuRetryMs = now;
    mpuReady = initMpuUniversal();
  }
  if (readMpuAccelG(axG, ayG, azG)) {
    rollDeg  = atan2f(ayG, azG) * 57.2958f;
    pitchDeg = atan2f(-axG, sqrtf(ayG * ayG + azG * azG)) * 57.2958f;

    float jitter = fabsf(axG - emaAx) + fabsf(ayG - emaAy) + fabsf(azG - emaAz);
    emaAx = emaAx * 0.85f + axG * 0.15f;
    emaAy = emaAy * 0.85f + ayG * 0.15f;
    emaAz = emaAz * 0.85f + azG * 0.15f;

    if (jitter > 0.70f) {
      lastImuShockMs = now;
    }

    if (jitter > 0.035f) {
      engineQuietSinceMs = 0;
      if (engineActiveSinceMs == 0) engineActiveSinceMs = now;
      if (now - engineActiveSinceMs > 3000) engineRunningSeen = true;
    } else if (engineRunningSeen && jitter < 0.012f) {
      if (engineQuietSinceMs == 0) engineQuietSinceMs = now;
      if (now - engineQuietSinceMs > 5000) {
        engineRunningSeen = false;
        engineActiveSinceMs = 0;
        engineQuietSinceMs = 0;
        emitLine("{\"v\":2,\"type\":\"event\",\"event\":\"engine_off\",\"data\":{\"reason\":\"imu_engine_vibration_stop\"}}");
      }
    }
  }
#endif

  char tel[220];
  snprintf(
    tel, sizeof(tel),
    "{\"v\":2,\"type\":\"telemetry\",\"data\":{\"distance_mm\":%d,\"roll\":%.1f,\"pitch\":%.1f,\"accel_x\":%.2f,\"accel_y\":%.2f,\"accel_z\":%.2f,\"mpu_ready\":%s,\"vbat\":5.0}}",
    distanceMm, rollDeg, pitchDeg, axG, ayG, azG, mpuReady ? "true" : "false"
  );
  emitLine(String(tel));
}

void pumpSerial(Stream& s, String& buf) {
  while (s.available()) {
    char c = (char)s.read();
    if (c == '\n') {
      buf.trim();
      if (buf.startsWith("{")) handleJsonLine(buf);
      buf = "";
    } else if (buf.length() < 512) {
      buf += c;
    }
  }
}

void setup() {
  Serial.begin(115200);
  Serial1.begin(115200, SERIAL_8N1, PIN_PINECAM_RX, PIN_PINECAM_TX);
  delay(200);

  pinMode(PIN_TCRT5000, INPUT);
  pinMode(PIN_KY037_DO, INPUT);
  tcrtIdleLevel = digitalRead(PIN_TCRT5000);
  kyIdleLevel = digitalRead(PIN_KY037_DO);

  stripExt.begin();
  stripExt.show();
  rgbOnboardA.begin();
  rgbOnboardA.show();
  rgbOnboardB.begin();
  rgbOnboardB.show();

  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  Wire.setClock(100000);
  delay(50);

#ifdef ENABLE_MPU_IMU
  mpuReady = initMpuUniversal();
#endif
#ifdef ENABLE_VL53L0X
  lox.begin();
#endif

  String i2cScan = scanI2cSummary();
  char bootMsg[256];
  snprintf(
    bootMsg, sizeof(bootMsg),
    "{\"v\":2,\"type\":\"boot\",\"fw\":\"starcone_v2.3\",\"mpu_ready\":%s,\"mpu_addr\":\"0x%02X\",\"mpu_who\":\"0x%02X\",\"i2c_scan\":\"%s\",\"tcrt_idle\":%d,\"ky_idle\":%d}",
    mpuReady ? "true" : "false", mpuAddr, mpuWhoAmI, i2cScan.c_str(), tcrtIdleLevel, kyIdleLevel
  );
  emitLine(String(bootMsg));
}

void loop() {
  pumpSerial(Serial, rxBufUsb);
  pumpSerial(Serial1, rxBufUart);
  updateLights();
  pollTcrt5000();
  pollKy037Sound();
  pollDrivingSensors();
}
