"""Secure per-device OTAA key & secret provisioning helper for Neermattam.

Generates cryptographically random 16-byte AppKey / NwkKey and a gitignored
firmware/include/secrets.h file without ever storing secrets in the repo.
"""

from __future__ import annotations

import argparse
import json
import secrets
from pathlib import Path


def _c_array(raw: bytes) -> str:
    return "{ " + ",".join(f"0x{b:02X}" for b in raw) + " }"


def generate_device_secrets(dev_eui: str, join_eui: str, site_id: str, downlink_secret: str) -> dict[str, str]:
    dev_eui_clean = dev_eui.strip().upper()
    join_eui_clean = join_eui.strip().upper()
    if len(dev_eui_clean) != 16 or len(join_eui_clean) != 16:
        raise ValueError("DevEUI and JoinEUI must be 16 hex characters (8 bytes)")
    app_key = secrets.token_bytes(16)
    nwk_key = secrets.token_bytes(16)
    header = (
        "#pragma once\n"
        "// AUTO-GENERATED PER-DEVICE SECRETS — DO NOT COMMIT\n"
        f'#define NODE_DEV_EUI "{dev_eui_clean}"\n'
        f'#define NODE_SITE_ID "{site_id}"\n'
        f"#define LORAWAN_JOIN_EUI 0x{join_eui_clean}ULL\n"
        f"#define LORAWAN_DEV_EUI  0x{dev_eui_clean}ULL\n"
        f"#define LORAWAN_APP_KEY  {_c_array(app_key)}\n"
        f"#define LORAWAN_NWK_KEY  {_c_array(nwk_key)}\n"
        f'#define DOWNLINK_HMAC_SECRET "{downlink_secret}"\n'
        '#define WIFI_SSID "dev-ssid"\n'
        '#define WIFI_PASS "dev-pass"\n'
        '#define MQTT_HOST "192.168.1.10"\n'
        "#define MQTT_PORT 1883\n"
    )
    return {
        "dev_eui": dev_eui_clean,
        "join_eui": join_eui_clean,
        "app_key_hex": app_key.hex().upper(),
        "nwk_key_hex": nwk_key.hex().upper(),
        "header": header,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision unique OTAA keys for a Neermattam node")
    parser.add_argument("--dev-eui", required=True, help="16-hex-char DevEUI")
    parser.add_argument("--join-eui", default="0000000000000001", help="16-hex-char JoinEUI/AppEUI")
    parser.add_argument("--site-id", required=True)
    parser.add_argument("--downlink-secret", default=secrets.token_hex(16))
    parser.add_argument("--out", default="firmware/include/secrets.h")
    args = parser.parse_args()

    res = generate_device_secrets(args.dev_eui, args.join_eui, args.site_id, args.downlink_secret)
    out_path = Path(args.out)
    out_path.write_text(res["header"], encoding="utf-8")
    print(f"Wrote gitignored secrets to {out_path}")
    print("Register these OTAA keys in ChirpStack / The Things Stack:")
    print(json.dumps({k: v for k, v in res.items() if k != "header"}, indent=2))


if __name__ == "__main__":
    main()
