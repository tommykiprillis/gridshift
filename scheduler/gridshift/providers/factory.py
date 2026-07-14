"""Auto-selection of a carbon provider from the environment.

If ``CARBON_API_TOKEN`` is present, use the real ElectricityMaps adapter;
otherwise fall back to the offline synthetic provider so the tool always works
with no token and no network.
"""

from __future__ import annotations

import os

from .base import CarbonProvider
from .electricitymaps import ElectricityMapsProvider
from .synthetic import SyntheticCarbonProvider

DEFAULT_REGION = "AU-NSW"


def get_provider(region: str | None = None) -> CarbonProvider:
    """Return the appropriate provider based on the environment.

    Parameters
    ----------
    region:
        Override the region. Defaults to ``CARBON_REGION`` env var, then
        ``AU-NSW``.
    """
    resolved_region = region or os.environ.get("CARBON_REGION") or DEFAULT_REGION
    token = os.environ.get("CARBON_API_TOKEN")
    if token:
        return ElectricityMapsProvider(token=token, region=resolved_region)
    return SyntheticCarbonProvider(region=resolved_region)
