"""Compact binary payload encoder/decoder for Neermattam sensor nodes.

Uplink frame v1 (14 bytes, big-endian):
  Byte 0     : version_sensor  -> high nibble = version (1), low nibble = sensor_type
               (0=ultrasonic, 1=radar, 2=pressure, 3=flow)
  Bytes 1..2 : timestamp_offset_s (uint16) -> 0 for live, >0 for buffered backlog age (s)
  Bytes 3..4 : water_level_mm     (uint16) -> 0xFFFF means invalid/unavailable
  Bytes 5..6 : raw_distance_mm    (uint16) -> 0xFFFF means invalid/echo timeout
  Byte 7     : quality_flags      (uint8 bitmask):
               bit 0 (0x01) = VALID
               bit 1 (0x02) = OUT_OF_RANGE
               bit 2 (0x04) = BLIND_ZONE
               bit 3 (0x08) = STUCK_ECHO
               bit 4 (0x10) = HIGH_VARIANCE_FOAM
               bit 5 (0x20) = TEMP_FALLBACK
               bit 6 (0x40) = BUFFERED_REPLAY
               bit 7 (0x80) = HARDWARE_FAULT
  Byte 8     : battery_encoded    (uint8) -> battery_mv = 2500 + byte * 10 (0xFF = unknown)
  Byte 9     : temp_encoded       (int8)  -> temp_c = byte / 2.0 (-128 = unknown)
  Byte 10    : alarm_bits         (uint8 bitmask):
               bit 0 (0x01) = RISING_THRESHOLD
               bit 1 (0x02) = HIGH_THRESHOLD
               bit 2 (0x04) = OVERFLOW_THRESHOLD
               bit 3 (0x08) = FLOAT_SWITCH_ACTIVE
               bit 4 (0x10) = TILT_OR_TAMPER
               bit 5 (0x20) = LOW_BATTERY
               bit 6 (0x40) = RAIN_ACTIVE
               bit 7 (0x80) = HEARTBEAT
  Bytes 11..12 : rain_tips        (uint16) -> tipping-bucket count since last cycle
  Byte 13    : crc8               (uint8) -> CRC-8/CCITT (poly 0x07, init 0x00) over bytes 0..12

Optional Heartbeat Extension (fPort 2, 18 bytes):
  Bytes 0..13 : same base frame (with HEARTBEAT bit set)
  Byte 14     : fw_major (uint8)
  Byte 15     : fw_minor (uint8)
  Byte 16     : fw_patch (uint8)
  Byte 17     : last_error_code (uint8)

Authenticated Downlink Config Command (fPort 10, 20 bytes):
  Byte 0      : cmd_version_type (high nibble=1, low nibble: 1=SET_SITE_CFG, 2=ROLLBACK, 3=REBOOT_SAFE)
  Bytes 1..2  : seq_nonce (uint16, strictly monotonic anti-replay counter)
  Bytes 3..4  : mounting_height_mm (uint16)
  Bytes 5..6  : drain_depth_mm (uint16)
  Bytes 7..8  : watch_threshold_mm (uint16)
  Bytes 9..10 : high_threshold_mm (uint16)
  Bytes 11..12: overflow_threshold_mm (uint16)
  Bytes 13..14: calm_interval_s (uint16)
  Byte 15     : fast_interval_s (uint8, in 10s units -> 6 = 60s)
  Bytes 16..19: hmac_tag4 (first 4 bytes of HMAC-SHA256 over bytes 0..15)
"""

from __future__ import annotations

import hashlib
import hmac
import struct
from dataclasses import dataclass
from enum import IntEnum, IntFlag


PAYLOAD_VERSION = 1
BASE_FRAME_LEN = 14
HEARTBEAT_FRAME_LEN = 18
DOWNLINK_CFG_LEN = 20
INVALID_U16 = 0xFFFF


class SensorType(IntEnum):
    ULTRASONIC = 0
    RADAR = 1
    PRESSURE = 2
    FLOW = 3


class QualityFlag(IntFlag):
    NONE = 0
    VALID = 0x01
    OUT_OF_RANGE = 0x02
    BLIND_ZONE = 0x04
    STUCK_ECHO = 0x08
    HIGH_VARIANCE_FOAM = 0x10
    TEMP_FALLBACK = 0x20
    BUFFERED_REPLAY = 0x40
    HARDWARE_FAULT = 0x80


class AlarmBit(IntFlag):
    NONE = 0
    RISING_THRESHOLD = 0x01
    HIGH_THRESHOLD = 0x02
    OVERFLOW_THRESHOLD = 0x04
    FLOAT_SWITCH_ACTIVE = 0x08
    TILT_OR_TAMPER = 0x10
    LOW_BATTERY = 0x20
    RAIN_ACTIVE = 0x40
    HEARTBEAT = 0x80


class DownlinkCmdType(IntEnum):
    SET_SITE_CFG = 1
    ROLLBACK = 2
    REBOOT_SAFE = 3


def crc8_ccitt(data: bytes) -> int:
    """Compute CRC-8/CCITT (poly 0x07, init 0x00) matching firmware C++ implementation."""
    crc = 0x00
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x07) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def encode_battery_mv(battery_mv: int | None) -> int:
    if battery_mv is None:
        return 0xFF
    clamped = max(2500, min(5040, int(battery_mv)))
    return round((clamped - 2500) / 10)


def decode_battery_mv(encoded: int) -> int | None:
    if encoded == 0xFF:
        return None
    return 2500 + encoded * 10


def encode_temp_c(temp_c: float | None) -> int:
    if temp_c is None:
        return -128
    clamped = max(-63.5, min(63.5, float(temp_c)))
    return int(round(clamped * 2.0))


def decode_temp_c(encoded_signed: int) -> float | None:
    if encoded_signed == -128:
        return None
    return encoded_signed / 2.0


@dataclass
class UplinkPayload:
    sensor_type: SensorType = SensorType.ULTRASONIC
    timestamp_offset_s: int = 0
    water_level_mm: int | None = 0
    raw_distance_mm: int | None = 0
    quality_flags: QualityFlag = QualityFlag.VALID
    battery_mv: int | None = 3300
    temp_c: float | None = 28.0
    alarm_bits: AlarmBit = AlarmBit.NONE
    rain_tips: int = 0
    version: int = PAYLOAD_VERSION
    fw_version: str | None = None
    last_error_code: int | None = None


def encode_uplink(payload: UplinkPayload) -> bytes:
    if payload.version != PAYLOAD_VERSION:
        raise ValueError(f"Unsupported payload version: {payload.version}")
    ver_sensor = ((payload.version & 0x0F) << 4) | (int(payload.sensor_type) & 0x0F)
    ts_off = max(0, min(0xFFFF, int(payload.timestamp_offset_s)))
    level_u16 = INVALID_U16 if payload.water_level_mm is None else max(0, min(0xFFFE, int(payload.water_level_mm)))
    dist_u16 = INVALID_U16 if payload.raw_distance_mm is None else max(0, min(0xFFFE, int(payload.raw_distance_mm)))
    qflags = int(payload.quality_flags) & 0xFF
    batt = encode_battery_mv(payload.battery_mv)
    temp = encode_temp_c(payload.temp_c)
    alarms = int(payload.alarm_bits) & 0xFF
    rain = max(0, min(0xFFFF, int(payload.rain_tips)))

    body = struct.pack(
        ">BHHHBBbBH",
        ver_sensor,
        ts_off,
        level_u16,
        dist_u16,
        qflags,
        batt,
        temp,
        alarms,
        rain,
    )
    crc = crc8_ccitt(body)
    frame = body + bytes([crc])

    if payload.fw_version is not None:
        parts = [int(p) for p in payload.fw_version.split(".")]
        if len(parts) != 3:
            raise ValueError("fw_version must be semver 'major.minor.patch'")
        err = int(payload.last_error_code or 0) & 0xFF
        frame += struct.pack(">BBBB", parts[0] & 0xFF, parts[1] & 0xFF, parts[2] & 0xFF, err)

    return frame


def decode_uplink(raw: bytes) -> UplinkPayload:
    if len(raw) not in (BASE_FRAME_LEN, HEARTBEAT_FRAME_LEN):
        raise ValueError(f"Invalid uplink frame length {len(raw)}; expected 14 or 18 bytes")

    body = raw[:13]
    expected_crc = crc8_ccitt(body)
    actual_crc = raw[13]
    if actual_crc != expected_crc:
        raise ValueError(f"CRC mismatch: got 0x{actual_crc:02x}, expected 0x{expected_crc:02x}")

    ver_sensor, ts_off, level_u16, dist_u16, qflags, batt, temp_s, alarms, rain = struct.unpack(
        ">BHHHBBbBH", body
    )
    version = (ver_sensor >> 4) & 0x0F
    if version != PAYLOAD_VERSION:
        raise ValueError(f"Unsupported payload version: {version}")

    sensor_type = SensorType(ver_sensor & 0x0F)
    fw_version = None
    last_error_code = None
    if len(raw) == HEARTBEAT_FRAME_LEN:
        maj, mino, pat, err = struct.unpack(">BBBB", raw[14:18])
        fw_version = f"{maj}.{mino}.{pat}"
        last_error_code = err

    return UplinkPayload(
        version=version,
        sensor_type=sensor_type,
        timestamp_offset_s=ts_off,
        water_level_mm=None if level_u16 == INVALID_U16 else level_u16,
        raw_distance_mm=None if dist_u16 == INVALID_U16 else dist_u16,
        quality_flags=QualityFlag(qflags),
        battery_mv=decode_battery_mv(batt),
        temp_c=decode_temp_c(temp_s),
        alarm_bits=AlarmBit(alarms),
        rain_tips=rain,
        fw_version=fw_version,
        last_error_code=last_error_code,
    )


@dataclass
class DownlinkConfigCommand:
    cmd_type: DownlinkCmdType
    seq_nonce: int
    mounting_height_mm: int
    drain_depth_mm: int
    watch_threshold_mm: int
    high_threshold_mm: int
    overflow_threshold_mm: int
    calm_interval_s: int = 900
    fast_interval_s: int = 120


def encode_downlink_config(cmd: DownlinkConfigCommand, secret: str) -> bytes:
    ver_cmd = ((PAYLOAD_VERSION & 0x0F) << 4) | (int(cmd.cmd_type) & 0x0F)
    fast_10s = max(1, min(255, int(round(cmd.fast_interval_s / 10.0))))
    header = struct.pack(
        ">BHHHHHHHB",
        ver_cmd,
        cmd.seq_nonce & 0xFFFF,
        cmd.mounting_height_mm & 0xFFFF,
        cmd.drain_depth_mm & 0xFFFF,
        cmd.watch_threshold_mm & 0xFFFF,
        cmd.high_threshold_mm & 0xFFFF,
        cmd.overflow_threshold_mm & 0xFFFF,
        cmd.calm_interval_s & 0xFFFF,
        fast_10s,
    )
    tag = hmac.new(secret.encode("utf-8"), header, hashlib.sha256).digest()[:4]
    return header + tag


def decode_downlink_config(raw: bytes, secret: str) -> DownlinkConfigCommand:
    if len(raw) != DOWNLINK_CFG_LEN:
        raise ValueError(f"Invalid downlink length {len(raw)}; expected {DOWNLINK_CFG_LEN}")
    header, tag = raw[:16], raw[16:20]
    expected_tag = hmac.new(secret.encode("utf-8"), header, hashlib.sha256).digest()[:4]
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Downlink HMAC authentication failed")
    ver_cmd, seq, mh, dd, wt, ht, ot, calm_s, fast_10s = struct.unpack(">BHHHHHHHB", header)
    if ((ver_cmd >> 4) & 0x0F) != PAYLOAD_VERSION:
        raise ValueError("Unsupported downlink version")
    return DownlinkConfigCommand(
        cmd_type=DownlinkCmdType(ver_cmd & 0x0F),
        seq_nonce=seq,
        mounting_height_mm=mh,
        drain_depth_mm=dd,
        watch_threshold_mm=wt,
        high_threshold_mm=ht,
        overflow_threshold_mm=ot,
        calm_interval_s=calm_s,
        fast_interval_s=fast_10s * 10,
    )
