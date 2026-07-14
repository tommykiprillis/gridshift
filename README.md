# GridShift 🌏⚡

**Carbon-aware CI/CD gating for the Australian grid.**

GridShift decides whether a deployment should run **now** or **defer** to a
cleaner-grid window, based on real Australian electricity carbon-intensity data.
It's a platform-engineering tool that spans **CI/CD gating**,
**infrastructure-as-code**, and **observability** — and it runs **entirely for
free**, with the default demo fully local and needing **no cloud account and no
API token**.

> **Why this matters for Alinta.** Alinta Energy's mission pairs reliable,
> affordable energy with a real decarbonisation pathway. Platform engineering is
> where that mission meets day-to-day delivery: every pipeline run, image build,
> and canary bake burns electricity, and on Australia's NEM the carbon cost of
> that electricity swings by 2–3× across a single day. GridShift lets a platform
> team ship software *when the grid is cleanest* — cutting the emissions of
> delivery toward zero at **zero dollar cost**, and making that saving
> **observable** on a dashboard the whole org can see.

---

## The idea in one picture

On a solar-heavy grid, carbon intensity dips around **midday** (rooftop + utility
solar) and peaks in the **evening** (solar fades, demand stays high, gas/coal
ramp). Deferring a tolerant deployment from the evening peak into the midday dip
can roughly **halve** its carbon cost.

```
gCO2/kWh
 620 |            ██  <- evening peak: DEFER
     |          ██  ██
 450 |  ██  ██ ██    ██ ██
     |    ██          ...
 254 |        ▼ midday solar dip: DEPLOY NOW
     +--------------------------------> hour of day
      00   06   12   18   24
```

---

## Architecture

```mermaid
flowchart TD
    subgraph Data["Carbon data (pluggable)"]
        EM["ElectricityMaps API<br/>(live AU-* zones)"]
        SYN["SyntheticCarbonProvider<br/>(offline diurnal model)"]
    end

    subgraph Core["scheduler/ — Python 3.11"]
        PROV["CarbonProvider interface<br/>auto-selects on CARBON_API_TOKEN"]
        GATE["Gating logic<br/>threshold + max-defer → DEPLOY_NOW / DEFER"]
        CLI["Typer CLI<br/>check · forecast · serve"]
        MET["Prometheus /metrics<br/>intensity · decision · emissions avoided"]
    end

    subgraph CICD[".github/workflows/"]
        GATEJOB["carbon-aware-deploy.yml<br/>gate → deploy or defer"]
        SEC["security.yml<br/>Trivy · Gitleaks · Bicep lint"]
    end

    subgraph Obs["dashboard/ — observability"]
        PROM["Prometheus"]
        GRAF["Grafana<br/>(auto-provisioned dashboard)"]
    end

    subgraph Infra["infra/ — Azure Bicep (optional)"]
        ACA["Container Apps (Consumption)<br/>scale-to-zero"]
        LAW["Log Analytics"]
    end

    EM --> PROV
    SYN --> PROV
    PROV --> GATE --> CLI --> MET
    GATE --> GATEJOB
    GATEJOB -->|DEPLOY_NOW + creds| ACA
    MET --> PROM --> GRAF
    ACA --> LAW
    SEC -.->|scans| Core
```

---

## The carbon-aware CI/CD gate

The gate is a single question asked before deploying:

> Is the grid clean enough right now, and if not, is there a cleaner window
> coming soon enough to be worth waiting for?

Given a **threshold** (gCO₂/kWh) and a **maximum defer window**:

- **current ≤ threshold** → **`DEPLOY_NOW`** (the grid is clean enough).
- else, look in the 24h forecast for the next window at/below the threshold that
  starts within the defer limit:
  - found → **`DEFER`**, reporting that low-carbon window and the estimated
    emissions avoided by waiting;
  - none within the defer limit → **`DEPLOY_NOW`** anyway, so a pipeline is
    **never blocked forever**.

`gridshift check` prints this decision and writes machine-readable JSON to
`$GITHUB_OUTPUT`, so a workflow can gate a deploy step on it. See
[`.github/workflows/carbon-aware-deploy.yml`](.github/workflows/carbon-aware-deploy.yml):
the `DEPLOY_NOW` branch builds the image and (only if an `AZURE_CREDENTIALS`
secret exists) updates the Container App; the `DEFER` branch reports the next
clean window and skips. **It passes with no secrets configured.**

---

## Local demo (zero cost, no account, no token)

Requires only Docker Desktop (with Compose).

```bash
# From the repo root:
cd dashboard
docker compose up --build      # builds the scheduler, starts Prometheus + Grafana
```

Then open **Grafana at http://localhost:3000** — the GridShift dashboard is
already loaded (anonymous access, no login). Within ~30s the panels populate
from live metrics: current carbon intensity, the 24-hour forecast curve, the
DEPLOY/DEFER decision over time, and the **estimated CO₂ avoided**.

Other endpoints:

- Scheduler metrics: http://localhost:7860/metrics
- Prometheus: http://localhost:9090

Try the CLI decision directly (in another terminal):

```bash
cd scheduler
pip install -e ".[dev]"

python -m gridshift check --threshold 350 --max-defer 12h   # DEPLOY_NOW or DEFER + JSON
python -m gridshift forecast --threshold 350                # the diurnal curve
```

> The dashboard is driven by the always-on `scheduler` container's own gate
> evaluation (every 15s). Running `gridshift check` on the CLI is a separate,
> one-shot decision — great for seeing the JSON a CI job would consume.

Tear down with `docker compose down` (add `-v` to remove volumes).

### Capture a demo GIF

1. `cd dashboard && docker compose up --build` and open http://localhost:3000.
2. Let it run a few minutes so the time-series panels and the **Cumulative CO₂
   avoided** line build up.
3. Record the Grafana tab:
   - **Windows:** Xbox Game Bar (`Win+G`) or [ScreenToGif](https://www.screentogif.com/) (free, open-source).
   - **macOS:** `Cmd+Shift+5` to record, then convert with `ffmpeg -i demo.mov -vf "fps=12,scale=1200:-1" demo.gif`.
   - **Linux:** [Peek](https://github.com/phw/peek).
4. Save it to `docs/demo.gif` and reference it here.

---

## Free deploy options

### 1. Primary — fully local (recommended, $0, no account)

The `dashboard/` Docker Compose stack above **is** the deployment. It costs
nothing, needs no cloud account, and runs the scheduler, Prometheus, and a
provisioned Grafana on your machine.

### 2. Optional — Azure Container Apps (within the free monthly grant)

> [!CAUTION]
> **Before deploying anything to Azure, set up cost guardrails:**
> 1. **Enable a spending limit** on eligible subscriptions (Free Trial, Azure for
>    Students) so the subscription is disabled rather than charged.
> 2. **Create a $0 budget alert** (Cost Management → Budgets, amount `1`, alerts
>    at low thresholds) so you're warned the instant anything costs money.
> 3. **Delete resources when done** (`az group delete`).

The [`infra/`](infra/) Bicep provisions a **scale-to-zero** Container App
(`minReplicas: 0`, 0.25 vCPU / 0.5 GiB) plus a Log Analytics workspace, designed
to stay inside the **Azure Container Apps free monthly grant**. Nothing deploys
automatically — follow the exact commands and guardrails in
[`infra/deploy.md`](infra/deploy.md).

### 3. Optional — Grafana Cloud free tier (hosted dashboard)

To share the dashboard without hosting Grafana yourself, use the
[Grafana Cloud free tier](https://grafana.com/products/cloud/) (10k series,
14-day retention, no card required). Point a free **Grafana Cloud Agent** /
`remote_write` at your scheduler's `/metrics`, then import
[`dashboard/grafana/dashboards/gridshift.json`](dashboard/grafana/dashboards/gridshift.json)
and set its datasource to your hosted Prometheus.

---

## Optional: use live Australian grid data

The default demo is offline and deterministic (the synthetic model). To make the
**"live Australian grid data"** claim literally true, add a free token:

- **ElectricityMaps** — [free personal tier](https://www.electricitymaps.com/free-tier-api),
  one AU zone, carbon intensity + forecast. Set `CARBON_API_TOKEN` and
  `CARBON_REGION` (e.g. `AU-NSW`) and GridShift auto-switches to the live adapter.
- **OpenElectricity** (formerly OpenNEM) — free Australian NEM data API, a good
  alternative source to adapt behind the same `CarbonProvider` interface.

```bash
cp .env.example dashboard/.env      # then edit dashboard/.env:
#   CARBON_API_TOKEN=your_token_here
#   CARBON_REGION=AU-NSW
cd dashboard && docker compose up --build   # now serving live data
```

No token? Everything still works offline — GridShift falls back to the synthetic
provider automatically.

---

## Repository layout

| Path | What |
| --- | --- |
| [`scheduler/`](scheduler/) | Python core: carbon client, gating, CLI, Prometheus metrics, tests, Dockerfile |
| [`infra/`](infra/) | Azure Bicep (Container Apps + Log Analytics) + [`deploy.md`](infra/deploy.md) |
| [`dashboard/`](dashboard/) | Docker Compose: scheduler + Prometheus + provisioned Grafana |
| [`.github/workflows/`](.github/workflows/) | Carbon-aware deploy gate + DevSecOps scans |
| [`CLAUDE.md`](CLAUDE.md) | Architecture and contributor notes |

## Tests

```bash
cd scheduler && pip install -e ".[dev]" && pytest
```

## License

MIT.
