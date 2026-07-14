"""An offline, deterministic synthetic carbon provider.

Models a realistic Australian-grid diurnal carbon curve so GridShift always works
with no API token and no network:

* a **midday solar dip** — rooftop + utility solar push fossil generation off the
  grid around 12:00–14:00 local time, so intensity bottoms out then;
* an **evening peak** — solar fades while demand stays high, gas/coal ramp up, so
  intensity peaks around 18:00–19:00 local time;
* a moderate overnight baseload level in between.

The curve is a pure function of local time and region, so it is fully
deterministic and testable. Per-region parameters give each NEM region a
distinct level and solar swing (e.g. TAS is hydro-dominated and low; NSW/QLD are
coal-heavy and high).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from ..models import CarbonForecast, CarbonIntensity, ForecastPoint

# Region -> (UTC offset hours, baseline gCO₂/kWh, solar-dip depth, evening-peak height)
# Baselines are illustrative but in the right ballpark for each NEM/SWIS region.
_REGION_PARAMS: dict[str, tuple[float, float, float, float]] = {
    "AU-NSW": (10.0, 480.0, 230.0, 180.0),
    "AU-QLD": (10.0, 520.0, 250.0, 170.0),
    "AU-VIC": (10.0, 540.0, 240.0, 190.0),  # brown coal, high baseline
    "AU-SA": (9.5, 250.0, 200.0, 160.0),    # wind + solar, low & volatile
    "AU-TAS": (10.0, 140.0, 60.0, 70.0),    # hydro, low
    "AU-WA": (8.0, 470.0, 190.0, 150.0),    # gas + coal (SWIS)
    "AU-NT": (9.5, 560.0, 120.0, 120.0),    # gas, little solar penetration
    "AU-ACT": (10.0, 470.0, 230.0, 180.0),
}

_DEFAULT_PARAMS = (10.0, 480.0, 230.0, 180.0)

#: Fixed floor so intensity never goes non-physical.
_FLOOR = 30.0

#: Resolution of the synthetic forecast.
_STEP = timedelta(minutes=30)


def _params(region: str) -> tuple[float, float, float, float]:
    return _REGION_PARAMS.get(region.upper(), _DEFAULT_PARAMS)


def intensity_at(when: datetime, region: str) -> float:
    """Deterministic carbon intensity (gCO₂/kWh) for ``region`` at instant ``when``.

    Pure function of local time-of-day; identical inputs always give identical
    output, which is what the tests rely on.
    """
    offset_h, base, solar_depth, evening_height = _params(region)
    when_utc = when.astimezone(timezone.utc) if when.tzinfo else when.replace(tzinfo=timezone.utc)
    # Local hour-of-day as a float in [0, 24).
    local = when_utc + timedelta(hours=offset_h)
    hour = local.hour + local.minute / 60.0 + local.second / 3600.0

    # Midday solar dip: a Gaussian trough centred at 13:00 (sigma 3h).
    solar = solar_depth * math.exp(-((hour - 13.0) ** 2) / (2 * 3.0**2))
    # Evening peak: a Gaussian bump centred at 18:30 (sigma 2h).
    evening = evening_height * math.exp(-((hour - 18.5) ** 2) / (2 * 2.0**2))
    # Gentle pre-dawn softening of demand (small early-morning trough at 04:00).
    predawn = 40.0 * math.exp(-((hour - 4.0) ** 2) / (2 * 2.5**2))

    intensity = base - solar + evening - predawn
    return round(max(_FLOOR, intensity), 1)


class SyntheticCarbonProvider:
    """Offline provider producing a realistic diurnal curve. No token required."""

    name = "synthetic"

    def __init__(self, region: str = "AU-NSW", *, now: datetime | None = None) -> None:
        self.region = region.upper()
        # ``now`` is injectable for deterministic tests; defaults to wall clock.
        self._now = now

    def _clock(self) -> datetime:
        return (self._now or datetime.now(timezone.utc)).astimezone(timezone.utc)

    def get_current(self) -> CarbonIntensity:
        now = self._clock()
        return CarbonIntensity(
            region=self.region,
            timestamp=now,
            intensity=intensity_at(now, self.region),
        )

    def get_forecast(self, hours: int = 24) -> CarbonForecast:
        now = self._clock()
        steps = max(1, int(round(hours * 3600 / _STEP.total_seconds())))
        points = [
            ForecastPoint(
                timestamp=now + i * _STEP,
                intensity=intensity_at(now + i * _STEP, self.region),
            )
            for i in range(steps + 1)
        ]
        return CarbonForecast(region=self.region, generated_at=now, points=points)
