"""Tests for gate decisions, especially threshold boundaries."""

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


def test_deploy_when_current_equals_threshold():
    """Threshold is inclusive: current == threshold deploys now."""
    now = at(3)
    current = _current(now, 300.0)
    fc = _forecast(now, [300.0, 300.0, 250.0])
    config = GateConfig(threshold=300.0, max_defer=timedelta(hours=6))

    decision = decide(current, fc, config)
    assert decision.action is GateAction.DEPLOY_NOW
    assert decision.should_deploy is True
    assert decision.next_window is None


def test_deploy_when_current_below_threshold():
    now = at(3)
    current = _current(now, 299.9)
    fc = _forecast(now, [299.9, 400.0, 400.0])
    config = GateConfig(threshold=300.0, max_defer=timedelta(hours=6))

    assert decide(current, fc, config).action is GateAction.DEPLOY_NOW


def test_defer_when_above_threshold_with_clean_window_ahead():
    """Just above threshold, with a cleaner window inside the defer limit."""
    now = at(3)
    current = _current(now, 300.1)
    # above, above, then a dip below threshold within the window
    fc = _forecast(now, [300.1, 360.0, 320.0, 280.0, 500.0])
    config = GateConfig(threshold=300.0, max_defer=timedelta(hours=6))

    decision = decide(current, fc, config)
    assert decision.action is GateAction.DEFER
    assert decision.should_deploy is False
    assert decision.next_window is not None
    # window starts at the first sub-threshold point (t+2h, value 320? no -> 280 at t+3h)
    assert decision.next_window.min_intensity <= config.threshold
    assert decision.next_window.min_intensity < decision.current_intensity


def test_deploy_fallback_when_no_window_within_defer():
    """Above threshold but the clean window is beyond the defer limit."""
    now = at(3)
    current = _current(now, 500.0)
    # clean point only appears at t+5h, but defer limit is 2h
    fc = _forecast(now, [500.0, 480.0, 470.0, 460.0, 450.0, 200.0])
    config = GateConfig(threshold=300.0, max_defer=timedelta(hours=2))

    decision = decide(current, fc, config)
    assert decision.action is GateAction.DEPLOY_NOW
    assert decision.next_window is None
    assert "no cleaner window" in decision.reason


def test_boundary_point_exactly_at_threshold_counts_as_clean():
    """A forecast point exactly at the threshold opens a defer window."""
    now = at(3)
    current = _current(now, 400.0)
    fc = _forecast(now, [400.0, 350.0, 500.0])  # t+1h sits exactly at threshold
    config = GateConfig(threshold=350.0, max_defer=timedelta(hours=6))

    decision = decide(current, fc, config)
    assert decision.action is GateAction.DEFER
    assert decision.next_window.start == now + timedelta(hours=1)


def test_end_to_end_defer_with_synthetic_provider(synthetic_nsw):
    """A realistic offline scenario: peak now, dip reachable within defer."""
    # UTC 23:00 on the 14th == local 09:00 NSW; intensity is above 350 and
    # the midday solar dip opens ~1h later.
    provider = synthetic_nsw(at(23, day=14))
    current = provider.get_current()
    fc = provider.get_forecast(24)
    config = GateConfig(threshold=350.0, max_defer=timedelta(hours=12))

    decision = decide(current, fc, config, provider_name=provider.name)
    assert decision.action is GateAction.DEFER
    assert decision.current_intensity > 350
    assert decision.next_window is not None
    wait_min = (decision.next_window.start - current.timestamp).total_seconds() / 60
    assert 30 <= wait_min <= 180


def test_end_to_end_deploy_when_defer_too_short(synthetic_nsw):
    """Same peak, but a 30-minute defer can't reach the dip -> deploy now."""
    provider = synthetic_nsw(at(23, day=14))
    current = provider.get_current()
    fc = provider.get_forecast(24)
    config = GateConfig(threshold=350.0, max_defer=timedelta(minutes=30))

    decision = decide(current, fc, config, provider_name=provider.name)
    assert decision.action is GateAction.DEPLOY_NOW
    assert decision.next_window is None
