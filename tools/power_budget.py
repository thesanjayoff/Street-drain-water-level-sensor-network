"""Low-power battery life and monsoon solar sizing calculator for Neermattam nodes."""

from __future__ import annotations

from dataclasses import dataclass


# Approximate LoRaWAN 14-byte payload time-on-air (ms) at 125 kHz BW
LORAWAN_TOA_MS: dict[int, float] = {
    7: 46.3,
    8: 82.4,
    9: 164.9,
    10: 329.7,
    11: 659.5,
    12: 1318.9,
}


@dataclass(frozen=True)
class PowerProfile:
    sleep_current_ua: float = 25.0          # ESP32-S3 + SX1262 sleep + gated sensor rail
    sense_current_ma: float = 38.0          # MCU + ultrasonic burst + BME280
    sense_duration_s: float = 0.70
    tx_current_ma: float = 95.0             # SX1262 +14 dBm TX
    rx_current_ma: float = 16.0             # RX1 + RX2 listen window
    rx_duration_s: float = 0.12
    battery_capacity_mah: float = 3000.0    # Single protected 26650 LiFePO4 3.2V cell
    usable_soc_fraction: float = 0.85
    solar_panel_wp: float = 2.0             # 5V / 6V 2W monocrystalline panel
    charge_efficiency: float = 0.72         # MPPT/CN3791 + wiring + temp derating


def estimate_daily_consumption_mah(
    profile: PowerProfile,
    calm_interval_s: int = 900,
    storm_interval_s: int = 120,
    storm_hours_per_day: float = 4.0,
    sf: int = 9,
) -> dict[str, float]:
    calm_hours = max(0.0, 24.0 - storm_hours_per_day)
    cycles_calm = (calm_hours * 3600.0) / calm_interval_s
    cycles_storm = (storm_hours_per_day * 3600.0) / storm_interval_s
    total_cycles = cycles_calm + cycles_storm

    toa_s = LORAWAN_TOA_MS.get(sf, 164.9) / 1000.0
    active_s_per_cycle = profile.sense_duration_s + toa_s + profile.rx_duration_s
    total_active_s = total_cycles * active_s_per_cycle
    total_sleep_h = max(0.0, 24.0 - total_active_s / 3600.0)

    sleep_mah = (profile.sleep_current_ua / 1000.0) * total_sleep_h
    sense_mah = total_cycles * profile.sense_current_ma * (profile.sense_duration_s / 3600.0)
    tx_mah = total_cycles * profile.tx_current_ma * (toa_s / 3600.0)
    rx_mah = total_cycles * profile.rx_current_ma * (profile.rx_duration_s / 3600.0)

    total_mah = sleep_mah + sense_mah + tx_mah + rx_mah
    usable_mah = profile.battery_capacity_mah * profile.usable_soc_fraction
    autonomy_days = usable_mah / max(0.01, total_mah)

    return {
        "cycles_per_day": round(total_cycles, 1),
        "sleep_mah_day": round(sleep_mah, 3),
        "sense_mah_day": round(sense_mah, 3),
        "tx_mah_day": round(tx_mah, 3),
        "rx_mah_day": round(rx_mah, 3),
        "total_mah_day": round(total_mah, 2),
        "autonomy_days_no_sun": round(autonomy_days, 1),
    }


def estimate_monsoon_solar_margin(
    profile: PowerProfile,
    overcast_days: int = 7,
    overcast_psh: float = 0.8,   # Peak sun hours during heavy Northeast Monsoon overcast
    clear_psh: float = 4.5,
    sf: int = 9,
) -> dict[str, float | bool]:
    daily = estimate_daily_consumption_mah(profile, storm_hours_per_day=6.0, sf=sf)
    daily_draw_mah = daily["total_mah_day"]

    # Panel current into 3.2V LiFePO4 (~3.4V charge voltage)
    panel_charge_ma = (profile.solar_panel_wp / 3.4) * 1000.0 * profile.charge_efficiency
    overcast_harvest_mah_day = panel_charge_ma * overcast_psh
    clear_harvest_mah_day = panel_charge_ma * clear_psh

    net_draw_during_overcast = max(0.0, daily_draw_mah - overcast_harvest_mah_day)
    battery_deficit_mah = net_draw_during_overcast * overcast_days
    usable_mah = profile.battery_capacity_mah * profile.usable_soc_fraction
    survives_overcast = battery_deficit_mah < usable_mah

    return {
        "daily_draw_storm_mah": daily_draw_mah,
        "overcast_harvest_mah_day": round(overcast_harvest_mah_day, 1),
        "clear_harvest_mah_day": round(clear_harvest_mah_day, 1),
        "deficit_over_overcast_mah": round(battery_deficit_mah, 1),
        "usable_battery_mah": round(usable_mah, 1),
        "survives_overcast": survives_overcast,
        "minimum_recommended_panel_wp": round(
            max(1.0, (daily_draw_mah / max(0.2, overcast_psh * profile.charge_efficiency)) * 3.4 / 1000.0),
            2,
        ),
    }


if __name__ == "__main__":
    p = PowerProfile()
    print("Normal/Storm Mix:", estimate_daily_consumption_mah(p))
    print("7-Day Overcast Monsoon Margin:", estimate_monsoon_solar_margin(p))
