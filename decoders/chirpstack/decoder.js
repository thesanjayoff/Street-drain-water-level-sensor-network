/**
 * Neermattam ChirpStack v4 Payload Codec (IN865 / LoRaWAN)
 * Matches backend/app/payload/codec.py (v1 binary frame: 14 or 18 bytes).
 */

function crc8Ccitt(bytes, len) {
  var crc = 0x00;
  for (var i = 0; i < len; i++) {
    crc ^= bytes[i] & 0xff;
    for (var b = 0; b < 8; b++) {
      if (crc & 0x80) {
        crc = ((crc << 1) ^ 0x07) & 0xff;
      } else {
        crc = (crc << 1) & 0xff;
      }
    }
  }
  return crc;
}

function decodeQualityFlags(mask) {
  return {
    valid: (mask & 0x01) !== 0,
    out_of_range: (mask & 0x02) !== 0,
    blind_zone: (mask & 0x04) !== 0,
    stuck_echo: (mask & 0x08) !== 0,
    high_variance_foam: (mask & 0x10) !== 0,
    temp_fallback: (mask & 0x20) !== 0,
    buffered_replay: (mask & 0x40) !== 0,
    hardware_fault: (mask & 0x80) !== 0
  };
}

function decodeAlarms(mask) {
  return {
    rising_threshold: (mask & 0x01) !== 0,
    high_threshold: (mask & 0x02) !== 0,
    overflow_threshold: (mask & 0x04) !== 0,
    float_switch_active: (mask & 0x08) !== 0,
    tilt_or_tamper: (mask & 0x10) !== 0,
    low_battery: (mask & 0x20) !== 0,
    rain_active: (mask & 0x40) !== 0,
    heartbeat: (mask & 0x80) !== 0
  };
}

var SENSOR_TYPES = ["ultrasonic", "radar", "pressure", "flow"];

function decodeUplink(input) {
  var bytes = input.bytes || [];
  if (bytes.length !== 14 && bytes.length !== 18) {
    return { errors: ["Invalid payload length: " + bytes.length] };
  }
  var expectedCrc = crc8Ccitt(bytes, 13);
  if ((bytes[13] & 0xff) !== expectedCrc) {
    return { errors: ["CRC mismatch"] };
  }

  var verSensor = bytes[0] & 0xff;
  var version = (verSensor >> 4) & 0x0f;
  if (version !== 1) {
    return { errors: ["Unsupported payload version: " + version] };
  }
  var sensorIdx = verSensor & 0x0f;
  var tsOffset = ((bytes[1] << 8) | bytes[2]) >>> 0;
  var levelRaw = ((bytes[3] << 8) | bytes[4]) >>> 0;
  var distRaw = ((bytes[5] << 8) | bytes[6]) >>> 0;
  var qualityMask = bytes[7] & 0xff;
  var battRaw = bytes[8] & 0xff;
  var tempSigned = bytes[9] > 127 ? bytes[9] - 256 : bytes[9];
  var alarmMask = bytes[10] & 0xff;
  var rainTips = ((bytes[11] << 8) | bytes[12]) >>> 0;

  var data = {
    version: version,
    sensor_type: SENSOR_TYPES[sensorIdx] || "unknown",
    timestamp_offset_s: tsOffset,
    water_level_mm: levelRaw === 0xffff ? null : levelRaw,
    raw_distance_mm: distRaw === 0xffff ? null : distRaw,
    quality_flags_mask: qualityMask,
    quality_flags: decodeQualityFlags(qualityMask),
    battery_mv: battRaw === 0xff ? null : 2500 + battRaw * 10,
    temp_c: tempSigned === -128 ? null : tempSigned / 2.0,
    alarm_bits_mask: alarmMask,
    alarms: decodeAlarms(alarmMask),
    rain_tips: rainTips
  };

  if (bytes.length === 18) {
    data.fw_version = bytes[14] + "." + bytes[15] + "." + bytes[16];
    data.last_error_code = bytes[17] & 0xff;
  }

  return { data: data, warnings: [] };
}

if (typeof module !== "undefined") {
  module.exports = { decodeUplink: decodeUplink };
}
