"""Shared pytest fixtures/helpers."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from gridshift.providers.synthetic import SyntheticCarbonProvider


def at(hour: int, minute: int = 0, *, day: int = 15) -> datetime:
    """A UTC datetime on 2026-07-{day} at the given time."""
    return datetime(2026, 7, day, hour, minute, tzinfo=timezone.utc)


@pytest.fixture
def synthetic_nsw():
    """A synthetic provider whose clock is pinned (deterministic tests)."""

    def _make(now: datetime, region: str = "AU-NSW") -> SyntheticCarbonProvider:
        return SyntheticCarbonProvider(region=region, now=now)

    return _make
