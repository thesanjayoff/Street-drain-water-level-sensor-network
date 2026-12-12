"""Unit tests for binary payload codec, test vectors, and JS ChirpStack/TTS decoders."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from backend.app.config import APP_NAME, settings
from backend.app.payload.codec import (
    AlarmBit,
    DownlinkCmdType,
    DownlinkConfigCommand,
    QualityFlag,
    SensorType,
    UplinkPayload,
    crc8_ccitt,
    decode_downlink_config,
    decode_uplink,
    encode_downlink_config,
    encode_uplink,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_single_app_name_constant():
    assert APP_NAME == settings.app_name
    assert len(APP_NAME) > 0


def test_uplink_roundtrip_base_frame():
    original = UplinkPayload(
        sensor_type=SensorType.ULTRASONIC,
        timestamp_offset_s=120,
        water_level_mm=845,
        raw_distance_mm=955,
        quality_flags=QualityFlag.VALID | QualityFlag.BUFFERED_REPLAY,
        battery_mv=3340,
        temp_c=29.5,
        alarm_bits=AlarmBit.RISING_THRESHOLD | AlarmBit.RAIN_ACTIVE,
        rain_tips=14,
    )
    encoded = encode_uplink(original)
    assert len(encoded) == 14
    decoded = decode_uplink(encoded)
    assert decoded == original


def test_uplink_roundtrip_heartbeat_frame():
    original = UplinkPayload(
        sensor_type=SensorType.RADAR,
        timestamp_offset_s=0,
        water_level_mm=None,
        raw_distance_mm=None,
        quality_flags=QualityFlag.OUT_OF_RANGE,
        battery_mv=2910,
        temp_c=-2.5,
        alarm_bits=AlarmBit.LOW_BATTERY | AlarmBit.HEARTBEAT,
        rain_tips=0,
        fw_version="1.4.2",
        last_error_code=7,
    )
    encoded = encode_uplink(original)
    assert len(encoded) == 18
    decoded = decode_uplink(encoded)
    assert decoded == original


def test_uplink_crc_tamper_rejected():
    raw = bytearray(encode_uplink(UplinkPayload(water_level_mm=300, raw_distance_mm=1500)))
    raw[4] ^= 0x01
    with pytest.raises(ValueError, match="CRC mismatch"):
        decode_uplink(bytes(raw))


def test_downlink_hmac_roundtrip_and_tamper():
    cmd = DownlinkConfigCommand(
        cmd_type=DownlinkCmdType.SET_SITE_CFG,
        seq_nonce=42,
        mounting_height_mm=1850,
        drain_depth_mm=1200,
        watch_threshold_mm=720,
        high_threshold_mm=960,
        overflow_threshold_mm=1140,
        calm_interval_s=900,
        fast_interval_s=120,
    )
    raw = encode_downlink_config(cmd, "top-secret-key")
    assert len(raw) == 20
    assert decode_downlink_config(raw, "top-secret-key") == cmd

    with pytest.raises(ValueError, match="HMAC"):
        decode_downlink_config(raw, "wrong-key")


def test_js_decoders_match_python_test_vectors():
    vectors = [
        UplinkPayload(
            sensor_type=SensorType.ULTRASONIC,
            timestamp_offset_s=0,
            water_level_mm=650,
            raw_distance_mm=1150,
            quality_flags=QualityFlag.VALID,
            battery_mv=3320,
            temp_c=31.0,
            alarm_bits=AlarmBit.RISING_THRESHOLD,
            rain_tips=5,
        ),
        UplinkPayload(
            sensor_type=SensorType.PRESSURE,
            timestamp_offset_s=600,
            water_level_mm=1190,
            raw_distance_mm=610,
            quality_flags=QualityFlag.VALID | QualityFlag.BUFFERED_REPLAY,
            battery_mv=3180,
            temp_c=26.5,
            alarm_bits=AlarmBit.OVERFLOW_THRESHOLD | AlarmBit.FLOAT_SWITCH_ACTIVE | AlarmBit.HEARTBEAT,
            rain_tips=44,
            fw_version="1.2.3",
            last_error_code=2,
        ),
    ]

    for vec in vectors:
        raw_bytes = list(encode_uplink(vec))
        script = f"""
        const cs = require({json.dumps(str(REPO_ROOT / "decoders/chirpstack/decoder.js"))});
        const ttn = require({json.dumps(str(REPO_ROOT / "decoders/ttn/decoder.js"))});
        const input = {{ bytes: {json.dumps(raw_bytes)}, fPort: {2 if vec.fw_version else 1} }};
        console.log(JSON.stringify({{ cs: cs.decodeUplink(input), ttn: ttn.decodeUplink(input) }}));
        """
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout)
        for key in ("cs", "ttn"):
            data = out[key]["data"]
            assert data["water_level_mm"] == vec.water_level_mm
            assert data["raw_distance_mm"] == vec.raw_distance_mm
            assert data["battery_mv"] == vec.battery_mv
            assert data["temp_c"] == vec.temp_c
            assert data["rain_tips"] == vec.rain_tips
            assert data["timestamp_offset_s"] == vec.timestamp_offset_s
            if vec.fw_version:
                assert data["fw_version"] == vec.fw_version
                assert data["last_error_code"] == vec.last_error_code
