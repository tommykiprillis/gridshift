"""Prometheus instrumentation for GridShift.

Exposes the current carbon intensity, the latest gate decision, and a running
count of deferrals, so a Prometheus scrape of ``/metrics`` (or a one-shot push
from ``gridshift check``) makes carbon-aware gating observable.
"""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge

from .models import Decision, GateAction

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


def record_decision(decision: Decision, forecast_min: float | None = None) -> None:
    """Update all metrics from a gate decision."""
    CHECKS.inc()
    CARBON_INTENSITY.labels(region=decision.region).set(decision.current_intensity)
    THRESHOLD.set(decision.threshold)
    if forecast_min is not None:
        FORECAST_MIN.labels(region=decision.region).set(forecast_min)
    if decision.action is GateAction.DEPLOY_NOW:
        DEPLOY_NOW.set(1)
    else:
        DEPLOY_NOW.set(0)
        DEFERRALS.inc()
