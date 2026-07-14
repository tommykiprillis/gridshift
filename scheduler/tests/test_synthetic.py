"""Tests for the synthetic diurnal carbon curve."""

from __future__ import annotations

from datetime import timedelta

from gridshift.providers.synthetic import (
    _FLOOR,
    SyntheticCarbonProvider,
    intensity_at,
)

from conftest import at

# AU-NSW is UTC+10, so a UTC hour H maps to local hour (H + 10) % 24.
NSW_OFFSET = 10


def _local_hour(dt) -> float:
    return (dt.hour + dt.minute / 60.0 + NSW_OFFSET) % 24


def test_curve_has_midday_dip_and_evening_peak():
    """Min occurs around local midday (solar), max around local evening."""
    provider = SyntheticCarbonProvider(region="AU-NSW", now=at(0))
    fc = provider.get_forecast(24)

    lo = min(fc.points, key=lambda p: p.intensity)
    hi = max(fc.points, key=lambda p: p.intensity)

    # Solar dip: minimum falls in the local midday band (11:00–15:00).
    assert 11 <= _local_hour(lo.timestamp) <= 15
    # Evening peak: maximum falls in the local evening band (17:00–20:00).
    assert 17 <= _local_hour(hi.timestamp) <= 20
    # And the dip is clearly below the peak.
    assert lo.intensity < hi.intensity


def test_midday_is_below_evening_and_overnight():
    """Explicit sample points confirm the ordering dip < overnight < peak."""
    midday = intensity_at(at(3), "AU-NSW")     # local 13:00
    evening = intensity_at(at(8, 30), "AU-NSW")  # local 18:30
    overnight = intensity_at(at(14), "AU-NSW")   # local 00:00

    assert midday < overnight < evening
    # Solar dip should be a substantial reduction, not a rounding wobble.
    assert evening - midday > 150


def test_intensity_never_below_floor():
    """No sampled value drops below the physical floor."""
    for region in ("AU-NSW", "AU-QLD", "AU-VIC", "AU-SA", "AU-TAS", "AU-WA"):
        provider = SyntheticCarbonProvider(region=region, now=at(0))
        fc = provider.get_forecast(24)
        assert all(p.intensity >= _FLOOR for p in fc.points)


def test_regions_differ_in_level():
    """Hydro-heavy TAS is cleaner than coal-heavy NSW at the same instant."""
    when = at(8, 30)  # local evening peak
    tas = intensity_at(when, "AU-TAS")
    nsw = intensity_at(when, "AU-NSW")
    assert tas < nsw


def test_deterministic_and_current_matches_forecast_head():
    """Same inputs give same output; current == first forecast point."""
    p1 = SyntheticCarbonProvider(region="AU-NSW", now=at(5, 30))
    p2 = SyntheticCarbonProvider(region="AU-NSW", now=at(5, 30))
    assert p1.get_current().intensity == p2.get_current().intensity

    current = p1.get_current()
    head = p1.get_forecast(24).points[0]
    assert current.timestamp == head.timestamp
    assert current.intensity == head.intensity


def test_forecast_covers_requested_horizon():
    provider = SyntheticCarbonProvider(region="AU-NSW", now=at(0))
    fc = provider.get_forecast(24)
    assert fc.horizon >= timedelta(hours=24)
    # 30-minute resolution over 24h -> 49 inclusive points.
    assert len(fc.points) == 49
