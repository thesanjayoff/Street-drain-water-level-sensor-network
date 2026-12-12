"""Compiles and runs C++ firmware unit tests on the host and cross-checks binary payload bytes with Python."""

from __future__ import annotations

import subprocess
from pathlib import Path

from backend.app.payload.codec import (
    AlarmBit,
    QualityFlag,
    SensorType,
    UplinkPayload,
    decode_uplink,
    encode_uplink,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_cpp_firmware_unit_tests_and_cross_language_payload(tmp_path):
    exe = tmp_path / "fw_test.exe"
    fw = REPO_ROOT / "firmware"
    cmd = [
        "g++",
        "-std=c++17",
        "-Wall",
        "-Wextra",
        "-I",
        str(fw / "include"),
        str(fw / "src/measurement.cpp"),
        str(fw / "src/adaptive_sampler.cpp"),
        str(fw / "src/payload.cpp"),
        str(fw / "test/test_firmware.cpp"),
        "-o",
        str(exe),
    ]
    subprocess.run(cmd, check=True)
    run = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
    cpp_hex = run.stdout.strip()

    py_bytes = encode_uplink(
        UplinkPayload(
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
    )
    assert cpp_hex == py_bytes.hex()
    assert decode_uplink(bytes.fromhex(cpp_hex)).water_level_mm == 845
