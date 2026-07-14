"""Tests for the emissions-avoided calculation."""

from __future__ import annotations

from datetime import timedelta

from gridshift.gating import decide
from gridshift.models import (
    CarbonForecast,
    CarbonIntensity,
    ForecastPoint,
    GateAction,
    GateConfig,
)

from conftest import at


def _forecast(now, intensities, step_minutes=60):
    points = [
        ForecastPoint(timestamp=now + i * timedelta(minutes=step_minutes), intensity=v)
        for i, v in enumerate(intensities)
    ]
    return CarbonForecast(region="AU-NSW", generated_at=now, points=points)


def _current(now, intensity):
    return CarbonIntensity(region="AU-NSW", timestamp=now, intensity=intensity)


def test_defer_reports_positive_saving():
    now = at(3)
    current = _current(now, 500.0)
    # window is [300, 260] -> mean 280; saving = 500 - 280 = 220
    fc = _forecast(now, [500.0, 300.0, 260.0, 500.0])
    config = GateConfig(threshold=350.0, max_defer=timedelta(hours=6))

    decision = decide(current, fc, config)
    assert decision.action is GateAction.DEFER
    assert decision.intensity_delta == 220.0
    # 220 gCO2/kWh * 0.5 kWh = 110 gCO2 avoided
    assert decision.estimated_grams_avoided(0.5) == 110.0


def test_deploy_now_has_zero_saving():
    now = at(3)
    current = _current(now, 300.0)
    fc = _forecast(now, [300.0, 250.0, 250.0])
    config = GateConfig(threshold=350.0, max_defer=timedelta(hours=6))

    decision = decide(current, fc, config)
    assert decision.action is GateAction.DEPLOY_NOW
    assert decision.intensity_delta == 0.0
    assert decision.estimated_grams_avoided(0.5) == 0.0


def test_deploy_fallback_no_window_has_zero_saving():
    now = at(3)
    current = _current(now, 500.0)
    # no sub-threshold point within the 1h defer window
    fc = _forecast(now, [500.0, 480.0, 200.0])
    config = GateConfig(threshold=350.0, max_defer=timedelta(hours=1))

    decision = decide(current, fc, config)
    assert decision.action is GateAction.DEPLOY_NOW
    assert decision.intensity_delta == 0.0


def test_saving_scales_with_deploy_energy():
    now = at(3)
    current = _current(now, 500.0)
    fc = _forecast(now, [500.0, 200.0, 200.0, 500.0])  # window mean 200 -> delta 300
    config = GateConfig(threshold=350.0, max_defer=timedelta(hours=6))

    decision = decide(current, fc, config)
    assert decision.intensity_delta == 300.0
    assert decision.estimated_grams_avoided(1.0) == 300.0
    assert decision.estimated_grams_avoided(2.0) == 600.0
