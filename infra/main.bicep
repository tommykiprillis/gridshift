// GridShift infrastructure — Azure Container Apps (Consumption / serverless).
//
// Provisions:
//   * a Log Analytics workspace (capped ingestion to stay near the free tier);
//   * a Container Apps managed environment (Consumption-only, serverless);
//   * a Container App running the GridShift scheduler image, scaled to zero
//     when idle (minReplicas 0) so it stays within the Container Apps free
//     monthly grant.
//
// This template is NEVER deployed automatically. See deploy.md for the exact
// `az deployment` commands and the required spending-limit / budget guardrails.

targetScope = 'resourceGroup'

// ---------------------------------------------------------------------------
// Parameters
// ---------------------------------------------------------------------------

@description('Container image for the GridShift scheduler. A public image (e.g. GHCR/Docker Hub public) needs no registry credentials.')
param image string = 'ghcr.io/gridshift/scheduler:latest'

@description('Azure region for all resources.')
param location string = resourceGroup().location

@description('Carbon-intensity threshold in gCO2/kWh the scheduler gates on.')
@minValue(1)
@maxValue(2000)
param carbonThreshold int = 350

@description('Australian grid region the scheduler models/queries, e.g. AU-NSW.')
param carbonRegion string = 'AU-NSW'

@description('Prefix used to derive resource names.')
@minLength(3)
@maxLength(20)
param namePrefix string = 'gridshift'

@description('Container port the scheduler serves /metrics on.')
param targetPort int = 7860

@description('Log Analytics daily ingestion cap (GB) to protect against cost. Set higher if you need more logs.')
param logsDailyQuotaGb string = '0.5'

// ---------------------------------------------------------------------------
// Derived names
// ---------------------------------------------------------------------------

var workspaceName = '${namePrefix}-logs'
var environmentName = '${namePrefix}-env'
var appName = '${namePrefix}-scheduler'

// ---------------------------------------------------------------------------
// Log Analytics workspace
// ---------------------------------------------------------------------------

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: workspaceName
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
    // Cap daily ingestion so a runaway log volume can never generate charges.
    workspaceCapping: {
      dailyQuotaGb: json(logsDailyQuotaGb)
    }
    features: {
      enableLogAccessUsingOnlyResourcePermissions: true
    }
  }
}

// ---------------------------------------------------------------------------
// Container Apps managed environment (Consumption-only => serverless)
// ---------------------------------------------------------------------------

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: environmentName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logAnalytics.properties.customerId
        sharedKey: logAnalytics.listKeys().primarySharedKey
      }
    }
    // No `workloadProfiles` block => Consumption-only environment.
  }
}

// ---------------------------------------------------------------------------
// Container App (scale-to-zero)
// ---------------------------------------------------------------------------

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: appName
  location: location
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: targetPort
        transport: 'auto'
        allowInsecure: false
        traffic: [
          {
            latestRevision: true
            weight: 100
          }
        ]
      }
    }
    template: {
      containers: [
        {
          name: 'scheduler'
          image: image
          // Smallest Consumption size — keeps well within the free grant.
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          // Run the metrics server; threshold is passed through as a CLI flag.
          args: [
            'serve'
            '--host'
            '0.0.0.0'
            '--port'
            string(targetPort)
            '--synthetic'
            '--threshold'
            string(carbonThreshold)
          ]
          env: [
            {
              name: 'CARBON_REGION'
              value: carbonRegion
            }
            {
              name: 'GRIDSHIFT_THRESHOLD'
              value: string(carbonThreshold)
            }
          ]
          probes: [
            {
              type: 'Liveness'
              httpGet: {
                path: '/healthz'
                port: targetPort
              }
              initialDelaySeconds: 5
              periodSeconds: 30
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/healthz'
                port: targetPort
              }
              initialDelaySeconds: 3
              periodSeconds: 15
            }
          ]
        }
      ]
      scale: {
        // Scale-to-zero: no billable compute while there is no traffic.
        minReplicas: 0
        maxReplicas: 1
        rules: [
          {
            name: 'http-scaler'
            http: {
              metadata: {
                concurrentRequests: '50'
              }
            }
          }
        ]
      }
    }
  }
}

// ---------------------------------------------------------------------------
// Outputs
// ---------------------------------------------------------------------------

output appFqdn string = app.properties.configuration.ingress.fqdn
output appUrl string = 'https://${app.properties.configuration.ingress.fqdn}'
output metricsUrl string = 'https://${app.properties.configuration.ingress.fqdn}/metrics'
output healthUrl string = 'https://${app.properties.configuration.ingress.fqdn}/healthz'
output environmentId string = environment.id
output logAnalyticsWorkspaceId string = logAnalytics.id
