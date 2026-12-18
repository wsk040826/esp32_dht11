/*
 * 居室环境舒适度与异常监测系统 - DHT11 模拟版
 * Target: ESP32-WROOM-32 / Arduino ESP32 core 3.x
 *
 * Wiring (default pins):
 *   不需要 DHT11 或光敏电阻。程序自动生成模拟数据。
 *   Status LED or buzzer -> GPIO2 (optional)
 *
 * MQTT uploads telemetry every 2 seconds. A small HTTP server on the ESP32
 * exposes /api/status and /api/control?alarm=0|1 for local control.
 */

#include <WiFi.h>
#include <WiFiUdp.h>
#include <WebServer.h>
#include <math.h>
#include <string.h>

// ------------------------- User configuration -------------------------
// Wi-Fi 名称/密码、MQTT broker 地址放在同目录的 secrets.h 里（已被 .gitignore 忽略，不会上传 GitHub）。
// 首次编译前：把 secrets.example.h 复制成 secrets.h，填入自己的配置。
#include "secrets.h"

const uint16_t MQTT_PORT = 1883;
const char* MQTT_CLIENT_ID = "esp32-bedroom-01";
const char* MQTT_TOPIC = "home/bedroom/telemetry";
const char* MQTT_COMMAND_TOPIC = "home/bedroom/command";

constexpr uint8_t STATUS_PIN = 2;
constexpr uint32_t TELEMETRY_INTERVAL_MS = 2000;
constexpr uint32_t MQTT_RECONNECT_INTERVAL_MS = 5000;
constexpr size_t REGRESSION_WINDOW = 30;

// ------------------------- Broker 自动发现 -------------------------
// 电脑端 server.py 在 UDP 9999 端口应答；板子上电/连不上时广播一声 "ENV_BROKER?"，
// 谁应答就把谁当作 MQTT broker。这样电脑在热点下的 IP 变了也不用重新烧固件。
constexpr uint16_t BROKER_DISCOVERY_PORT = 9999;
char brokerHost[40];
WiFiUDP discoveryUdp;

bool discoverBroker() {
  strncpy(brokerHost, MQTT_HOST, sizeof(brokerHost) - 1);
  brokerHost[sizeof(brokerHost) - 1] = 0;
  if (WiFi.status() != WL_CONNECTED) return false;
  discoveryUdp.begin(BROKER_DISCOVERY_PORT);
  IPAddress bcast = WiFi.broadcastIP();
  for (int attempt = 0; attempt < 3; attempt++) {
    discoveryUdp.beginPacket(bcast, BROKER_DISCOVERY_PORT);
    discoveryUdp.write((const uint8_t*)"ENV_BROKER?", 11);
    discoveryUdp.endPacket();
    uint32_t t0 = millis();
    while (millis() - t0 < 1200) {
      if (discoveryUdp.parsePacket() >= 10) {
        char buf[32];
        int n = discoveryUdp.read(buf, sizeof(buf) - 1);
        if (n < 0) n = 0;
        buf[n] = 0;
        if (strncmp(buf, "ENV_BROKER", 10) == 0) {
          strncpy(brokerHost, discoveryUdp.remoteIP().toString().c_str(), sizeof(brokerHost) - 1);
          brokerHost[sizeof(brokerHost) - 1] = 0;
          Serial.printf("Broker discovered: %s\n", brokerHost);
          discoveryUdp.stop();
          return true;
        }
      }
      delay(5);
    }
  }
  discoveryUdp.stop();
  Serial.printf("Broker discovery failed, fallback to %s\n", brokerHost);
  return false;
}

// ------------------------- Minimal DHT11 driver -------------------------
bool readDht11(float& temperatureC, float& humidity) {
  // 模拟缓慢变化的室内温度和湿度，保留少量周期波动和噪声。
  float t = millis() / 1000.0f;
  // 变化周期按“小时级”模拟，避免用几十秒的波动去外推一小时。
  temperatureC = 24.0f + 2.5f * sin(t / 1800.0f) + 0.08f * sin(t / 20.0f);
  humidity = 58.0f + 8.0f * sin(t / 2400.0f + 1.0f) + 0.3f * sin(t / 25.0f);
  temperatureC = constrain(temperatureC, 16.0f, 30.0f);
  humidity = constrain(humidity, 20.0f, 80.0f);
  return true;
}

// ------------------------- Small MQTT client -------------------------
class SimpleMqtt {
 public:
  explicit SimpleMqtt(WiFiClient& client) : client_(client) {}

  bool connected() const { return client_.connected(); }

  bool connect(const char* clientId, const char* user, const char* password) {
    if (!client_.connect(brokerHost, MQTT_PORT)) return false;
    uint8_t packet[256];
    size_t p = 0;
    packet[p++] = 0x10;
    size_t lenPos = p++;
    packet[p++] = 0; packet[p++] = 4; packet[p++] = 'M'; packet[p++] = 'Q'; packet[p++] = 'T'; packet[p++] = 'T';
    packet[p++] = 4;
    uint8_t flags = 0x02;
    if (user && user[0]) flags |= 0x80;
    if (password && password[0]) flags |= 0x40;
    packet[p++] = flags;
    packet[p++] = 0; packet[p++] = 60;
    p = appendString(packet, p, clientId);
    if (user && user[0]) p = appendString(packet, p, user);
    if (password && password[0]) p = appendString(packet, p, password);
    packet[lenPos] = (uint8_t)(p - 2);
    client_.write(packet, p);
    if (!waitForPacket(0x20, 3000)) return false;
    uint8_t ack[4];
    if (client_.available() < 2) return false;
    client_.read(ack, 2);
    return ack[1] == 0;
  }

  bool publish(const char* topic, const String& payload) {
    if (!connected()) return false;
    uint8_t header[5];
    size_t topicLen = strlen(topic);
    size_t remaining = 2 + topicLen + payload.length();
    size_t h = encodeRemaining(header, 0x30, remaining);
    client_.write(header, h);
    uint8_t lenBytes[2] = {(uint8_t)(topicLen >> 8), (uint8_t)topicLen};
    client_.write(lenBytes, 2);
    client_.write((const uint8_t*)topic, topicLen);
    client_.print(payload);
    return true;
  }

  void loop() {
    if (!client_.available()) return;
    uint8_t type = client_.read();
    uint8_t multiplier = 1, remaining = 0, encoded;
    do { if (!client_.available()) return; encoded = client_.read(); remaining += (encoded & 127) * multiplier; multiplier *= 128; } while (encoded & 128);
    if ((type & 0xF0) == 0xD0) return; // PINGRESP
    while (remaining-- && client_.available()) client_.read();
  }

 private:
  WiFiClient& client_;
  static size_t appendString(uint8_t* out, size_t p, const char* value) {
    uint16_t n = strlen(value); out[p++] = n >> 8; out[p++] = n & 0xff; memcpy(out + p, value, n); return p + n;
  }
  static size_t encodeRemaining(uint8_t* out, uint8_t type, size_t value) {
    size_t p = 0; out[p++] = type; do { uint8_t digit = value % 128; value /= 128; if (value) digit |= 128; out[p++] = digit; } while (value); return p;
  }
  bool waitForPacket(uint8_t expected, uint32_t timeoutMs) {
    uint32_t start = millis();
    while (millis() - start < timeoutMs) { if (client_.available() && (client_.read() & 0xF0) == expected) return true; delay(2); }
    return false;
  }
};

WiFiClient mqttTransport;
SimpleMqtt mqtt(mqttTransport);
WebServer web(80);
uint32_t lastTelemetry = 0;
uint32_t lastMqttReconnect = 0;
bool alarmEnabled = true;
float lastTemperature = NAN;
float lastHumidity = NAN;
int lastLight = 0;
bool lastDhtOk = false;
float tempHistory[REGRESSION_WINDOW] = {0};
size_t historyCount = 0;
size_t historyWrite = 0;

float predictOneHour() {
  if (historyCount < 2) return lastTemperature;
  float sumX = 0, sumY = 0, sumXY = 0, sumX2 = 0;
  for (size_t i = 0; i < historyCount; i++) { float x = (float)i; float y = tempHistory[(historyWrite + REGRESSION_WINDOW - historyCount + i) % REGRESSION_WINDOW]; sumX += x; sumY += y; sumXY += x * y; sumX2 += x * x; }
  float denom = historyCount * sumX2 - sumX * sumX;
  if (fabs(denom) < 0.001f) return lastTemperature;
  float slope = (historyCount * sumXY - sumX * sumY) / denom;
  float forecast = lastTemperature + constrain(slope * 30.0f, -4.0f, 4.0f);
  return constrain(forecast, 16.0f, 30.0f);
}

String makeTelemetryJson() {
  float predicted = predictOneHour();
  bool thresholdAlert = lastDhtOk && (lastTemperature < 16 || lastTemperature > 30 || lastHumidity > 80 || lastHumidity < 20);
  bool predictionAlert = lastDhtOk && (predicted < 16 || predicted > 30);
  String json = "{";
  json += "\"device_id\":\"" + String(MQTT_CLIENT_ID) + "\",";
  json += "\"uptime_s\":" + String(millis() / 1000) + ",";
  json += "\"temperature_c\":" + String(lastTemperature, 1) + ",";
  json += "\"humidity_rh\":" + String(lastHumidity, 1) + ",";
  json += "\"light_raw\":" + String(lastLight) + ",";
  json += "\"predicted_temperature_1h\":" + String(predicted, 1) + ",";
  json += "\"threshold_alert\":" + String(thresholdAlert ? "true" : "false") + ",";
  json += "\"prediction_alert\":" + String(predictionAlert ? "true" : "false") + ",";
  json += "\"alarm_enabled\":" + String(alarmEnabled ? "true" : "false") + ",";
  json += "\"dht_ok\":" + String(lastDhtOk ? "true" : "false") + "}";
  return json;
}

void handleStatus() { web.send(200, "application/json; charset=utf-8", makeTelemetryJson()); }
void handleControl() {
  if (!web.hasArg("alarm")) { web.send(400, "application/json", "{\"error\":\"missing alarm=0|1\"}"); return; }
  alarmEnabled = web.arg("alarm") != "0";
  digitalWrite(STATUS_PIN, alarmEnabled ? LOW : HIGH);
  web.send(200, "application/json", String("{\"alarm_enabled\":") + (alarmEnabled ? "true" : "false") + "}");
}

void connectWiFi() {
  WiFi.disconnect(true, true);
  delay(300);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.printf("Connecting to Wi-Fi: %s", WIFI_SSID);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) { delay(500); Serial.print('.'); }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) Serial.printf("Wi-Fi connected, IP=%s\n", WiFi.localIP().toString().c_str());
  else Serial.println("Wi-Fi connection timed out; will retry in loop.");
}

void setup() {
  Serial.begin(115200);
  pinMode(STATUS_PIN, OUTPUT); digitalWrite(STATUS_PIN, LOW);
  analogReadResolution(12);
  web.on("/api/status", HTTP_GET, handleStatus);
  web.on("/api/control", HTTP_GET, handleControl);
  web.onNotFound([]() { web.send(404, "application/json", "{\"error\":\"not found\"}"); });
  connectWiFi(); discoverBroker(); web.begin();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) { connectWiFi(); delay(100); return; }
  web.handleClient(); mqtt.loop();
  if (!mqtt.connected() && millis() - lastMqttReconnect >= MQTT_RECONNECT_INTERVAL_MS) {
    lastMqttReconnect = millis();
    if (mqtt.connect(MQTT_CLIENT_ID, MQTT_USER, MQTT_PASSWORD)) {
      Serial.println("MQTT connected");
    } else {
      // 连不上时重新广播找一次 broker（电脑 IP 可能变了）
      discoverBroker();
      Serial.println(mqtt.connect(MQTT_CLIENT_ID, MQTT_USER, MQTT_PASSWORD) ? "MQTT connected" : "MQTT connect failed");
    }
  }
  if (millis() - lastTelemetry < TELEMETRY_INTERVAL_MS) return;
  lastTelemetry = millis();
  lastDhtOk = readDht11(lastTemperature, lastHumidity);
  // 模拟 0~4095 的光照 ADC 值。
  lastLight = (int)(2100 + 1100 * sin(millis() / 50.0f));
  if (lastDhtOk) { tempHistory[historyWrite] = lastTemperature; historyWrite = (historyWrite + 1) % REGRESSION_WINDOW; if (historyCount < REGRESSION_WINDOW) historyCount++; }
  String payload = makeTelemetryJson();
  Serial.println(payload);
  if (mqtt.connected()) mqtt.publish(MQTT_TOPIC, payload);
  if (alarmEnabled && payload.indexOf("\"threshold_alert\":true") >= 0) digitalWrite(STATUS_PIN, millis() % 1000 < 200 ? HIGH : LOW);
}
