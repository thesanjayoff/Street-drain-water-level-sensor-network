"""Tests for low-power battery autonomy and monsoon solar sizing."""

from __future__ import annotations

from tools.power_budget import PowerProfile, estimate_daily_consumption_mah, estimate_monsoon_solar_margin


def test_lorawan_node_survives_7_overcast_monsoon_days():
    profile = PowerProfile(battery_capacity_mah=3000.0, solar_panel_wp=2.0)
    daily = estimate_daily_consumption_mah(profile, calm_interval_s=900, storm_interval_s=120, storm_hours_per_day=4.0, sf=9)
    assert daily["total_mah_day"] < 5.0
    assert daily["autonomy_days_no_sun"] > 100.0

    margin = estimate_monsoon_solar_margin(profile, overcast_days=7, overcast_psh=0.8, sf=9)
    assert margin["survives_overcast"] is True
    assert margin["overcast_harvest_mah_day"] > margin["daily_draw_storm_mah"]
