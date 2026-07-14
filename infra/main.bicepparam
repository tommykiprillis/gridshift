// Parameter file for main.bicep. Override values here or on the CLI with
// `--parameters key=value`. Deploy with the commands in deploy.md.
using './main.bicep'

// Public image reference — build & push your own, then set this (see deploy.md).
param image = 'ghcr.io/gridshift/scheduler:latest'

// Azure region. australiaeast is closest to the Australian grid this tool models.
param location = 'australiaeast'

// Carbon gate threshold (gCO2/kWh) baked into the running metrics server.
param carbonThreshold = 350

// Australian grid region the scheduler reports on.
param carbonRegion = 'AU-NSW'

// Cap Log Analytics ingestion (GB/day) to protect against surprise cost.
param logsDailyQuotaGb = '0.5'
