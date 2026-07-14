"""The carbon-provider interface.

A provider knows how to answer two questions for an Australian region:

* what is the grid carbon intensity *right now*?
* what does it look like over the *next 24 hours*?

Everything downstream (gating, metrics, CLI) depends only on this interface, so
the real ElectricityMaps adapter and the offline synthetic model are fully
interchangeable.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..models import CarbonForecast, CarbonIntensity


class ProviderError(RuntimeError):
    """Raised when a provider cannot fulfil a request."""


@runtime_checkable
class CarbonProvider(Protocol):
    """Clean interface every carbon-intensity source implements."""

    #: Stable identifier used in metrics/output, e.g. "synthetic" or "electricitymaps".
    name: str

    #: The Australian region/zone this provider is bound to, e.g. "AU-NSW".
    region: str

    def get_current(self) -> CarbonIntensity:
        """Return the current carbon intensity for the region (gCO₂/kWh)."""
        ...

    def get_forecast(self, hours: int = 24) -> CarbonForecast:
        """Return a forecast covering roughly the next ``hours`` hours."""
        ...
