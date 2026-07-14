"""GridShift command-line interface (typer).

Commands
--------
* ``gridshift check``    — decide DEPLOY_NOW vs DEFER; print + emit machine JSON.
* ``gridshift forecast`` — print the next-24h carbon curve.
* ``gridshift serve``    — run the Prometheus /metrics HTTP server.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import timedelta
from pathlib import Path
from typing import Optional

import typer

# Defensive: some consoles (Windows cp1252) can't encode stray non-ASCII.
# Terminal output is ASCII by design, but never crash if something slips through.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, ValueError):  # pragma: no cover - older/odd streams
        pass

from . import metrics as m
from .gating import GateConfig
from .models import GateAction
from .providers import get_provider
from .providers.synthetic import SyntheticCarbonProvider

app = typer.Typer(
    add_completion=False,
    help="Carbon-aware CI/CD gating for the Australian grid.",
    no_args_is_help=True,
)

_DURATION_RE = re.compile(r"(?P<value>\d+(?:\.\d+)?)(?P<unit>[smhd])", re.IGNORECASE)
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(text: str) -> timedelta:
    """Parse durations like ``12h``, ``90m``, ``1h30m``, ``45s``, ``2d``.

    A bare number is interpreted as hours (``6`` -> 6h).
    """
    text = text.strip().lower()
    if not text:
        raise typer.BadParameter("duration is empty")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return timedelta(hours=float(text))
    total = 0.0
    matched = 0
    for match in _DURATION_RE.finditer(text):
        total += float(match.group("value")) * _UNIT_SECONDS[match.group("unit")]
        matched += len(match.group(0))
    if matched != len(text) or total <= 0:
        raise typer.BadParameter(
            f"invalid duration {text!r}; use e.g. '12h', '90m', '1h30m'"
        )
    return timedelta(seconds=total)


def _build_provider(region: Optional[str], synthetic: bool):
    if synthetic:
        from .providers.factory import DEFAULT_REGION

        return SyntheticCarbonProvider(
            region=region or os.environ.get("CARBON_REGION") or DEFAULT_REGION
        )
    return get_provider(region)


def _emit_github_output(result: dict) -> None:
    """Append machine-readable outputs to $GITHUB_OUTPUT when running in CI."""
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    delim = "GRIDSHIFT_EOF"
    lines = [
        f"action={result['action']}",
        f"should_deploy={'true' if result['should_deploy'] else 'false'}",
        f"region={result['region']}",
        f"current_intensity={result['current_intensity']}",
        f"threshold={result['threshold']}",
        f"reason={result['reason']}",
        f"result<<{delim}",
        json.dumps(result),
        delim,
    ]
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def _decision_to_dict(decision, deploy_energy_kwh: float = 0.5) -> dict:
    result = decision.model_dump(mode="json")
    result["should_deploy"] = decision.should_deploy
    result["intensity_delta"] = decision.intensity_delta
    result["deploy_energy_kwh"] = deploy_energy_kwh
    result["estimated_grams_avoided"] = decision.estimated_grams_avoided(deploy_energy_kwh)
    return result


@app.command()
def check(
    threshold: float = typer.Option(
        350.0, "--threshold", "-t", help="Carbon threshold in gCO2/kWh."
    ),
    max_defer: str = typer.Option(
        "12h", "--max-defer", "-d", help="Longest we may defer, e.g. '12h', '90m'."
    ),
    region: Optional[str] = typer.Option(
        None, "--region", "-r", help="Region/zone, e.g. AU-NSW (defaults to env)."
    ),
    json_out: Optional[Path] = typer.Option(
        None, "--json-out", help="Write the full JSON decision to this file."
    ),
    print_json: bool = typer.Option(
        False, "--json", help="Also print the JSON decision to stdout."
    ),
    synthetic: bool = typer.Option(
        False, "--synthetic", help="Force the offline synthetic provider."
    ),
    fail_on_defer: bool = typer.Option(
        False, "--fail-on-defer", help="Exit non-zero (2) when the decision is DEFER."
    ),
    deploy_energy_kwh: float = typer.Option(
        0.5, "--deploy-energy-kwh", help="Assumed energy per deployment (kWh) for emissions estimates."
    ),
) -> None:
    """Decide whether to deploy now or defer to a cleaner-grid window."""
    provider = _build_provider(region, synthetic)
    config = GateConfig(threshold=threshold, max_defer=parse_duration(max_defer))

    current = provider.get_current()
    forecast = provider.get_forecast(24)
    from .gating import decide

    decision = decide(
        current, forecast, config, provider_name=getattr(provider, "name", "unknown")
    )
    m.record_forecast(forecast)
    m.record_decision(decision, deploy_energy_kwh=deploy_energy_kwh)

    result = _decision_to_dict(decision, deploy_energy_kwh)

    typer.echo(decision.summary())
    if decision.action is GateAction.DEFER and decision.intensity_delta > 0:
        typer.echo(
            f"  est. saving: {decision.intensity_delta:.0f} gCO2/kWh x "
            f"{deploy_energy_kwh:g} kWh = {result['estimated_grams_avoided']:.0f} gCO2 avoided"
        )
    typer.echo(f"  provider: {decision.provider}")

    if json_out is not None:
        json_out.write_text(json.dumps(result, indent=2), encoding="utf-8")
        typer.echo(f"  wrote: {json_out}")
    _emit_github_output(result)
    if print_json:
        typer.echo(json.dumps(result, indent=2))

    if fail_on_defer and decision.action is GateAction.DEFER:
        raise typer.Exit(code=2)


@app.command()
def forecast(
    region: Optional[str] = typer.Option(
        None, "--region", "-r", help="Region/zone, e.g. AU-NSW (defaults to env)."
    ),
    hours: int = typer.Option(24, "--hours", "-H", help="Forecast horizon in hours."),
    threshold: Optional[float] = typer.Option(
        None, "--threshold", "-t", help="Mark points at/below this threshold (gCO2/kWh)."
    ),
    synthetic: bool = typer.Option(
        False, "--synthetic", help="Force the offline synthetic provider."
    ),
    print_json: bool = typer.Option(
        False, "--json", help="Print the forecast as JSON instead of a table."
    ),
) -> None:
    """Print the carbon-intensity curve for the next N hours."""
    provider = _build_provider(region, synthetic)
    fc = provider.get_forecast(hours)

    if print_json:
        typer.echo(json.dumps(fc.model_dump(mode="json"), indent=2))
        return

    lo = fc.min_intensity or 0.0
    hi = fc.max_intensity or 1.0
    span = max(1.0, hi - lo)
    width = 32

    typer.echo(
        f"Carbon forecast - {fc.region}  "
        f"(provider={getattr(provider, 'name', '?')}, {len(fc.points)} points)"
    )
    typer.echo(f"  min {lo:.0f}  max {hi:.0f} gCO2/kWh")
    if threshold is not None:
        typer.echo(f"  threshold {threshold:.0f} gCO2/kWh (marked with *)")
    typer.echo("")

    for p in fc.points:
        filled = int(round((p.intensity - lo) / span * width))
        bar = "#" * filled + "." * (width - filled)
        mark = " "
        if threshold is not None and p.intensity <= threshold:
            mark = "*"
        typer.echo(
            f"  {p.timestamp:%m-%d %H:%M}Z {mark} {bar} {p.intensity:6.0f}"
        )


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", "--host", help="Bind host."),
    port: int = typer.Option(7860, "--port", "-p", help="Bind port."),
    threshold: float = typer.Option(
        350.0, "--threshold", "-t", help="Carbon threshold in gCO2/kWh."
    ),
    max_defer: str = typer.Option(
        "12h", "--max-defer", "-d", help="Longest we may defer, e.g. '12h'."
    ),
    region: Optional[str] = typer.Option(
        None, "--region", "-r", help="Region/zone, e.g. AU-NSW (defaults to env)."
    ),
    synthetic: bool = typer.Option(
        False, "--synthetic", help="Force the offline synthetic provider."
    ),
    interval: float = typer.Option(
        60.0, "--interval", help="Seconds between background re-evaluations."
    ),
    deploy_energy_kwh: float = typer.Option(
        0.5, "--deploy-energy-kwh", help="Assumed energy per deployment (kWh) for emissions estimates."
    ),
) -> None:
    """Run the Prometheus /metrics HTTP server (blocking)."""
    from .server import serve as run_server

    provider = _build_provider(region, synthetic)
    config = GateConfig(threshold=threshold, max_defer=parse_duration(max_defer))
    run_server(
        provider, config, host=host, port=port, interval=interval,
        deploy_energy_kwh=deploy_energy_kwh,
    )


def main() -> None:  # pragma: no cover - console-script convenience
    app()


if __name__ == "__main__":  # pragma: no cover
    app()
