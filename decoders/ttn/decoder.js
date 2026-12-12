/**
 * Neermattam The Things Stack (TTS / TTN v3) Payload Formatter (IN865)
 * Reuses the exact v1 binary schema from decoders/chirpstack/decoder.js.
 */

var chirp = typeof require !== "undefined" ? require("../chirpstack/decoder.js") : null;

function crc8Ccitt(bytes, len) {
  var crc = 0x00;
  for (var i = 0; i < len; i++) {
    crc ^= bytes[i] & 0xff;
    for (var b = 0; b < 8; b++) {
      crc = (crc & 0x80) ? (((crc << 1) ^ 0x07) & 0xff) : ((crc << 1) & 0xff);
    }
  }
  return crc;
}

function decodeUplink(input) {
  if (chirp && chirp.decodeUplink) {
    return chirp.decodeUplink(input);
  }
  var bytes = input.bytes || [];
  if (bytes.length !== 14 && bytes.length !== 18) {
    return { errors: ["Invalid payload length: " + bytes.length], warnings: [] };
  }
  if ((bytes[13] & 0xff) !== crc8Ccitt(bytes, 13)) {
    return { errors: ["CRC mismatch"], warnings: [] };
  }
  var verSensor = bytes[0] & 0xff;
  var version = (verSensor >> 4) & 0x0f;
  if (version !== 1) {
    return { errors: ["Unsupported payload version: " + version], warnings: [] };
  }
  var SENSOR_TYPES = ["ultrasonic", "radar", "pressure", "flow"];
  var levelRaw = ((bytes[3] << 8) | bytes[4]) >>> 0;
  var distRaw = ((bytes[5] << 8) | bytes[6]) >>> 0;
  var battRaw = bytes[8] & 0xff;
  var tempSigned = bytes[9] > 127 ? bytes[9] - 256 : bytes[9];
  var qMask = bytes[7] & 0xff;
  var aMask = bytes[10] & 0xff;
  var data = {
    version: version,
    sensor_type: SENSOR_TYPES[verSensor & 0x0f] || "unknown",
    timestamp_offset_s: ((bytes[1] << 8) | bytes[2]) >>> 0,
    water_level_mm: levelRaw === 0xffff ? null : levelRaw,
    raw_distance_mm: distRaw === 0xffff ? null : distRaw,
    quality_flags_mask: qMask,
    battery_mv: battRaw === 0xff ? null : 2500 + battRaw * 10,
    temp_c: tempSigned === -128 ? null : tempSigned / 2.0,
    alarm_bits_mask: aMask,
    rain_tips: ((bytes[11] << 8) | bytes[12]) >>> 0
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
