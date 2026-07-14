# GridShift

**Carbon-aware CI/CD gating for the Australian grid.**

GridShift fetches Australian electricity-grid carbon-intensity data and decides
whether a deployment should run *now* or *defer* to a cleaner-grid window. It is a
platform-engineering tool spanning three concerns: **CI/CD gating**,
**infrastructure-as-code**, and **observability**.

Every part is buildable and demoable **entirely for free**. The default demo runs
**fully locally** and needs **no cloud account and no API token** — a built-in
synthetic grid model provides a realistic diurnal carbon curve offline.

---

## Why

Grid carbon intensity (gCO₂/kWh) swings widely over a day. On a solar-heavy grid
like Australia's NEM it dips around midday (rooftop + utility solar) and peaks in
the evening (solar drops, demand stays high, gas/coal ramps). A deployment — CI
runners, image builds, batch jobs, canary bake time — burns real energy. If the
work can tolerate a short delay, running it during a cleaner window cuts the
carbon cost of shipping software at close to zero dollar cost.

GridShift turns that idea into a gate: **"deploy now, or wait for cleaner power."**

---

## Repository layout

```
gridshift/
├── CLAUDE.md               # this file
├── scheduler/              # Python 3.11 core: carbon client, gating, CLI, metrics
│   ├── gridshift/
│   │   ├── models.py       # pydantic data models
│   │   ├── providers/      # carbon-intensity providers (real + synthetic) + factory
│   │   ├── gating.py       # threshold / defer-window decision logic
│   │   ├── metrics.py      # prometheus-client instrumentation
│   │   ├── server.py       # tiny HTTP server exposing /metrics
│   │   └── cli.py          # typer CLI: check / forecast / serve
│   ├── tests/              # pytest: curve shape, gate boundaries, next-window
│   ├── pyproject.toml
│   └── Dockerfile          # serve/metrics mode, port 7860 (non-root)
├── infra/                  # infrastructure-as-code (Azure Bicep)
│   ├── main.bicep          # Container Apps env + app (scale-to-zero) + Log Analytics
│   ├── main.bicepparam     # parameters (image, region, threshold)
│   └── deploy.md           # exact `az deployment` commands + cost guardrails
├── dashboard/              # observability: docker-compose scheduler + Prometheus + Grafana
│   ├── docker-compose.yml  # zero-cost local stack (auto-provisioned Grafana)
│   ├── prometheus/         # scrape config
│   └── grafana/            # provisioned datasource + pre-built dashboard
└── .github/workflows/      # CI/CD + security pipelines
    ├── carbon-aware-deploy.yml  # gate on gridshift check -> deploy or defer
    └── security.yml             # Trivy (fs + image) + Gitleaks + Bicep lint
```

All four areas are implemented: `scheduler/`, `infra/`, `dashboard/`, and
`.github/workflows/`.

---

## Stack

| Concern            | Choice                                                        |
| ------------------ | ------------------------------------------------------------ |
| Language / runtime | Python 3.11                                                   |
| HTTP client        | `httpx`                                                       |
| Data models        | `pydantic` v2                                                 |
| Metrics            | `prometheus-client`                                          |
| CLI                | `typer`                                                       |
| Tests              | `pytest`                                                      |
| Packaging          | `pyproject.toml` (setuptools), console script `gridshift`    |
| Container          | Docker (serve mode on port 7860)                             |
| Carbon data (real) | ElectricityMaps free API (`AU-*` zones), token via env       |
| Carbon data (demo) | Built-in `SyntheticCarbonProvider` (offline diurnal model)   |
| Infra              | Azure Bicep → Container Apps (Consumption) + Log Analytics    |
| CI/CD              | GitHub Actions (carbon-aware deploy gate)                    |
| Security           | Trivy (fs + image), Gitleaks, Bicep lint — free/OSS          |
| Observability      | Prometheus scrape of `/metrics` + Grafana dashboard          |

### Infrastructure (`infra/`)

Azure **Bicep** provisions a **Container Apps** environment on the Consumption
plan (serverless, **scale-to-zero** — `minReplicas: 0`), a Container App running
the scheduler image (0.25 vCPU / 0.5 GiB), and a **Log Analytics** workspace with
capped ingestion. Parameters: `image`, `location`, `carbonThreshold`,
`carbonRegion`. Designed to stay inside the Azure Container Apps free monthly
grant. **Nothing deploys automatically** — see [`infra/deploy.md`](infra/deploy.md)
for the exact `az deployment` commands and the required spending-limit / $0-budget
guardrails. Validate locally with `bicep lint infra/main.bicep` and
`bicep build infra/main.bicep`.

### CI/CD & security (`.github/workflows/`)

- **`carbon-aware-deploy.yml`** — on push to `main`, `workflow_dispatch`, and a
  3-hourly cron. Runs `gridshift check`, parses the JSON decision into job
  outputs, then branches: **DEPLOY_NOW** builds the image and (only if the
  `AZURE_CREDENTIALS` secret exists) runs `az containerapp update`; **DEFER**
  prints the next low-carbon window and skips. Passes with **no secrets** — the
  cloud call no-ops when `AZURE_CREDENTIALS` is absent.
- **`security.yml`** — Trivy filesystem scan (vuln + secret + misconfig) and
  image scan, both failing on HIGH/CRITICAL; Gitleaks secret scan over full
  history; and a Bicep lint + build job. All free, open-source actions/tools.

### Provider selection

The carbon client sits behind a clean interface (`CarbonProvider`). Two providers
implement it:

1. **`ElectricityMapsProvider`** — real adapter. Reads `CARBON_API_TOKEN` and
   `CARBON_REGION` (e.g. `AU-NSW`) from the environment and calls ElectricityMaps'
   `carbon-intensity/latest` and `carbon-intensity/forecast` endpoints.
2. **`SyntheticCarbonProvider`** — models a realistic diurnal curve (midday solar
   dip, evening peak) per Australian region. Fully deterministic and offline.

`get_provider()` **auto-selects**: if `CARBON_API_TOKEN` is set it uses the real
adapter, otherwise it falls back to the synthetic provider so the tool always
works with no token.

---

## Gating model

Given a **threshold** (gCO₂/kWh) and a **maximum defer window**:

- If **current intensity ≤ threshold** → **`DEPLOY_NOW`**.
- Else, search the next-24h forecast (within the defer window) for the next
  contiguous window at or below the threshold:
  - found → **`DEFER`**, returning that low-carbon window.
  - none within the defer window → **`DEPLOY_NOW`** anyway (CI is never blocked
    forever), with a reason explaining no cleaner window was available.

The decision is a structured object (action, reason, current intensity,
threshold, next low-carbon window) plus a human-readable summary.

---

## Run instructions

All commands are run from `scheduler/`.

```bash
cd scheduler

# One-time setup (creates a virtualenv and installs the package + dev deps)
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -e ".[dev]"

# If the `gridshift` command isn't on your PATH, use `python -m gridshift ...`
# (equivalent, PATH-independent) in place of `gridshift ...` below.

# --- Demo (offline, no token, synthetic provider) ---

# Decide now vs defer; prints a summary and writes JSON for CI to parse
gridshift check --threshold 350 --max-defer 12h

# Print the next-24h carbon curve as a table / sparkline
gridshift forecast

# Serve Prometheus metrics on http://localhost:7860/metrics
gridshift serve --port 7860

# --- Real data ---
export CARBON_API_TOKEN=...      # ElectricityMaps free token
export CARBON_REGION=AU-NSW
gridshift check --threshold 350 --max-defer 12h
```

### Tests

```bash
cd scheduler
pytest
```

### Docker (serve / metrics mode)

```bash
cd scheduler
docker build -t gridshift .
docker run -p 7860:7860 gridshift          # synthetic provider, /metrics on :7860
docker run -p 7860:7860 \
  -e CARBON_API_TOKEN=... -e CARBON_REGION=AU-NSW gridshift
```

### CI usage (GitHub Actions)

`gridshift check` writes machine-readable results to `$GITHUB_OUTPUT` (when set)
and to a JSON file (`--json-out`). A workflow can gate a deploy on the `action`
output, and `--fail-on-defer` makes the process exit non-zero when deferring so a
step can fail fast.

```yaml
- id: carbon
  run: gridshift check --threshold 350 --max-defer 6h
- if: steps.carbon.outputs.action == 'DEPLOY_NOW'
  run: ./deploy.sh
```

---

## Metrics exposed at `/metrics`

| Metric                                       | Type    | Meaning                                        |
| -------------------------------------------- | ------- | ---------------------------------------------- |
| `gridshift_carbon_intensity_gco2_kwh`        | Gauge   | Current grid carbon intensity (by region)      |
| `gridshift_forecast_min_gco2_kwh`            | Gauge   | Minimum forecast intensity over horizon        |
| `gridshift_forecast_intensity_gco2_kwh`      | Gauge   | Forecast curve by hours-ahead (`horizon_h`)    |
| `gridshift_threshold_gco2_kwh`               | Gauge   | Configured carbon threshold                    |
| `gridshift_deploy_now`                       | Gauge   | 1 if latest decision is DEPLOY_NOW else 0      |
| `gridshift_emissions_intensity_delta_gco2_kwh` | Gauge | Per-kWh saving of the latest decision          |
| `gridshift_deploy_energy_kwh`                | Gauge   | Assumed energy per deployment (estimates)      |
| `gridshift_emissions_avoided_grams_total`    | Counter | Estimated cumulative CO₂ avoided by deferring  |
| `gridshift_deferrals_total`                  | Counter | Running count of DEFER decisions               |
| `gridshift_checks_total`                     | Counter | Total gate checks performed                    |

### Emissions-avoided estimate

On a `DEFER`, the per-kWh saving is `current − mean(cleaner window)` gCO₂/kWh.
Multiplied by an assumed per-deployment energy (`--deploy-energy-kwh`, default
0.5 kWh) it gives grams of CO₂ avoided, accumulated in
`gridshift_emissions_avoided_grams_total`. It is an **estimate** — each recorded
DEFER adds its projected saving (in the always-on server this accumulates as an
ongoing estimate while the grid stays dirty).

### Observability stack (`dashboard/`)

`docker compose up` in `dashboard/` runs the scheduler (serve mode), Prometheus
(scraping `scheduler:7860/metrics`), and Grafana with an auto-provisioned
datasource and a pre-built dashboard (anonymous access on
`http://localhost:3000`). Panels: current intensity, 24h forecast curve,
DEPLOY/DEFER over time, and estimated emissions avoided.
