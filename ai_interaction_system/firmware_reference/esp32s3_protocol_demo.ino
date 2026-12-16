/*
 * ESP32-S3 底层控制与传感器协议对接参考固件 (供 成员3：北辰浅港 集成参考)
 * -------------------------------------------------------------------------
 * 依赖库 (Arduino Library Manager):
 *   1. ArduinoJson (>= 7.0)
 *   2. ESP32Servo
 *   3. Adafruit_NeoPixel
 *
 * 通信规范:
 *   UART Serial (115200, 8N1) 或 WiFi TCP JSON Lines (每条消息以 '\n' 结尾)
 *   下行示例:
 *     {"v":1,"seq":1,"type":"cmd","gimbal":{"keyframes":[{"yaw":135,"pitch":95,"speed":100,"hold_ms":0}]},"light":{"mode":"breathe","rgb":[255,136,0],"brightness":80,"period_ms":1800}}
 *   上行示例:
 *     {"v":1,"ack":1,"type":"ack","ok":true}
 *     {"v":1,"type":"event","event":"touch","data":{"pressed":true}}
 */

#include <Arduino.h>
#include <ArduinoJson.h>
#include <ESP32Servo.h>
#include <Adafruit_NeoPixel.h>

// ===== 引脚定义（请成员2 & 成员3 按实际接线调整） =====
static const int PIN_SERVO_YAW   = 4;
static const int PIN_SERVO_PITCH = 5;
static const int PIN_WS2812      = 6;
static const int NUM_LEDS        = 12;
static const int PIN_TOUCH       = 7;

// MG90S 机械保护边界（与 AI 动作编译器双保险对齐）
static const int YAW_MIN = 20, YAW_MAX = 160;
static const int PITCH_MIN = 50, PITCH_MAX = 130;

struct Keyframe {
  float yaw;
  float pitch;
  float speedDegPerSec;
  uint32_t holdMs;
};

static const int MAX_KF = 12;
Keyframe kfQueue[MAX_KF];
int kfCount = 0;
int kfIndex = 0;
uint32_t holdUntilMs = 0;

float curYaw = 90.0f, curPitch = 90.0f;
uint32_t lastServoTickMs = 0;

// WS2812 状态
String lightMode = "breathe";
uint8_t targetR = 0, targetG = 180, targetB = 255;
uint8_t lightBrightness = 70;
uint32_t lightPeriodMs = 1800;

Servo servoYaw;
Servo servoPitch;
Adafruit_NeoPixel strip(NUM_LEDS, PIN_WS2812, NEO_GRB + NEO_KHZ800);

bool lastTouchState = false;
String rxBuffer = "";

int clampInt(int v, int lo, int hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

void sendAck(int seq, bool ok) {
  Serial.printf("{\"v\":1,\"ack\":%d,\"type\":\"ack\",\"ok\":%s}\n", seq, ok ? "true" : "false");
}

void handleJsonLine(const String& line) {
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, line);
  if (err) return;

  int seq = doc["seq"] | 0;
  String type = doc["type"] | "cmd";

  if (type == "stop") {
    kfCount = 0;
    kfIndex = 0;
    if (doc["reset_gimbal"] | true) {
      kfQueue[0] = {90.0f, 90.0f, 90.0f, 0};
      kfCount = 1;
    }
    sendAck(seq, true);
    return;
  }

  if (!doc["gimbal"].isNull()) {
    JsonArray arr = doc["gimbal"]["keyframes"].as<JsonArray>();
    kfCount = 0;
    kfIndex = 0;
    holdUntilMs = 0;
    for (JsonObject kf : arr) {
      if (kfCount >= MAX_KF) break;
      kfQueue[kfCount].yaw = clampInt(kf["yaw"] | 90, YAW_MIN, YAW_MAX);
      kfQueue[kfCount].pitch = clampInt(kf["pitch"] | 90, PITCH_MIN, PITCH_MAX);
      kfQueue[kfCount].speedDegPerSec = clampInt(kf["speed"] | 100, 30, 180);
      kfQueue[kfCount].holdMs = kf["hold_ms"] | 0;
      kfCount++;
    }
  }

  if (!doc["light"].isNull()) {
    JsonObject l = doc["light"];
    lightMode = l["mode"] | "solid";
    lightBrightness = clampInt(l["brightness"] | 70, 0, 100);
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

// 15ms 非阻塞平滑插值更新 MG90S 舵机，降低瞬时启动电流冲击
void updateGimbalSmooth() {
  uint32_t now = millis();
  if (now - lastServoTickMs < 15) return;
  float dt = (now - lastServoTickMs) / 1000.0f;
  lastServoTickMs = now;

  if (kfIndex >= kfCount) return;
  if (holdUntilMs > 0) {
    if (now < holdUntilMs) return;
    holdUntilMs = 0;
    kfIndex++;
    if (kfIndex >= kfCount) return;
  }

  Keyframe& target = kfQueue[kfIndex];
  float maxStep = target.speedDegPerSec * dt;
  float dy = target.yaw - curYaw;
  float dp = target.pitch - curPitch;

  if (fabs(dy) <= maxStep) curYaw = target.yaw;
  else curYaw += (dy > 0 ? maxStep : -maxStep);

  if (fabs(dp) <= maxStep) curPitch = target.pitch;
  else curPitch += (dp > 0 ? maxStep : -maxStep);

  servoYaw.write((int)roundf(curYaw));
  servoPitch.write((int)roundf(curPitch));

  if (fabs(target.yaw - curYaw) < 0.5f && fabs(target.pitch - curPitch) < 0.5f) {
    if (target.holdMs > 0) holdUntilMs = now + target.holdMs;
    else kfIndex++;
  }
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
    if ((now / 250) % 2 == 1) scale = 0.05f;
  }

  for (int i = 0; i < NUM_LEDS; i++) {
    if (lightMode == "rainbow") {
      uint16_t hue = (uint16_t)((now * 18 + i * (65535 / NUM_LEDS)) & 0xFFFF);
      strip.setPixelColor(i, strip.ColorHSV(hue, 255, (uint8_t)(255 * scale)));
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
  if (pressed && !lastTouchState) {
    Serial.println("{\"v\":1,\"type\":\"event\",\"event\":\"touch\",\"data\":{\"pressed\":true}}");
  }
  lastTouchState = pressed;
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_TOUCH, INPUT);
  servoYaw.attach(PIN_SERVO_YAW, 500, 2500);
  servoPitch.attach(PIN_SERVO_PITCH, 500, 2500);
  servoYaw.write(90);
  servoPitch.write(90);
  strip.begin();
  strip.show();
  lastServoTickMs = millis();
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
  updateGimbalSmooth();
  updateLights();
  pollTouchSensor();
}
