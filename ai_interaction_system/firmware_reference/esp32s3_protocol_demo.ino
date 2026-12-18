/*
 * ESP32-S3 燃油车 AI 副驾底层感知与氛围灯参考固件 (无云台 V2 版 · 供成员3 北辰浅港集成)
 * -------------------------------------------------------------------------
 * 硬件职责（已取消 MG90S 舵机，聚焦行车感知与车内氛围感）：
 *   1. WS2812 氛围与警示灯环 (off/solid/breathe/blink/rainbow/speaking/alert_brake)
 *   2. 触摸传感器 (摸头解压 -> event: touch)
 *   3. MPU6050 六轴陀螺仪加速度计 (急刹/急加速/颠簸 + 10Hz 实时惯性遥测驱动屏幕重力大眼睛)
 *   4. VL53L0X 激光测距 (上车靠近迎宾 proximity + 挥手盲操 wave)
 *
 * 依赖库 (Arduino Library Manager):
 *   - ArduinoJson (>= 7.0)
 *   - Adafruit_NeoPixel
 *   - 若启用真实传感器，取消下方宏注释并安装 Adafruit_MPU6050 / Adafruit_VL53L0X
 */

#include <Arduino.h>
#include <ArduinoJson.h>
#include <Adafruit_NeoPixel.h>

// 按实际接线启用传感器（前期单测 WS2812 与触摸时可保持注释，零报错烧录）
// #define ENABLE_MPU6050
// #define ENABLE_VL53L0X

#if defined(ENABLE_MPU6050) || defined(ENABLE_VL53L0X)
#include <Wire.h>
#endif
#ifdef ENABLE_MPU6050
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
Adafruit_MPU6050 mpu;
#endif
#ifdef ENABLE_VL53L0X
#include <Adafruit_VL53L0X.h>
Adafruit_VL53L0X lox;
#endif

// ===== 引脚定义（请成员2 晴天 & 成员3 北辰浅港按实际接线调整） =====
static const int PIN_WS2812 = 6;
static const int NUM_LEDS   = 12;
static const int PIN_TOUCH  = 7;
static const int PIN_I2C_SDA = 8;
static const int PIN_I2C_SCL = 9;

// WS2812 状态与当前表情状态（若 ESP32 外接副屏可直接消费 curEmotion/curState）
String curState = "IDLE";
String curEmotion = "neutral";
String lightMode = "breathe";
uint8_t targetR = 0, targetG = 180, targetB = 255;
uint8_t lightBrightness = 70;
uint32_t lightPeriodMs = 1800;

Adafruit_NeoPixel strip(NUM_LEDS, PIN_WS2812, NEO_GRB + NEO_KHZ800);

bool lastTouchState = false;
uint32_t lastTouchMs = 0;
uint32_t lastTelemetryMs = 0;
uint32_t lastWaveMs = 0;
uint32_t lastProxMs = 0;
String rxBuffer = "";

int clampInt(int v, int lo, int hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

void sendAck(int seq, bool ok) {
  Serial.printf("{\"v\":2,\"ack\":%d,\"type\":\"ack\",\"ok\":%s}\n", seq, ok ? "true" : "false");
}

void handleJsonLine(const String& line) {
  JsonDocument doc;
  if (deserializeJson(doc, line)) return;

  int seq = doc["seq"] | 0;
  String type = doc["type"] | "cmd";

  if (type == "stop") {
    curState = "IDLE";
    curEmotion = "neutral";
    sendAck(seq, true);
    return;
  }

  if (!doc["state"].isNull()) curState = doc["state"].as<String>();
  if (!doc["emotion"].isNull()) curEmotion = doc["emotion"].as<String>();

  if (!doc["light"].isNull()) {
    JsonObject l = doc["light"];
    lightMode = l["mode"] | "solid";
    lightBrightness = clampInt(l["brightness"] | 70, 0, 85);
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
    // 急刹高频红灯警示爆闪
    if ((now / 120) % 2 == 1) scale = 0.05f;
  } else if (lightMode == "alert_hazard") {
    // 远距突发路障（山体滑坡/路面倒树）：红黄双色交替高优先级爆闪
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

void pollDrivingSensors() {
  uint32_t now = millis();
  if (now - lastTelemetryMs < 100) return;  // 10Hz 遥测驱动屏幕重力大眼睛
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

#ifdef ENABLE_MPU6050
  sensors_event_t a, g, temp;
  mpu.getEvent(&a, &g, &temp);
  axG = a.acceleration.x / 9.81f;
  ayG = a.acceleration.y / 9.81f;
  azG = a.acceleration.z / 9.81f;
  rollDeg = atan2f(ayG, azG) * 57.2958f;
  pitchDeg = atan2f(-axG, sqrtf(ayG * ayG + azG * azG)) * 57.2958f;
#endif

#if defined(ENABLE_MPU6050) || defined(ENABLE_VL53L0X)
  Serial.printf(
    "{\"v\":2,\"type\":\"telemetry\",\"data\":{\"distance_mm\":%d,\"roll\":%.1f,\"pitch\":%.1f,\"accel_x\":%.2f,\"accel_y\":%.2f,\"accel_z\":%.2f,\"vbat\":5.0}}\n",
    distanceMm, rollDeg, pitchDeg, axG, ayG, azG
  );
#endif
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_TOUCH, INPUT);
  strip.begin();
  strip.show();

#if defined(ENABLE_MPU6050) || defined(ENABLE_VL53L0X)
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
#endif
#ifdef ENABLE_MPU6050
  mpu.begin();
  mpu.setAccelerometerRange(MPU6050_RANGE_4_G);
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
  pollDrivingSensors();
}
