#if defined(NEERMATTAM_TRANSPORT_WIFI_MQTT)

#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <Wire.h>
#include <Adafruit_BME280.h>
#include <esp_task_wdt.h>
#include <soc/soc.h>
#include <soc/rtc_cntl_reg.h>
#include <mbedtls/base64.h>

#include "app_config.h"
#include "measurement.h"
#include "adaptive_sampler.h"
#include "payload.h"
#include "ring_buffer.h"

// Provide local firmware/include/secrets.h (gitignored) with WIFI_SSID, WIFI_PASS, MQTT_HOST, DEV_EUI, SITE_ID
#if __has_include("secrets.h")
#include "secrets.h"
#else
#define WIFI_SSID "REPLACE_ME_SSID"
#define WIFI_PASS "REPLACE_ME_PASS"
#define MQTT_HOST "192.168.1.10"
#define MQTT_PORT 1883
#define NODE_DEV_EUI "0080E11500010001"
#define NODE_SITE_ID "site-01"
#endif

// RTC-persistent state across deep sleep cycles
RTC_DATA_ATTR static uint32_t rtc_seq = 1;
RTC_DATA_ATTR static uint16_t rtc_prev_dist_mm = 0xFFFF;
RTC_DATA_ATTR static uint16_t rtc_prev_level_mm = 0xFFFF;
RTC_DATA_ATTR static uint8_t  rtc_stuck_count = 0;
RTC_DATA_ATTR static uint8_t  rtc_prev_class = LVL_NORMAL;
RTC_DATA_ATTR static uint16_t rtc_last_sleep_s = 900;
RTC_DATA_ATTR static uint32_t rtc_cycle_count = 0;
RTC_DATA_ATTR static uint8_t  rtc_last_error = 0;
RTC_DATA_ATTR static RingBuffer<BufferedUplink, 24> rtc_backlog;
RTC_DATA_ATTR static RingBuffer<FieldLogEntry, 16> rtc_field_log;

static volatile uint16_t isr_rain_tips = 0;

void IRAM_ATTR on_rain_tip() {
    ++isr_rain_tips;
}

static void log_field(uint8_t code, int16_t detail) {
    rtc_field_log.push(FieldLogEntry{static_cast<uint32_t>(millis() / 1000), code, detail});
}

static uint16_t read_ultrasonic_once_mm() {
    digitalWrite(Pins::ULTRASONIC_TRIG, LOW);
    delayMicroseconds(2);
    digitalWrite(Pins::ULTRASONIC_TRIG, HIGH);
    delayMicroseconds(15);
    digitalWrite(Pins::ULTRASONIC_TRIG, LOW);

    unsigned long us = pulseIn(Pins::ULTRASONIC_ECHO, HIGH, 30000UL);
    if (us == 0) return 0;
    // Standard 20 C scale (0.34342 mm/us / 2)
    return static_cast<uint16_t>((us * 1717UL) / 10000UL);
}

static uint16_t read_battery_mv() {
    uint32_t mv = analogReadMilliVolts(Pins::BATT_ADC);
    return static_cast<uint16_t>(mv * 2);  // 1:1 resistor divider
}

static bool publish_mqtt_frame(const uint8_t* frame, size_t len, uint32_t seq, int rssi) {
    WiFiClient wifi;
    PubSubClient mqtt(wifi);
    mqtt.setServer(MQTT_HOST, MQTT_PORT);
    if (!mqtt.connect(NODE_DEV_EUI)) {
        return false;
    }

    char b64[48];
    size_t olen = 0;
    mbedtls_base64_encode(reinterpret_cast<unsigned char*>(b64), sizeof(b64), &olen, frame, len);
    b64[olen] = '\0';

    char topic[96];
    snprintf(topic, sizeof(topic), "neermattam/v1/nodes/%s/uplink", NODE_DEV_EUI);

    char json_buf[256];
    snprintf(
        json_buf,
        sizeof(json_buf),
        "{\"dev_eui\":\"%s\",\"site_id\":\"%s\",\"transport\":\"wifi_mqtt\",\"seq\":%lu,\"rssi\":%d,\"payload_b64\":\"%s\"}",
        NODE_DEV_EUI,
        NODE_SITE_ID,
        static_cast<unsigned long>(seq),
        rssi,
        b64
    );

    bool ok = mqtt.publish(topic, json_buf);
    mqtt.loop();
    mqtt.disconnect();
    return ok;
}

void setup() {
    Serial.begin(115200);
    // Enable hardware brownout detector and 15-second task watchdog
    WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 1);
    esp_task_wdt_init(15, true);
    esp_task_wdt_add(NULL);

    pinMode(Pins::SENSOR_PWR_EN, OUTPUT);
    pinMode(Pins::ULTRASONIC_TRIG, OUTPUT);
    pinMode(Pins::ULTRASONIC_ECHO, INPUT);
    pinMode(Pins::FLOAT_SW_INT, INPUT_PULLUP);
    pinMode(Pins::RAIN_GAUGE_INT, INPUT_PULLUP);
    attachInterrupt(digitalPinToInterrupt(Pins::RAIN_GAUGE_INT), on_rain_tip, FALLING);

    // Power ultrasonic + BME280 sensor rail
    digitalWrite(Pins::SENSOR_PWR_EN, HIGH);
    delay(80);

    float temp_c = 28.0f;
    bool temp_ok = false;
    Wire.begin(Pins::I2C_SDA, Pins::I2C_SCL);
    Adafruit_BME280 bme;
    if (bme.begin(0x76)) {
        temp_c = bme.readTemperature();
        temp_ok = !isnan(temp_c);
    }

    uint16_t samples[DEFAULT_BURST_SAMPLES]{};
    for (uint8_t i = 0; i < DEFAULT_BURST_SAMPLES; ++i) {
        samples[i] = read_ultrasonic_once_mm();
        delay(65);  // avoid cross-echo reverberation
        esp_task_wdt_reset();
    }
    digitalWrite(Pins::SENSOR_PWR_EN, LOW);

    MeasurementResult meas = process_distance_burst(
        samples,
        DEFAULT_BURST_SAMPLES,
        temp_c,
        temp_ok,
        DEFAULT_SITE_CONFIG.mounting_height_mm,
        rtc_prev_dist_mm,
        &rtc_stuck_count
    );
    if (meas.has_distance) {
        rtc_prev_dist_mm = meas.raw_distance_mm;
    }

    bool float_active = (digitalRead(Pins::FLOAT_SW_INT) == LOW);
    uint16_t batt_mv = read_battery_mv();
    uint16_t rain_tips = isr_rain_tips;
    isr_rain_tips = 0;
    bool hb_due = (rtc_cycle_count % 12 == 0);

    AdaptiveDecision dec = evaluate_adaptive_sampling(
        DEFAULT_SITE_CONFIG,
        meas.water_level_mm,
        meas.has_level,
        rtc_prev_level_mm,
        rtc_last_sleep_s,
        static_cast<LevelClass>(rtc_prev_class),
        float_active,
        batt_mv,
        rain_tips,
        hb_due
    );
    if (meas.has_level) rtc_prev_level_mm = meas.water_level_mm;
    rtc_prev_class = dec.level_class;
    rtc_last_sleep_s = dec.next_sleep_s;
    ++rtc_cycle_count;

    UplinkFrameData frame{};
    frame.sensor_type = SENSOR_ULTRASONIC;
    frame.timestamp_offset_s = 0;
    frame.water_level_mm = meas.has_level ? meas.water_level_mm : PAYLOAD_INVALID_U16;
    frame.raw_distance_mm = meas.has_distance ? meas.raw_distance_mm : PAYLOAD_INVALID_U16;
    frame.quality_flags = meas.quality_flags;
    frame.battery_mv = batt_mv;
    frame.temp_c = temp_ok ? temp_c : NAN;
    frame.alarm_bits = dec.alarm_bits;
    frame.rain_tips = rain_tips;
    frame.include_heartbeat = hb_due;
    frame.fw_major = NEERMATTAM_FW_MAJOR;
    frame.fw_minor = NEERMATTAM_FW_MINOR;
    frame.fw_patch = NEERMATTAM_FW_PATCH;
    frame.last_error_code = rtc_last_error;

    uint8_t raw[PAYLOAD_HEARTBEAT_LEN];
    size_t raw_len = encode_uplink_frame(frame, raw, sizeof(raw));

    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    unsigned long start_ms = millis();
    while (WiFi.status() != WL_CONNECTED && (millis() - start_ms) < 8000) {
        delay(100);
        esp_task_wdt_reset();
    }

    if (WiFi.status() == WL_CONNECTED) {
        int rssi = WiFi.RSSI();
        // Flush any buffered uplinks first
        BufferedUplink old_item;
        while (rtc_backlog.peek(old_item)) {
            if (!publish_mqtt_frame(old_item.bytes, old_item.len, rtc_seq++, rssi)) {
                rtc_last_error = 2;
                break;
            }
            rtc_backlog.pop(old_item);
        }
        if (!publish_mqtt_frame(raw, raw_len, rtc_seq++, rssi)) {
            BufferedUplink b{};
            b.len = static_cast<uint8_t>(raw_len);
            for (size_t i = 0; i < raw_len; ++i) b.bytes[i] = raw[i];
            rtc_backlog.push(b);
            rtc_last_error = 3;
            log_field(3, static_cast<int16_t>(meas.water_level_mm));
        } else {
            rtc_last_error = 0;
        }
    } else {
        BufferedUplink b{};
        b.len = static_cast<uint8_t>(raw_len);
        for (size_t i = 0; i < raw_len; ++i) b.bytes[i] = raw[i];
        rtc_backlog.push(b);
        rtc_last_error = 1;
        log_field(1, static_cast<int16_t>(rtc_backlog.size()));
    }

    WiFi.disconnect(true);
    esp_sleep_enable_timer_wakeup(static_cast<uint64_t>(dec.next_sleep_s) * 1000000ULL);
    esp_deep_sleep_start();
}

void loop() {}

#endif
