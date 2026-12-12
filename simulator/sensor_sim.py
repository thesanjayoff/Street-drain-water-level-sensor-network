"""Realistic sensor simulator for Neermattam.

Generates LoRaWAN (ChirpStack / The Things Stack) and Wi-Fi/MQTT style uplinks
for normal days, monsoon storms, foam/rain artifacts, blocked/stuck sensors,
cloudy battery decay, packet loss, delayed buffered uplinks, multi-gateway
duplicates, and spoofed devices.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from backend.app.payload.codec import (
    AlarmBit,
    QualityFlag,
    SensorType,
    UplinkPayload,
    encode_uplink,
)

ScenarioType = Literal[
    "normal",
    "storm_moderate",
    "storm_cloudburst",
    "foam_noise",
    "blocked_stuck",
    "overcast_battery_decay",
    "packet_loss_delayed",
    "multi_gateway_duplicate",
    "spoofed_device",
]


@dataclass
class SimNodeConfig:
    dev_eui: str
    device_id: str
    site_id: str
    mounting_height_mm: int = 1800
    drain_depth_mm: int = 1200
    watch_threshold_mm: int = 720
    high_threshold_mm: int = 960
    overflow_threshold_mm: int = 1140
    base_level_mm: int = 160
    battery_mv: int = 3350
    fw_version: str = "1.2.0"
    seed: int = 42


@dataclass
class SimulatedMessage:
    transport: Literal["chirpstack_webhook", "tts_webhook", "mqtt_json"]
    timestamp: datetime
    dev_eui: str
    f_cnt: int
    gateway_id: str
    payload_bytes: bytes
    envelope: dict[str, Any]
    scenario: str
    is_spoofed: bool = False


def build_chirpstack_envelope(
    dev_eui: str,
    device_name: str,
    f_cnt: int,
    f_port: int,
    payload_bytes: bytes,
    received_at: datetime,
    gateway_id: str = "gw-adyar-01",
    rssi: int = -86,
    snr: float = 7.5,
) -> dict[str, Any]:
    return {
        "deduplicationId": hashlib.sha1(f"{dev_eui}:{f_cnt}:{gateway_id}".encode()).hexdigest()[:16],
        "time": received_at.astimezone(timezone.utc).isoformat(),
        "deviceInfo": {
            "tenantId": "neermattam-community",
            "applicationId": "neermattam-in865",
            "deviceName": device_name,
            "devEui": dev_eui,
        },
        "devAddr": "26011A01",
        "adr": True,
        "dr": 3,
        "fCnt": f_cnt,
        "fPort": f_port,
        "confirmed": f_port == 2 or (payload_bytes[10] & int(AlarmBit.OVERFLOW_THRESHOLD)) != 0,
        "data": base64.b64encode(payload_bytes).decode("ascii"),
        "rxInfo": [
            {
                "gatewayId": gateway_id,
                "rssi": rssi,
                "snr": snr,
                "channel": 1,
                "location": {"latitude": 13.0068, "longitude": 80.2572},
            }
        ],
        "txInfo": {"frequency": 865402500, "modulation": {"lora": {"bandwidth": 125000, "spreadingFactor": 9}}},
    }


def build_tts_envelope(
    dev_eui: str,
    device_id: str,
    f_cnt: int,
    f_port: int,
    payload_bytes: bytes,
    received_at: datetime,
    gateway_id: str = "gw-velachery-02",
    rssi: int = -92,
    snr: float = 5.2,
) -> dict[str, Any]:
    return {
        "end_device_ids": {
            "device_id": device_id,
            "application_ids": {"application_id": "neermattam-in865"},
            "dev_eui": dev_eui,
        },
        "received_at": received_at.astimezone(timezone.utc).isoformat(),
        "uplink_message": {
            "f_port": f_port,
            "f_cnt": f_cnt,
            "frm_payload": base64.b64encode(payload_bytes).decode("ascii"),
            "rx_metadata": [
                {
                    "gateway_ids": {"gateway_id": gateway_id},
                    "rssi": rssi,
                    "snr": snr,
                }
            ],
            "settings": {"data_rate": {"lora": {"bandwidth": 125000, "spreading_factor": 9}}, "frequency": "865062500"},
        },
    }


def build_mqtt_envelope(
    node: SimNodeConfig,
    f_cnt: int,
    payload_bytes: bytes,
    received_at: datetime,
    rssi: int = -62,
) -> dict[str, Any]:
    return {
        "topic": f"neermattam/v1/nodes/{node.dev_eui}/uplink",
        "device_id": node.device_id,
        "dev_eui": node.dev_eui,
        "site_id": node.site_id,
        "transport": "wifi_mqtt",
        "seq": f_cnt,
        "received_at": received_at.astimezone(timezone.utc).isoformat(),
        "payload_b64": base64.b64encode(payload_bytes).decode("ascii"),
        "rssi": rssi,
    }


def sign_webhook_body(body_bytes: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()


def simulate_scenario(
    node: SimNodeConfig,
    scenario: ScenarioType,
    start_time: datetime | None = None,
    steps: int = 24,
    step_minutes: int = 10,
    transport: Literal["chirpstack_webhook", "tts_webhook", "mqtt_json"] = "chirpstack_webhook",
    start_f_cnt: int = 100,
) -> list[SimulatedMessage]:
    """Produce a sequence of realistic simulated uplinks for a given scenario."""
    rng = random.Random(node.seed)
    t0 = start_time or datetime(2026, 11, 14, 6, 0, tzinfo=timezone.utc)
    messages: list[SimulatedMessage] = []
    backlog: list[tuple[int, UplinkPayload, datetime]] = []
    f_cnt = start_f_cnt
    batt_mv = node.battery_mv
    level_mm = float(node.base_level_mm)

    for idx in range(steps):
        ts = t0 + timedelta(minutes=idx * step_minutes)
        temp_c = 28.5 - 2.0 * math.sin(idx / 6.0) + rng.uniform(-0.3, 0.3)
        qflags = QualityFlag.VALID
        alarms = AlarmBit.NONE
        rain_tips = 0

        if scenario == "normal":
            level_mm = node.base_level_mm + 18.0 * math.sin(idx / 4.0) + rng.uniform(-5, 5)
        elif scenario in ("storm_moderate", "storm_cloudburst"):
            peak = 1040.0 if scenario == "storm_moderate" else 1240.0
            # Asymmetric hydrograph: steep rise, slower drain-down
            progress = idx / max(1, steps - 1)
            if progress < 0.45:
                rise = (progress / 0.45) ** 1.6
                rain_tips = int((18 if scenario == "storm_cloudburst" else 8) * (0.5 + rise))
            else:
                decay = max(0.0, 1.0 - (progress - 0.45) / 0.55)
                rise = decay ** 0.85
                rain_tips = int(2 * decay)
            level_mm = node.base_level_mm + (peak - node.base_level_mm) * rise + rng.uniform(-8, 8)
            if rain_tips > 0:
                alarms |= AlarmBit.RAIN_ACTIVE
        elif scenario == "foam_noise":
            # Wild ultrasonic scatter from turbulent foam during inflow
            base = node.base_level_mm + 450.0 * math.sin(min(math.pi, math.pi * idx / max(1, steps - 1)))
            level_mm = base + rng.choice([-240, -160, 190, 270, 20])
            qflags = QualityFlag.HIGH_VARIANCE_FOAM
            rain_tips = 6
            alarms |= AlarmBit.RAIN_ACTIVE
        elif scenario == "blocked_stuck":
            # Spider web / debris stuck inside blind zone at constant 140 mm distance
            dist_mm = 140
            level_mm = float(node.mounting_height_mm - dist_mm)
            qflags = QualityFlag.BLIND_ZONE | QualityFlag.STUCK_ECHO
        elif scenario == "overcast_battery_decay":
            level_mm = node.base_level_mm + 120.0 * math.sin(idx / 5.0)
            batt_mv = max(2780, node.battery_mv - idx * 24)
            if batt_mv <= 3050:
                alarms |= AlarmBit.LOW_BATTERY
        elif scenario == "packet_loss_delayed":
            level_mm = node.base_level_mm + 620.0 * math.sin(min(math.pi, math.pi * idx / max(1, steps - 1)))
        elif scenario == "multi_gateway_duplicate":
            level_mm = node.base_level_mm + 520.0 * (idx / max(1, steps - 1))
        elif scenario == "spoofed_device":
            # Replay old f_cnt or physically impossible jump (>3000 mm)
            level_mm = 2900.0 if idx % 2 == 0 else 50.0
            f_cnt = 10  # suspiciously low / rolled-back frame counter

        level_int = max(0, int(round(level_mm)))
        if scenario == "blocked_stuck":
            dist_int = 140
        else:
            dist_int = max(0, node.mounting_height_mm - level_int)
            if dist_int < 220 and scenario != "spoofed_device":
                qflags |= QualityFlag.BLIND_ZONE

        if level_int >= node.overflow_threshold_mm:
            alarms |= AlarmBit.OVERFLOW_THRESHOLD | AlarmBit.HIGH_THRESHOLD | AlarmBit.RISING_THRESHOLD
            if level_int >= node.drain_depth_mm:
                alarms |= AlarmBit.FLOAT_SWITCH_ACTIVE
        elif level_int >= node.high_threshold_mm:
            alarms |= AlarmBit.HIGH_THRESHOLD | AlarmBit.RISING_THRESHOLD
        elif level_int >= node.watch_threshold_mm:
            alarms |= AlarmBit.RISING_THRESHOLD

        is_heartbeat = idx % 12 == 0
        if is_heartbeat:
            alarms |= AlarmBit.HEARTBEAT

        payload = UplinkPayload(
            sensor_type=SensorType.ULTRASONIC,
            timestamp_offset_s=0,
            water_level_mm=level_int,
            raw_distance_mm=dist_int,
            quality_flags=qflags,
            battery_mv=batt_mv,
            temp_c=round(temp_c * 2) / 2.0,
            alarm_bits=alarms,
            rain_tips=rain_tips,
            fw_version=node.fw_version if is_heartbeat else None,
            last_error_code=0 if is_heartbeat else None,
        )

        # Handle packet loss & buffered delayed replay
        if scenario == "packet_loss_delayed" and 4 <= idx <= 7:
            backlog.append((idx, payload, ts))
            continue

        # Flush any buffered readings once link returns
        if scenario == "packet_loss_delayed" and backlog:
            for b_idx, b_payload, b_ts in backlog:
                age_s = int((ts - b_ts).total_seconds())
                b_payload.timestamp_offset_s = min(65535, age_s)
                b_payload.quality_flags |= QualityFlag.BUFFERED_REPLAY
                raw = encode_uplink(b_payload)
                f_cnt += 1
                messages.append(
                    _wrap_msg(node, transport, f_cnt, raw, ts, "gw-adyar-01", scenario, False)
                )
            backlog.clear()

        raw = encode_uplink(payload)
        if scenario != "spoofed_device":
            f_cnt += 1

        messages.append(
            _wrap_msg(
                node,
                transport,
                f_cnt,
                raw,
                ts,
                "gw-adyar-01",
                scenario,
                scenario == "spoofed_device",
            )
        )

        # Simulate duplicate reception across 2 gateways with identical DevEUI & fCnt
        if scenario == "multi_gateway_duplicate" and idx % 3 == 0:
            messages.append(
                _wrap_msg(
                    node,
                    transport,
                    f_cnt,
                    raw,
                    ts + timedelta(milliseconds=120),
                    "gw-velachery-02",
                    scenario,
                    False,
                    rssi=-101,
                    snr=1.8,
                )
            )

    return messages


def _wrap_msg(
    node: SimNodeConfig,
    transport: Literal["chirpstack_webhook", "tts_webhook", "mqtt_json"],
    f_cnt: int,
    raw: bytes,
    ts: datetime,
    gateway_id: str,
    scenario: str,
    is_spoofed: bool,
    rssi: int = -84,
    snr: float = 7.0,
) -> SimulatedMessage:
    f_port = 2 if len(raw) == 18 else 1
    if transport == "chirpstack_webhook":
        env = build_chirpstack_envelope(
            node.dev_eui, node.device_id, f_cnt, f_port, raw, ts, gateway_id, rssi=rssi, snr=snr
        )
    elif transport == "tts_webhook":
        env = build_tts_envelope(
            node.dev_eui, node.device_id, f_cnt, f_port, raw, ts, gateway_id, rssi=rssi, snr=snr
        )
    else:
        env = build_mqtt_envelope(node, f_cnt, raw, ts, rssi=rssi)

    return SimulatedMessage(
        transport=transport,
        timestamp=ts,
        dev_eui=node.dev_eui,
        f_cnt=f_cnt,
        gateway_id=gateway_id,
        payload_bytes=raw,
        envelope=env,
        scenario=scenario,
        is_spoofed=is_spoofed,
    )


def main() -> None:
    import argparse
    import urllib.request

    parser = argparse.ArgumentParser(description="Neermattam Sensor Simulator")
    parser.add_argument(
        "--scenario",
        default="storm_moderate",
        choices=[
            "normal",
            "storm_moderate",
            "storm_cloudburst",
            "foam_noise",
            "blocked_stuck",
            "overcast_battery_decay",
            "packet_loss_delayed",
            "multi_gateway_duplicate",
            "spoofed_device",
        ],
    )
    parser.add_argument("--steps", type=int, default=12)
    parser.add_argument("--transport", default="chirpstack_webhook", choices=["chirpstack_webhook", "tts_webhook", "mqtt_json"])
    parser.add_argument("--endpoint", default="", help="Optional HTTP ingest URL to POST envelopes to")
    parser.add_argument("--secret", default="dev-ingest-secret-change-me")
    args = parser.parse_args()

    node = SimNodeConfig(
        dev_eui="0080E11500010001",
        device_id="neermattam-node-01",
        site_id="site-01",
    )
    msgs = simulate_scenario(node, args.scenario, steps=args.steps, transport=args.transport)
    if not args.endpoint:
        print(json.dumps([m.envelope for m in msgs[:3]], indent=2))
        print(f"Generated {len(msgs)} simulated messages for scenario={args.scenario}")
        return

    for msg in msgs:
        body = json.dumps(msg.envelope).encode("utf-8")
        sig = sign_webhook_body(body, args.secret)
        req = urllib.request.Request(
            args.endpoint,
            data=body,
            headers={"Content-Type": "application/json", "X-Neermattam-Signature": sig},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            print(f"[{msg.f_cnt}] HTTP {resp.status}")


if __name__ == "__main__":
    main()
