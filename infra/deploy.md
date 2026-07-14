# Deploying GridShift to Azure Container Apps

This deploys the GridShift scheduler as a serverless, scale-to-zero Container App
plus a Log Analytics workspace, using [`main.bicep`](main.bicep) and
[`main.bicepparam`](main.bicepparam).

> [!CAUTION]
> **Set up cost guardrails BEFORE you deploy anything.**
>
> 1. **Enable a spending limit.** If your subscription supports it (Free Trial,
>    Azure for Students, MSDN/Visual Studio), keep the **spending limit ON** so
>    the subscription is disabled rather than charged when the free grant is
>    exhausted. Portal → *Subscriptions* → your subscription → *Spending limit*.
>    Pay-As-You-Go subscriptions do **not** have a spending limit — use a budget
>    alert (below) and delete resources when done.
> 2. **Create a $0 budget alert.** Portal → *Cost Management + Billing* →
>    *Budgets* → *Add*: scope your subscription/resource group, amount `1`,
>    and alert thresholds at e.g. 1%, 50%, 90% forecasted, emailed to you. This
>    warns you the moment anything starts to cost money.
> 3. **Tear down when finished** (see [Clean up](#clean-up)).
>
> This stack is designed to stay inside the **Azure Container Apps free monthly
> grant** (180,000 vCPU-seconds, 360,000 GiB-seconds, 2M requests) because it
> scales to **zero** replicas when idle. Log Analytics ingestion is **capped at
> 0.5 GB/day**. Staying free is not guaranteed — the guardrails above are your
> safety net. **Nothing here deploys automatically.**

---

## Prerequisites

- [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) (`az`).
- An Azure subscription with the guardrails above in place.
- A built, pushed, **pullable** scheduler image (public image = no registry
  credentials needed). See [Build & push the image](#build--push-the-image).

```bash
az login
az account set --subscription "<YOUR_SUBSCRIPTION_ID>"

# One-time: register the required resource providers.
az provider register --namespace Microsoft.App --wait
az provider register --namespace Microsoft.OperationalInsights --wait
```

---

## Build & push the image

Any public registry works. Example with GitHub Container Registry (GHCR):

```bash
# From the repo root. Build the scheduler image.
docker build -t ghcr.io/<YOUR_GH_USER>/gridshift-scheduler:latest ./scheduler

# Log in to GHCR (needs a PAT with write:packages) and push.
echo "$GHCR_PAT" | docker login ghcr.io -u <YOUR_GH_USER> --password-stdin
docker push ghcr.io/<YOUR_GH_USER>/gridshift-scheduler:latest

# Make the package Public in your GHCR package settings so Azure can pull it
# without registry credentials.
```

Then set that image reference in [`main.bicepparam`](main.bicepparam) (the
`image` param) or pass it on the CLI with `--parameters image=...`.

---

## Deploy

```bash
# 1. Create a resource group in your chosen region.
az group create --name gridshift-rg --location australiaeast

# 2. Preview the changes first (no resources are created by what-if).
az deployment group what-if \
  --resource-group gridshift-rg \
  --template-file infra/main.bicep \
  --parameters infra/main.bicepparam

# 3. Deploy for real.
az deployment group create \
  --resource-group gridshift-rg \
  --name gridshift-deploy \
  --template-file infra/main.bicep \
  --parameters infra/main.bicepparam \
  --parameters image=ghcr.io/<YOUR_GH_USER>/gridshift-scheduler:latest
```

Override any parameter inline, e.g. a different region or threshold:

```bash
az deployment group create \
  --resource-group gridshift-rg \
  --name gridshift-deploy \
  --template-file infra/main.bicep \
  --parameters infra/main.bicepparam \
  --parameters location=australiasoutheast carbonThreshold=300 carbonRegion=AU-VIC
```

---

## Verify

```bash
# Read the app URL from the deployment outputs.
FQDN=$(az deployment group show \
  --resource-group gridshift-rg \
  --name gridshift-deploy \
  --query properties.outputs.appFqdn.value -o tsv)

curl "https://$FQDN/healthz"
curl "https://$FQDN/metrics" | grep '^gridshift_'
```

The first request wakes the app from zero (a brief cold start); subsequent
scrapes are served from the running replica until it scales back to zero.

---

## Update the running app (what the CD pipeline does)

The carbon-aware deploy workflow runs the equivalent of:

```bash
az containerapp update \
  --name gridshift-scheduler \
  --resource-group gridshift-rg \
  --image ghcr.io/<YOUR_GH_USER>/gridshift-scheduler:<new-tag>
```

---

## Clean up

Delete everything to guarantee no further cost:

```bash
az group delete --name gridshift-rg --yes --no-wait
```
