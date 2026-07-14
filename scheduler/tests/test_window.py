"""Tests for next-low-carbon-window computation."""

from __future__ import annotations

from datetime import timedelta

from gridshift.gating import find_next_low_carbon_window
from gridshift.models import CarbonForecast, ForecastPoint

from conftest import at


def _forecast(now, intensities, step_minutes=60):
    points = [
        ForecastPoint(timestamp=now + i * timedelta(minutes=step_minutes), intensity=v)
        for i, v in enumerate(intensities)
    ]
    return CarbonForecast(region="AU-NSW", generated_at=now, points=points)


def test_contiguous_v_shaped_window():
    now = at(0)
    fc = _forecast(now, [500, 500, 300, 280, 260, 300, 500, 500])
    window = find_next_low_carbon_window(fc, threshold=350, max_defer=timedelta(hours=12))

    assert window is not None
    assert window.start == now + timedelta(hours=2)     # first point <= 350
    assert window.end == now + timedelta(hours=6)        # first point back above
    assert window.min_intensity == 260
    assert window.mean_intensity == 285.0                # (300+280+260+300)/4


def test_window_extends_to_end_of_forecast():
    now = at(0)
    fc = _forecast(now, [500, 300, 280])  # stays clean until the horizon ends
    window = find_next_low_carbon_window(fc, threshold=350, max_defer=timedelta(hours=12))

    assert window is not None
    assert window.start == now + timedelta(hours=1)
    # No point rises back above, so end = last point + one step (1h).
    assert window.end == now + timedelta(hours=3)
    assert window.min_intensity == 280


def test_no_window_when_start_beyond_defer_limit():
    now = at(0)
    fc = _forecast(now, [500, 500, 300])  # clean point only at t+2h
    window = find_next_low_carbon_window(fc, threshold=350, max_defer=timedelta(hours=1))
    assert window is None


def test_no_window_when_all_above_threshold():
    now = at(0)
    fc = _forecast(now, [500, 480, 470, 460])
    window = find_next_low_carbon_window(fc, threshold=350, max_defer=timedelta(hours=12))
    assert window is None


def test_first_of_multiple_windows_is_returned():
    now = at(0)
    fc = _forecast(now, [500, 300, 500, 200, 500])  # two dips; expect the first
    window = find_next_low_carbon_window(fc, threshold=350, max_defer=timedelta(hours=12))

    assert window is not None
    assert window.start == now + timedelta(hours=1)
    assert window.end == now + timedelta(hours=2)
    assert window.min_intensity == 300


def test_threshold_boundary_point_is_included():
    now = at(0)
    fc = _forecast(now, [500, 350, 500])  # exactly at threshold counts as clean
    window = find_next_low_carbon_window(fc, threshold=350, max_defer=timedelta(hours=12))
    assert window is not None
    assert window.min_intensity == 350
