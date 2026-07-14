"""Carbon-aware gating: decide whether to deploy now or defer.

Rules
-----
Given a threshold (gCO₂/kWh) and a maximum defer window:

* if **current ≤ threshold** → ``DEPLOY_NOW``;
* else find the next contiguous forecast window at/below the threshold that
  *starts within the defer window*:
  * found → ``DEFER`` and report that low-carbon window;
  * none  → ``DEPLOY_NOW`` anyway, so CI is never blocked forever.

The threshold is inclusive: ``current == threshold`` deploys.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import fmean

from .models import (
    CarbonForecast,
    CarbonIntensity,
    Decision,
    GateAction,
    GateConfig,
    LowCarbonWindow,
)


def _step(forecast: CarbonForecast) -> timedelta:
    if len(forecast.points) > 1:
        return forecast.points[1].timestamp - forecast.points[0].timestamp
    return timedelta(minutes=30)


def find_next_low_carbon_window(
    forecast: CarbonForecast,
    threshold: float,
    max_defer: timedelta,
    now: datetime | None = None,
) -> LowCarbonWindow | None:
    """Return the next window whose *start* is at/below threshold within ``max_defer``.

    The window is the contiguous run of forecast points at or below the
    threshold; it may extend past the defer deadline (we report the true clean
    period) but its start must fall within it.
    """
    points = forecast.points
    if not points:
        return None

    anchor = now or forecast.generated_at
    deadline = anchor + max_defer

    # First point that is both within the defer window and at/below threshold.
    start_idx: int | None = None
    for i, p in enumerate(points):
        if p.timestamp < anchor:
            continue
        if p.timestamp > deadline:
            break
        if p.intensity <= threshold:
            start_idx = i
            break
    if start_idx is None:
        return None

    # Extend across the full forecast while still at/below threshold.
    end_idx = start_idx
    while end_idx + 1 < len(points) and points[end_idx + 1].intensity <= threshold:
        end_idx += 1

    window_points = points[start_idx : end_idx + 1]
    start = window_points[0].timestamp
    if end_idx + 1 < len(points):
        end = points[end_idx + 1].timestamp
    else:
        end = window_points[-1].timestamp + _step(forecast)

    intensities = [p.intensity for p in window_points]
    return LowCarbonWindow(
        start=start,
        end=end,
        min_intensity=min(intensities),
        mean_intensity=round(fmean(intensities), 1),
    )


def decide(
    current: CarbonIntensity,
    forecast: CarbonForecast,
    config: GateConfig,
    provider_name: str = "unknown",
) -> Decision:
    """Produce a structured gate decision from a reading + forecast + config."""
    region = current.region
    now = current.timestamp

    if current.intensity <= config.threshold:
        return Decision(
            action=GateAction.DEPLOY_NOW,
            reason=(
                f"current intensity {current.intensity:.0f} is at/below the "
                f"{config.threshold:.0f} gCO2/kWh threshold - the grid is clean enough"
            ),
            region=region,
            threshold=config.threshold,
            current_intensity=current.intensity,
            checked_at=now,
            next_window=None,
            provider=provider_name,
        )

    window = find_next_low_carbon_window(
        forecast, config.threshold, config.max_defer, now=now
    )

    if window is None:
        hours = config.max_defer.total_seconds() / 3600
        return Decision(
            action=GateAction.DEPLOY_NOW,
            reason=(
                f"current intensity {current.intensity:.0f} exceeds the "
                f"{config.threshold:.0f} gCO2/kWh threshold, but no cleaner window "
                f"opens within the {hours:.1f}h defer limit - deploying now to avoid "
                f"blocking the pipeline"
            ),
            region=region,
            threshold=config.threshold,
            current_intensity=current.intensity,
            checked_at=now,
            next_window=None,
            provider=provider_name,
        )

    wait_min = max(0, round((window.start - now).total_seconds() / 60))
    return Decision(
        action=GateAction.DEFER,
        reason=(
            f"current intensity {current.intensity:.0f} exceeds the "
            f"{config.threshold:.0f} gCO2/kWh threshold; a cleaner window "
            f"(min {window.min_intensity:.0f} gCO2/kWh) opens in ~{wait_min} min"
        ),
        region=region,
        threshold=config.threshold,
        current_intensity=current.intensity,
        checked_at=now,
        next_window=window,
        provider=provider_name,
    )


def evaluate(provider, config: GateConfig) -> Decision:
    """Convenience: pull current + forecast from a provider and decide."""
    current = provider.get_current()
    forecast = provider.get_forecast(24)
    return decide(current, forecast, config, provider_name=getattr(provider, "name", "unknown"))
