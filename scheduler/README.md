# GridShift scheduler

The Python core of **GridShift** — carbon-aware CI/CD gating for the Australian
grid. It fetches grid carbon-intensity data (or models it offline) and decides
whether a deployment should run **now** or **defer** to a cleaner-grid window.

Runs **fully offline for free**: with no API token it uses a built-in synthetic
provider that models a realistic diurnal curve (midday solar dip, evening peak).

## Install

```bash
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -e ".[dev]"
```

## Commands

> If the `gridshift` command isn't found (its install dir isn't on your `PATH`),
> use the PATH-independent form `python -m gridshift ...` — it's equivalent.

```bash
# Decide now vs defer (synthetic provider, no token required)
gridshift check --threshold 350 --max-defer 12h
# ...or, equivalently, PATH-independent:
python -m gridshift check --threshold 350 --max-defer 12h

# Force offline synthetic provider explicitly and print JSON
gridshift check --synthetic --json

# Print the next-24h carbon curve, marking sub-threshold points
gridshift forecast --threshold 350

# Serve Prometheus metrics at http://localhost:7860/metrics
gridshift serve --port 7860 --synthetic
```

### Real data (ElectricityMaps)

```bash
export CARBON_API_TOKEN=...   # free personal token
export CARBON_REGION=AU-NSW
gridshift check --threshold 350 --max-defer 12h
```

The provider auto-selects: token present → live ElectricityMaps; otherwise →
synthetic.

## CI integration

`gridshift check` writes machine-readable results to `$GITHUB_OUTPUT` (when set)
and, with `--json-out PATH`, to a file. `--fail-on-defer` makes the process exit
`2` on DEFER so a pipeline step can gate on it.

Outputs written to `$GITHUB_OUTPUT`: `action`, `should_deploy`, `region`,
`current_intensity`, `threshold`, `reason`, and `result` (the full JSON).

## Tests

```bash
pytest
```

## Docker (serve mode)

```bash
docker build -t gridshift .
docker run -p 7860:7860 gridshift
```

## Layout

```
gridshift/
  models.py            # pydantic models
  providers/           # base interface, synthetic, electricitymaps, factory
  gating.py            # threshold / defer-window decision + next-window search
  metrics.py           # prometheus-client instrumentation
  server.py            # /metrics HTTP server
  cli.py               # typer CLI (check / forecast / serve)
tests/                 # curve shape, gate boundaries, next-window
```
