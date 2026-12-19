/*
 * ESP32-S3 燃油车 AI 副驾底层感知与氛围灯参考固件 (无云台 V2.2 · 供成员3 北辰浅港直接烧录)
 * ---------------------------------------------------------------------------------
 * 硬件职责（已取消 MG90S 舵机，全面打通最新硬件清单）：
 *   1. WS2812 氛围与警示灯环 (off/solid/breathe/blink/rainbow/speaking/alert_brake/alert_hazard)
 *   2. 触摸传感器 (摸头解压 / 待确认 Muse 时轻拍免视授权 -> event: touch)
 *   3. MPU6050 / MPU6500 (俗称 MPU6560) 通用原生 I2C 驱动：
 *        - 自动识别 WHO_AM_I (0x68=MPU6050 / 0x70=MPU6500 / 0x71=MPU9250)，彻底避免老库 ID 报错！
 *        - 10Hz 上报 roll/pitch/accel_x/y/z 驱动松果 2.4 寸屏重力眼睛与驾驶认知负荷门控；
 *        - 内置「发动机怠速微震动归零」算法：连续 5 秒静止自动上报 engine_off（零破线识别燃油车熄火！）。
 *   4. VL53L0X 激光测距 (150~380mm 上车迎宾 proximity + <150mm 挥手盲操授权 wave)
 *   5. [P2 选配彩蛋] KY-037 声音阈值传感器 (仅用 1 根 DO 脚，电位器拧至高阈值防日常说话误触)：
 *        - 与 MPU6500 在 600ms 内同时触发冲击 -> 上报 event: sound_impact（声振双模碰撞/剐蹭预警）；
 *        - 单独大力拍手 / 敲击中控台 -> 上报 event: knock_clap（免触屏敲电子木鱼功德 +1）。
 *
 * 依赖库 (Arduino Library Manager)：
 *   - ArduinoJson (>= 7.0)
 *   - Adafruit_NeoPixel
 *   - Wire (Arduino 内置，MPU6050/MPU6500 零第三方库直接驱动！)
 *   - 若启用 VL53L0X，取消 #define ENABLE_VL53L0X 注释并安装 Adafruit_VL53L0X
 */

#include <Arduino.h>
#include <ArduinoJson.h>
#include <Adafruit_NeoPixel.h>
#include <Wire.h>

// ===== 按实际接线取消注释即可启用（前期单测 WS2812 与触摸可全部保持注释，零报错编译） =====
// #define ENABLE_MPU_IMU      // P0 必接：兼容 MPU6050 / MPU6500 (MPU6560) / MPU9250
// #define ENABLE_VL53L0X      // P0 必接：激光测距（上车迎宾 + 挥手免视授权）
// #define ENABLE_KY037        // P2 选配：声强阈值模块（声振双模冲击 + 敲台面敲木鱼；展厅太吵可保持注释）

#ifdef ENABLE_VL53L0X
#include <Adafruit_VL53L0X.h>
Adafruit_VL53L0X lox;
#endif

// ===== 引脚定义（请成员2 晴天 & 成员3 北辰浅港按实际接线调整） =====
static const int PIN_WS2812    = 6;
static const int NUM_LEDS      = 12;
static const int PIN_TOUCH     = 7;
static const int PIN_I2C_SDA   = 8;
static const int PIN_I2C_SCL   = 9;
static const int PIN_KY037_DO  = 10;   // KY-037 数字阈值输出脚（高电平触发）

// MPU6050 / MPU6500 通用 I2C 地址（AD0 接地=0x68，接 VCC=0x69）
static uint8_t mpuAddr = 0x68;
static bool mpuReady = false;

// 下行协议同步状态（若 ESP32 外接副屏或蜂鸣器可直接消费）
String curState   = "IDLE";
String curEmotion = "neutral";
String curFaceCmd = "IDLE";   // IDLE/THINK/HAPPY/TOUCHED/MOKU/OBSTACLE/DROWSY
String curSkin    = "tuanzi";
String lightMode  = "breathe";
uint8_t targetR = 0, targetG = 180, targetB = 255;
uint8_t lightBrightness = 70;
uint32_t lightPeriodMs  = 1800;

Adafruit_NeoPixel strip(NUM_LEDS, PIN_WS2812, NEO_GRB + NEO_KHZ800);

bool lastTouchState = false;
uint32_t lastTouchMs = 0;
uint32_t lastTelemetryMs = 0;
uint32_t lastWaveMs = 0;
uint32_t lastProxMs = 0;
uint32_t lastSoundMs = 0;
uint32_t lastImuShockMs = 0;

// 发动机怠速微震动归零识别熄火（零破线方案）
float emaAx = 0.0f, emaAy = 0.0f, emaAz = 1.0f;
bool engineRunningSeen = false;
uint32_t engineActiveSinceMs = 0;
uint32_t engineQuietSinceMs = 0;

String rxBuffer = "";

int clampInt(int v, int lo, int hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

void sendAck(int seq, bool ok) {
  Serial.printf("{\"v\":2,\"ack\":%d,\"type\":\"ack\",\"ok\":%s}\n", seq, ok ? "true" : "false");
}

// ===== 通用原生 I2C 驱动：同时兼容 MPU6050 (0x68) 与 MPU6500/6560 (0x70) =====
bool initMpuUniversal() {
  uint8_t addrs[2] = {0x68, 0x69};
  for (int i = 0; i < 2; i++) {
    uint8_t a = addrs[i];
    Wire.beginTransmission(a);
    Wire.write(0x75);  // WHO_AM_I 寄存器
    if (Wire.endTransmission(false) == 0 && Wire.requestFrom((int)a, 1) == 1) {
      uint8_t who = Wire.read();
      if (who == 0x68 || who == 0x70 || who == 0x71 || who == 0x73) {
        mpuAddr = a;
        // 唤醒芯片：PWR_MGMT_1 (0x6B) = 0x00
        Wire.beginTransmission(mpuAddr);
        Wire.write(0x6B);
        Wire.write(0x00);
        Wire.endTransmission(true);
        delay(20);
        // 加速度量程设 ±4G：ACCEL_CONFIG (0x1C) = 0x08 (8192 LSB/g)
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

bool readMpuAccelG(float& axG, float& ayG, float& azG) {
  if (!mpuReady) return false;
  Wire.beginTransmission(mpuAddr);
  Wire.write(0x3B);  // ACCEL_XOUT_H (MPU6050 与 MPU6500 完全一致)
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

  if (type == "stop") {
    curState = "IDLE";
    curEmotion = "neutral";
    curFaceCmd = "IDLE";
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
    lightBrightness = clampInt(l["brightness"] | 70, 0, 85);  // 硬件供电保护上限 85
    lightPeriodMs = l["period_ms"] | 1800;
    JsonArray rgb = l["rgb"].as<JsonArray>();
    if (rgb.size() >= 3) {
      targetR = rgb[0];
      targetG = rgb[1];
      targetB = rgb[2];
    }
  }
  sendAck(seq, true);
}

void updateLights() {
  uint32_t now = millis();
  float scale = (lightBrightness / 100.0f);

  if (lightMode == "off") {
    strip.clear();
    strip.show();
    return;
  }
  if (lightMode == "breathe") {
    float phase = (now % lightPeriodMs) / (float)lightPeriodMs;
    float wave = 0.25f + 0.75f * (0.5f * (1.0f - cosf(2.0f * PI * phase)));
    scale *= wave;
  } else if (lightMode == "blink") {
    if ((now / 260) % 2 == 1) scale = 0.08f;
  } else if (lightMode == "alert_brake") {
    if ((now / 120) % 2 == 1) scale = 0.05f;
  } else if (lightMode == "alert_hazard") {
    // 远距突发路障 / 声振碰撞：红黄双色交替最高优先级爆闪
    bool phaseA = ((now / 140) % 2 == 0);
    for (int i = 0; i < NUM_LEDS; i++) {
      bool isRed = ((i % 2 == 0) == phaseA);
      strip.setPixelColor(i, isRed
        ? strip.Color((uint8_t)(255 * scale), (uint8_t)(20 * scale), 0)
        : strip.Color((uint8_t)(255 * scale), (uint8_t)(170 * scale), 0)
      );
    }
    strip.show();
    return;
  }

  for (int i = 0; i < NUM_LEDS; i++) {
    if (lightMode == "rainbow") {
      uint16_t hue = (uint16_t)((now * 18 + i * (65535 / NUM_LEDS)) & 0xFFFF);
      strip.setPixelColor(i, strip.ColorHSV(hue, 255, (uint8_t)(255 * scale)));
    } else if (lightMode == "alert_brake") {
      strip.setPixelColor(i, strip.Color((uint8_t)(255 * scale), (uint8_t)(28 * scale), 0));
    } else {
      strip.setPixelColor(i, strip.Color(
        (uint8_t)(targetR * scale),
        (uint8_t)(targetG * scale),
        (uint8_t)(targetB * scale)
      ));
    }
  }
  strip.show();
}

void pollTouchSensor() {
  bool pressed = digitalRead(PIN_TOUCH) == HIGH;
  uint32_t now = millis();
  if (pressed && !lastTouchState && (now - lastTouchMs > 600)) {
    lastTouchMs = now;
    Serial.println("{\"v\":2,\"type\":\"event\",\"event\":\"touch\",\"data\":{\"pressed\":true}}");
  }
  lastTouchState = pressed;
}

void pollKy037Sound() {
#ifdef ENABLE_KY037
  uint32_t now = millis();
  if (digitalRead(PIN_KY037_DO) == HIGH && (now - lastSoundMs > 550)) {
    lastSoundMs = now;
    if (now - lastImuShockMs < 600) {
      // 声振双模融合命中：异常巨响 + IMU 剧烈冲击 -> 碰撞/剐蹭高危留证
      Serial.println("{\"v\":2,\"type\":\"event\",\"event\":\"sound_impact\",\"data\":{\"source\":\"ky037_mpu_fusion\"}}");
    } else {
      // 单独拍手 / 敲击中控台 -> 免触屏敲木鱼功德 +1
      Serial.println("{\"v\":2,\"type\":\"event\",\"event\":\"knock_clap\",\"data\":{\"source\":\"ky037\"}}");
    }
  }
#endif
}

void pollDrivingSensors() {
  uint32_t now = millis();
  if (now - lastTelemetryMs < 100) return;  // 10Hz 遥测
  lastTelemetryMs = now;

  int distanceMm = 800;
  float rollDeg = 0.0f, pitchDeg = 0.0f;
  float axG = 0.0f, ayG = 0.0f, azG = 1.0f;

#ifdef ENABLE_VL53L0X
  VL53L0X_RangingMeasurementData_t measure;
  lox.rangingTest(&measure, false);
  if (measure.RangeStatus != 4) {
    distanceMm = (int)measure.RangeMilliMeter;
    if (distanceMm > 20 && distanceMm < 150 && (now - lastWaveMs > 2000)) {
      lastWaveMs = now;
      Serial.printf("{\"v\":2,\"type\":\"event\",\"event\":\"wave\",\"data\":{\"distance_mm\":%d}}\n", distanceMm);
    } else if (distanceMm >= 150 && distanceMm < 380 && (now - lastProxMs > 12000)) {
      lastProxMs = now;
      Serial.printf("{\"v\":2,\"type\":\"event\",\"event\":\"proximity\",\"data\":{\"distance_mm\":%d}}\n", distanceMm);
    }
  }
#endif

#ifdef ENABLE_MPU_IMU
  if (readMpuAccelG(axG, ayG, azG)) {
    rollDeg  = atan2f(ayG, azG) * 57.2958f;
    pitchDeg = atan2f(-axG, sqrtf(ayG * ayG + azG * azG)) * 57.2958f;

    // 震动抖动量（用于声振融合 + 零破线识别燃油车怠速熄火）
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
        Serial.println("{\"v\":2,\"type\":\"event\",\"event\":\"engine_off\",\"data\":{\"reason\":\"imu_engine_vibration_stop\"}}");
      }
    }
  }
#endif

#if defined(ENABLE_MPU_IMU) || defined(ENABLE_VL53L0X)
  Serial.printf(
    "{\"v\":2,\"type\":\"telemetry\",\"data\":{\"distance_mm\":%d,\"roll\":%.1f,\"pitch\":%.1f,\"accel_x\":%.2f,\"accel_y\":%.2f,\"accel_z\":%.2f,\"vbat\":5.0}}\n",
    distanceMm, rollDeg, pitchDeg, axG, ayG, azG
  );
#endif
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_TOUCH, INPUT);
#ifdef ENABLE_KY037
  pinMode(PIN_KY037_DO, INPUT);
#endif
  strip.begin();
  strip.show();

#if defined(ENABLE_MPU_IMU) || defined(ENABLE_VL53L0X)
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
#endif
#ifdef ENABLE_MPU_IMU
  mpuReady = initMpuUniversal();
#endif
#ifdef ENABLE_VL53L0X
  lox.begin();
#endif
}

void loop() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n') {
      rxBuffer.trim();
      if (rxBuffer.startsWith("{")) handleJsonLine(rxBuffer);
      rxBuffer = "";
    } else {
      rxBuffer += c;
    }
  }
  updateLights();
  pollTouchSensor();
  pollKy037Sound();
  pollDrivingSensors();
}
