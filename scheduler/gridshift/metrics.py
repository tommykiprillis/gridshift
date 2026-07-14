"""Prometheus instrumentation for GridShift.

Exposes the current carbon intensity, the 24h forecast curve, the latest gate
decision, a running count of deferrals, and the estimated emissions avoided by
deferring, so a Prometheus scrape of ``/metrics`` (or a one-shot push from
``gridshift check``) makes carbon-aware gating observable.
"""

from __future__ import annotations

from datetime import timedelta

from prometheus_client import CollectorRegistry, Counter, Gauge

from .models import CarbonForecast, Decision, GateAction

# A dedicated registry keeps GridShift metrics isolated and re-instantiable in
# tests without clobbering the global default registry.
REGISTRY = CollectorRegistry()

CARBON_INTENSITY = Gauge(
    "gridshift_carbon_intensity_gco2_kwh",
    "Current grid carbon intensity in gCO2/kWh",
    ["region"],
    registry=REGISTRY,
)
FORECAST_MIN = Gauge(
    "gridshift_forecast_min_gco2_kwh",
    "Minimum forecast carbon intensity over the horizon in gCO2/kWh",
    ["region"],
    registry=REGISTRY,
)
FORECAST_INTENSITY = Gauge(
    "gridshift_forecast_intensity_gco2_kwh",
    "Forecast carbon intensity in gCO2/kWh by hours-ahead (horizon_h)",
    ["region", "horizon_h"],
    registry=REGISTRY,
)
THRESHOLD = Gauge(
    "gridshift_threshold_gco2_kwh",
    "Configured carbon threshold in gCO2/kWh",
    registry=REGISTRY,
)
DEPLOY_NOW = Gauge(
    "gridshift_deploy_now",
    "1 if the latest decision is DEPLOY_NOW, 0 if DEFER",
    registry=REGISTRY,
)
DEFERRALS = Counter(
    "gridshift_deferrals_total",
    "Running count of DEFER decisions",
    registry=REGISTRY,
)
CHECKS = Counter(
    "gridshift_checks_total",
    "Total number of gate checks performed",
    registry=REGISTRY,
)
EMISSIONS_INTENSITY_DELTA = Gauge(
    "gridshift_emissions_intensity_delta_gco2_kwh",
    "Per-kWh carbon saving of the latest decision (current minus cleaner-window mean)",
    registry=REGISTRY,
)
DEPLOY_ENERGY = Gauge(
    "gridshift_deploy_energy_kwh",
    "Assumed energy per deployment used for emissions-avoided estimates",
    registry=REGISTRY,
)
EMISSIONS_AVOIDED = Counter(
    "gridshift_emissions_avoided_grams_total",
    "Estimated cumulative CO2 avoided (grams) by deferring deployments",
    registry=REGISTRY,
)


def record_forecast(forecast: CarbonForecast) -> None:
    """Publish the forecast min and an hourly forecast curve (0..24h ahead)."""
    if not forecast.points:
        return
    if forecast.min_intensity is not None:
        FORECAST_MIN.labels(region=forecast.region).set(forecast.min_intensity)
    gen = forecast.generated_at
    for h in range(0, 25):
        target = gen + timedelta(hours=h)
        # Pick the forecast point closest to this whole-hour horizon.
        closest = min(
            forecast.points,
            key=lambda p: abs((p.timestamp - target).total_seconds()),
        )
        if abs((closest.timestamp - target).total_seconds()) <= 1800:  # within 30 min
            FORECAST_INTENSITY.labels(
                region=forecast.region, horizon_h=f"{h:02d}"
            ).set(closest.intensity)


def record_decision(decision: Decision, deploy_energy_kwh: float = 0.5) -> None:
    """Update decision + emissions metrics from a gate decision."""
    CHECKS.inc()
    CARBON_INTENSITY.labels(region=decision.region).set(decision.current_intensity)
    THRESHOLD.set(decision.threshold)
    DEPLOY_ENERGY.set(deploy_energy_kwh)
    EMISSIONS_INTENSITY_DELTA.set(decision.intensity_delta)
    if decision.action is GateAction.DEPLOY_NOW:
        DEPLOY_NOW.set(1)
    else:
        DEPLOY_NOW.set(0)
        DEFERRALS.inc()
        EMISSIONS_AVOIDED.inc(decision.estimated_grams_avoided(deploy_energy_kwh))
