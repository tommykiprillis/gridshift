"""Real carbon-intensity adapter for the ElectricityMaps API.

ElectricityMaps offers a free personal API token scoped to a single zone. It
exposes carbon intensity directly in gCO₂eq/kWh, with both a "latest" reading and
a forward-looking forecast — exactly what GridShift needs.

Docs: https://static.electricitymaps.com/api/docs/index.html

Endpoints used (header ``auth-token: <CARBON_API_TOKEN>``):

* GET /v3/carbon-intensity/latest?zone=AU-NSW
* GET /v3/carbon-intensity/forecast?zone=AU-NSW

Australian zones include AU-NSW, AU-QLD, AU-VIC, AU-SA, AU-TAS, AU-WA, AU-NT.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

import httpx

from ..models import CarbonForecast, CarbonIntensity, ForecastPoint
from .base import ProviderError

_BASE_URL = "https://api.electricitymap.org/v3"
_DEFAULT_TIMEOUT = 15.0


def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 timestamp (handles the trailing ``Z``)."""
    text = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ElectricityMapsProvider:
    """Fetches live carbon intensity + forecast from ElectricityMaps."""

    name = "electricitymaps"

    def __init__(
        self,
        token: str,
        region: str = "AU-NSW",
        *,
        base_url: str = _BASE_URL,
        client: httpx.Client | None = None,
        timeout: float = _DEFAULT_TIMEOUT,
    ) -> None:
        if not token:
            raise ProviderError("ElectricityMapsProvider requires an API token")
        self._token = token
        self.region = region.upper()
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    @classmethod
    def from_env(cls) -> "ElectricityMapsProvider":
        """Build from ``CARBON_API_TOKEN`` and ``CARBON_REGION`` env vars."""
        token = os.environ.get("CARBON_API_TOKEN", "")
        region = os.environ.get("CARBON_REGION", "AU-NSW")
        if not token:
            raise ProviderError("CARBON_API_TOKEN is not set")
        return cls(token=token, region=region)

    # -- internal ---------------------------------------------------------

    def _get(self, path: str) -> dict:
        headers = {"auth-token": self._token}
        params = {"zone": self.region}
        try:
            if self._client is not None:
                resp = self._client.get(
                    f"{self._base_url}{path}", headers=headers, params=params
                )
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.get(
                        f"{self._base_url}{path}", headers=headers, params=params
                    )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as exc:  # pragma: no cover - network path
            raise ProviderError(
                f"ElectricityMaps returned {exc.response.status_code} for {path}"
            ) from exc
        except httpx.HTTPError as exc:  # pragma: no cover - network path
            raise ProviderError(f"ElectricityMaps request failed: {exc}") from exc

    # -- interface --------------------------------------------------------

    def get_current(self) -> CarbonIntensity:
        data = self._get("/carbon-intensity/latest")
        intensity = data.get("carbonIntensity")
        if intensity is None:
            raise ProviderError("ElectricityMaps latest response missing carbonIntensity")
        return CarbonIntensity(
            region=self.region,
            timestamp=_parse_dt(data["datetime"]),
            intensity=float(intensity),
        )

    def get_forecast(self, hours: int = 24) -> CarbonForecast:
        data = self._get("/carbon-intensity/forecast")
        raw = data.get("forecast") or []
        if not raw:
            raise ProviderError("ElectricityMaps forecast response was empty")
        generated = _parse_dt(data.get("updatedAt") or raw[0]["datetime"])
        horizon_end = generated.timestamp() + hours * 3600
        points: list[ForecastPoint] = []
        for entry in raw:
            ts = _parse_dt(entry["datetime"])
            if ts.timestamp() > horizon_end:
                break
            points.append(ForecastPoint(timestamp=ts, intensity=float(entry["carbonIntensity"])))
        if not points:
            raise ProviderError("ElectricityMaps forecast had no points within horizon")
        return CarbonForecast(region=self.region, generated_at=generated, points=points)
