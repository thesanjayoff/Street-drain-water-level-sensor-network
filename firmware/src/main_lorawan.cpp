#if defined(NEERMATTAM_TRANSPORT_LORAWAN)

#include <Arduino.h>
#include <RadioLib.h>
#include <Wire.h>
#include <Adafruit_BME280.h>
#include <esp_task_wdt.h>
#include <soc/soc.h>
#include <soc/rtc_cntl_reg.h>

#include "app_config.h"
#include "measurement.h"
#include "adaptive_sampler.h"
#include "payload.h"
#include "downlink_auth.h"
#include "ring_buffer.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets_template.h"
#endif

// RadioLib SX1262 LoRaWAN IN865 node
static SX1262 radio = new Module(Pins::LORA_NSS, Pins::LORA_DIO1, Pins::LORA_RESET, Pins::LORA_BUSY);
static LoRaWANNode node(&radio, &IN865);

// RTC-retained state across deep sleep (persists OTAA session & fair-use airtime budget)
RTC_DATA_ATTR static uint8_t  rtc_lw_session[RADIOLIB_LORAWAN_SESSION_BUF_SIZE]{};
RTC_DATA_ATTR static bool     rtc_joined = false;
RTC_DATA_ATTR static uint16_t rtc_prev_dist_mm = 0xFFFF;
RTC_DATA_ATTR static uint16_t rtc_prev_level_mm = 0xFFFF;
RTC_DATA_ATTR static uint8_t  rtc_stuck_count = 0;
RTC_DATA_ATTR static uint8_t  rtc_prev_class = LVL_NORMAL;
RTC_DATA_ATTR static uint16_t rtc_last_sleep_s = 900;
RTC_DATA_ATTR static uint32_t rtc_cycle_count = 0;
RTC_DATA_ATTR static uint32_t rtc_uptime_epoch_s = 0;
RTC_DATA_ATTR static uint8_t  rtc_last_error = 0;
RTC_DATA_ATTR static uint8_t  rtc_confirmed_today = 0;
RTC_DATA_ATTR static uint32_t rtc_airtime_ms_window = 0;
RTC_DATA_ATTR static DownlinkState rtc_dl_state{DEFAULT_SITE_CONFIG, DEFAULT_SITE_CONFIG, false, 0, 0, 0, false};
RTC_DATA_ATTR static RingBuffer<BufferedUplink, 24> rtc_backlog;

static volatile uint16_t isr_rain_tips = 0;
void IRAM_ATTR on_rain_tip() { ++isr_rain_tips; }

// Fair-use TTN / community airtime cap (~30 s / 24 h = 30,000 ms)
constexpr uint32_t DAILY_AIRTIME_BUDGET_MS = 30000;
constexpr uint8_t  MAX_CONFIRMED_PER_DAY   = 4;

static uint16_t read_ultrasonic_once_mm() {
    digitalWrite(Pins::ULTRASONIC_TRIG, LOW);
    delayMicroseconds(2);
    digitalWrite(Pins::ULTRASONIC_TRIG, HIGH);
    delayMicroseconds(15);
    digitalWrite(Pins::ULTRASONIC_TRIG, LOW);
    unsigned long us = pulseIn(Pins::ULTRASONIC_ECHO, HIGH, 30000UL);
    if (us == 0) return 0;
    return static_cast<uint16_t>((us * 1717UL) / 10000UL);
}

static uint16_t read_battery_mv() {
    return static_cast<uint16_t>(analogReadMilliVolts(Pins::BATT_ADC) * 2);
}

static bool ensure_lorawan_joined() {
    if (radio.begin() != RADIOLIB_ERR_NONE) {
        rtc_last_error = 10;
        return false;
    }
    // Enforce safe IN865 TX power ceiling (+14 dBm default; ADR may lower further)
    radio.setOutputPower(14);
    node.setADR(true);

    uint8_t appKey[16] = LORAWAN_APP_KEY;
    uint8_t nwkKey[16] = LORAWAN_NWK_KEY;
    node.beginOTAA(LORAWAN_JOIN_EUI, LORAWAN_DEV_EUI, nwkKey, appKey);

    if (rtc_joined) {
        if (node.restoreSession(rtc_lw_session) == RADIOLIB_ERR_NONE) {
            return true;
        }
    }
    int16_t st = node.activateOTAA();
    if (st == RADIOLIB_LORAWAN_NEW_SESSION || st == RADIOLIB_ERR_NONE) {
        rtc_joined = true;
        node.saveSession(rtc_lw_session);
        return true;
    }
    rtc_last_error = 11;
    return false;
}

static void handle_downlink_if_any(uint8_t fport, const uint8_t* dl_buf, size_t dl_len) {
    if (fport == 10 && dl_len == DOWNLINK_CFG_LEN) {
        const char* secret = DOWNLINK_HMAC_SECRET;
        DownlinkApplyResult res = apply_authenticated_downlink(
            rtc_dl_state,
            dl_buf,
            dl_len,
            reinterpret_cast<const uint8_t*>(secret),
            strlen(secret),
            rtc_uptime_epoch_s
        );
        if (!res.accepted) {
            rtc_last_error = 21;
        }
    }
}

void setup() {
    Serial.begin(115200);
    WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 1);
    esp_task_wdt_init(20, true);
    esp_task_wdt_add(NULL);

    pinMode(Pins::SENSOR_PWR_EN, OUTPUT);
    pinMode(Pins::ULTRASONIC_TRIG, OUTPUT);
    pinMode(Pins::ULTRASONIC_ECHO, INPUT);
    pinMode(Pins::FLOAT_SW_INT, INPUT_PULLUP);
    pinMode(Pins::RAIN_GAUGE_INT, INPUT_PULLUP);
    attachInterrupt(digitalPinToInterrupt(Pins::RAIN_GAUGE_INT), on_rain_tip, FALLING);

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
    for (uint8_t i = 0; i < rtc_dl_state.active_cfg.burst_samples; ++i) {
        samples[i] = read_ultrasonic_once_mm();
        delay(65);
        esp_task_wdt_reset();
    }
    digitalWrite(Pins::SENSOR_PWR_EN, LOW);

    MeasurementResult meas = process_distance_burst(
        samples,
        rtc_dl_state.active_cfg.burst_samples,
        temp_c,
        temp_ok,
        rtc_dl_state.active_cfg.mounting_height_mm,
        rtc_prev_dist_mm,
        &rtc_stuck_count
    );
    if (meas.has_distance) rtc_prev_dist_mm = meas.raw_distance_mm;

    // Automatic rollback if remote config broke measurements for 3 consecutive cycles
    if (check_and_rollback_if_unhealthy(rtc_dl_state, (meas.quality_flags & QF_VALID) != 0)) {
        rtc_last_error = 22;
    }

    bool float_active = (digitalRead(Pins::FLOAT_SW_INT) == LOW);
    uint16_t batt_mv = read_battery_mv();
    uint16_t rain_tips = isr_rain_tips;
    isr_rain_tips = 0;
    bool hb_due = (rtc_cycle_count % 12 == 0);

    AdaptiveDecision dec = evaluate_adaptive_sampling(
        rtc_dl_state.active_cfg,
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

    // Reset daily airtime & confirmed uplink counters every ~24h
    if ((rtc_cycle_count % 96) == 0) {
        rtc_airtime_ms_window = 0;
        rtc_confirmed_today = 0;
    }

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

    bool can_tx = (rtc_airtime_ms_window < DAILY_AIRTIME_BUDGET_MS);
    if (can_tx && ensure_lorawan_joined()) {
        uint8_t dl_buf[64]{};
        size_t dl_len = sizeof(dl_buf);
        LoRaWANEvent_t evt{};
        bool confirmed = (dec.level_class >= LVL_HIGH && dec.immediate_tx && rtc_confirmed_today < MAX_CONFIRMED_PER_DAY);
        if (confirmed) ++rtc_confirmed_today;

        uint8_t fport = hb_due ? 2 : 1;
        int16_t st = node.sendReceive(raw, raw_len, fport, dl_buf, &dl_len, confirmed, nullptr, &evt);
        if (st >= RADIOLIB_ERR_NONE) {
            rtc_airtime_ms_window += 180;  // conservative SF9/14B airtime estimate
            rtc_last_error = 0;
            node.saveSession(rtc_lw_session);
            if (dl_len > 0) {
                handle_downlink_if_any(evt.fPort, dl_buf, dl_len);
            }
            // Replay up to 1 buffered uplink per wake to respect airtime limits
            BufferedUplink old_item;
            if (rtc_backlog.pop(old_item)) {
                node.sendReceive(old_item.bytes, old_item.len, 1, false);
                rtc_airtime_ms_window += 180;
            }
        } else {
            BufferedUplink b{};
            b.len = static_cast<uint8_t>(raw_len);
            for (size_t i = 0; i < raw_len; ++i) b.bytes[i] = raw[i];
            b.captured_epoch_s = rtc_uptime_epoch_s;
            rtc_backlog.push(b);
            rtc_last_error = 12;
        }
    } else {
        BufferedUplink b{};
        b.len = static_cast<uint8_t>(raw_len);
        for (size_t i = 0; i < raw_len; ++i) b.bytes[i] = raw[i];
        b.captured_epoch_s = rtc_uptime_epoch_s;
        rtc_backlog.push(b);
    }

    radio.sleep(false);
    rtc_last_sleep_s = dec.next_sleep_s;
    rtc_uptime_epoch_s += dec.next_sleep_s;
    ++rtc_cycle_count;
    esp_sleep_enable_timer_wakeup(static_cast<uint64_t>(dec.next_sleep_s) * 1000000ULL);
    esp_deep_sleep_start();
}

void loop() {}

#endif
