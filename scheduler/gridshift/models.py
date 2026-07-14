"""Pydantic data models shared across GridShift.

All carbon-intensity values are in grams of CO₂-equivalent per kilowatt-hour
(gCO₂/kWh). All timestamps are timezone-aware and normalised to UTC.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import Enum

from pydantic import BaseModel, Field, field_validator


def _as_utc(value: datetime) -> datetime:
    """Normalise a datetime to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class GateAction(str, Enum):
    """The two outcomes of a gate decision."""

    DEPLOY_NOW = "DEPLOY_NOW"
    DEFER = "DEFER"


class CarbonIntensity(BaseModel):
    """A single point-in-time carbon-intensity reading for a region."""

    region: str
    timestamp: datetime
    intensity: float = Field(..., description="gCO₂/kWh", ge=0)

    @field_validator("timestamp")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return _as_utc(v)


class ForecastPoint(BaseModel):
    """A forecasted carbon-intensity value at a future instant."""

    timestamp: datetime
    intensity: float = Field(..., description="gCO₂/kWh", ge=0)

    @field_validator("timestamp")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return _as_utc(v)


class CarbonForecast(BaseModel):
    """An ordered forecast of carbon intensity over a horizon (typically 24h)."""

    region: str
    generated_at: datetime
    points: list[ForecastPoint]

    @field_validator("generated_at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return _as_utc(v)

    @property
    def horizon(self) -> timedelta:
        if not self.points:
            return timedelta(0)
        return self.points[-1].timestamp - self.generated_at

    @property
    def min_intensity(self) -> float | None:
        if not self.points:
            return None
        return min(p.intensity for p in self.points)

    @property
    def max_intensity(self) -> float | None:
        if not self.points:
            return None
        return max(p.intensity for p in self.points)


class LowCarbonWindow(BaseModel):
    """A contiguous stretch of forecast at or below the threshold."""

    start: datetime
    end: datetime
    min_intensity: float = Field(..., description="gCO₂/kWh")
    mean_intensity: float = Field(..., description="gCO₂/kWh")

    @field_validator("start", "end")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return _as_utc(v)

    @property
    def duration(self) -> timedelta:
        return self.end - self.start


class GateConfig(BaseModel):
    """Inputs to the gating decision."""

    threshold: float = Field(..., description="gCO₂/kWh below which we deploy", gt=0)
    max_defer: timedelta = Field(..., description="Longest we are willing to wait")


class Decision(BaseModel):
    """The structured result of a gate check."""

    action: GateAction
    reason: str
    region: str
    threshold: float
    current_intensity: float
    checked_at: datetime
    next_window: LowCarbonWindow | None = None
    provider: str = "unknown"

    @field_validator("checked_at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return _as_utc(v)

    @property
    def should_deploy(self) -> bool:
        return self.action is GateAction.DEPLOY_NOW

    @property
    def intensity_delta(self) -> float:
        """Per-kWh carbon saving from deferring (gCO₂/kWh).

        The difference between deploying now and deploying in the cleaner window
        (mean of that window). Zero when we deploy now / have no cleaner window.
        """
        if self.action is GateAction.DEFER and self.next_window is not None:
            return round(max(0.0, self.current_intensity - self.next_window.mean_intensity), 1)
        return 0.0

    def estimated_grams_avoided(self, deploy_energy_kwh: float) -> float:
        """Estimated CO₂ avoided (grams) for a deployment of the given energy."""
        return round(self.intensity_delta * deploy_energy_kwh, 1)

    def summary(self) -> str:
        """A human-readable one-to-three line summary of the decision.

        ASCII-only so it renders on every terminal (incl. Windows cp1252).
        """
        head = "[DEPLOY NOW]" if self.should_deploy else "[DEFER]"
        lines = [
            f"{head}  ({self.region})",
            f"  current {self.current_intensity:.0f} gCO2/kWh vs "
            f"threshold {self.threshold:.0f} gCO2/kWh",
            f"  {self.reason}",
        ]
        if self.next_window is not None:
            w = self.next_window
            wait = w.start - self.checked_at
            wait_min = max(0, round(wait.total_seconds() / 60))
            lines.append(
                f"  cleaner window: {w.start:%Y-%m-%d %H:%M}Z -> "
                f"{w.end:%H:%M}Z  (min {w.min_intensity:.0f} gCO2/kWh, "
                f"in ~{wait_min} min)"
            )
        return "\n".join(lines)
