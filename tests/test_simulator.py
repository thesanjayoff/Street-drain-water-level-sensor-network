"""Unit tests for the Neermattam sensor simulator."""

from __future__ import annotations

from simulator.sensor_sim import SimNodeConfig, simulate_scenario
from backend.app.payload.codec import AlarmBit, QualityFlag, decode_uplink


def test_simulator_generates_valid_decodable_scenarios():
    node = SimNodeConfig(dev_eui="0080E11500010001", device_id="node-01", site_id="site-01")
    for scenario in (
        "normal",
        "storm_moderate",
        "storm_cloudburst",
        "foam_noise",
        "blocked_stuck",
        "overcast_battery_decay",
        "packet_loss_delayed",
        "multi_gateway_duplicate",
        "spoofed_device",
    ):
        msgs = simulate_scenario(node, scenario, steps=15)
        assert len(msgs) >= 12
        for m in msgs:
            decoded = decode_uplink(m.payload_bytes)
            assert decoded.version == 1


def test_simulator_special_behaviors():
    node = SimNodeConfig(dev_eui="0080E11500010002", device_id="node-02", site_id="site-02")

    dup_msgs = simulate_scenario(node, "multi_gateway_duplicate", steps=6)
    fcnts = [m.f_cnt for m in dup_msgs]
    assert len(fcnts) > len(set(fcnts)), "Expected duplicate f_cnt across multiple gateways"

    delayed_msgs = simulate_scenario(node, "packet_loss_delayed", steps=12)
    replayed = [decode_uplink(m.payload_bytes) for m in delayed_msgs]
    assert any(bool(r.quality_flags & QualityFlag.BUFFERED_REPLAY) and r.timestamp_offset_s > 0 for r in replayed)

    stuck_msgs = simulate_scenario(node, "blocked_stuck", steps=6)
    for m in stuck_msgs:
        r = decode_uplink(m.payload_bytes)
        assert r.quality_flags & QualityFlag.BLIND_ZONE
        assert r.quality_flags & QualityFlag.STUCK_ECHO

    batt_msgs = simulate_scenario(node, "overcast_battery_decay", steps=20)
    last = decode_uplink(batt_msgs[-1].payload_bytes)
    assert last.alarm_bits & AlarmBit.LOW_BATTERY
