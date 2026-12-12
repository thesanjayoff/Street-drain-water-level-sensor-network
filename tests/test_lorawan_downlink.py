"""Cross-language tests for LoRaWAN authenticated downlink HMAC, replay protection, and rollback."""

from __future__ import annotations

import subprocess
from pathlib import Path

from backend.app.payload.codec import DownlinkCmdType, DownlinkConfigCommand, encode_downlink_config
from scripts.provision_device import generate_device_secrets

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_cpp_downlink_hmac_replay_and_rollback(tmp_path):
    cmd = DownlinkConfigCommand(
        cmd_type=DownlinkCmdType.SET_SITE_CFG,
        seq_nonce=42,
        mounting_height_mm=1950,
        drain_depth_mm=1300,
        watch_threshold_mm=780,
        high_threshold_mm=1040,
        overflow_threshold_mm=1220,
        calm_interval_s=900,
        fast_interval_s=120,
    )
    pkt_hex = encode_downlink_config(cmd, "test-downlink-secret").hex()

    exe = tmp_path / "lw_dl_test.exe"
    fw = REPO_ROOT / "firmware"
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-I",
            str(fw / "include"),
            str(fw / "src/downlink_auth.cpp"),
            str(fw / "test/test_lorawan_vectors.cpp"),
            "-o",
            str(exe),
        ],
        check=True,
    )
    subprocess.run([str(exe), pkt_hex], check=True)


def test_device_provisioning_generates_unique_keys():
    a = generate_device_secrets("0080E11500140001", "0000000000000001", "site-01", "sec-1")
    b = generate_device_secrets("0080E11500140002", "0000000000000001", "site-02", "sec-2")
    assert a["app_key_hex"] != b["app_key_hex"]
    assert a["nwk_key_hex"] != b["nwk_key_hex"]
    assert len(a["app_key_hex"]) == 32
