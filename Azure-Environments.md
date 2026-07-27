# Azure Environments, Architecture & Deployment Guide

This document details the Azure subscription setup, dual-deployment strategy (Azure + OpenShift), resource tagging policy, and Infrastructure-as-Code (Bicep) guidelines for **DEMI** (`c4b0a8: EPIC.AI`).

---

## 1. Account & Subscription Details

- **Account User**: `Daniel.T.Truong@gov.bc.ca`
- **Tenant Name**: `Government of BC` (`bcgov.onmicrosoft.com`)
- **Tenant ID**: `6fdb5200-3d0d-4a8a-b036-d3685e359adc`

### Subscriptions

| Environment | Subscription Name | Subscription ID | Role |
|---|---|---|---|
| **dev** | `c4b0a8-dev - EPIC.AI` | `d2f8d048-2af3-44fd-81cc-858c040001f2` | Owner |
| **test** | `c4b0a8-test - EPIC.AI` | `7897ceb1-9a86-4639-87d7-7f9ff67142b3` | Owner |
| **tools** | `c4b0a8-tools - EPIC.AI` | `82efd4f0-7548-4fe6-8741-9e6c3297092f` | Owner |
| **prod** | `c4b0a8-prod - EPIC.AI` | `be5924ac-1083-4a1b-be92-7b444882cfd9` | Owner |

---

## 2. Dual-Deployment Strategy (OpenShift & Azure)

To enable side-by-side performance, cost, and operational comparison during early development, DEMI supports dual deployment targets with strict isolation:

- **OpenShift Deployment Assets**: Contained within `helm/` directory and `.github/workflows/deploy-to-*.yaml`.
- **Azure Deployment Assets**: Contained within `azure/` directory (Bicep IaC) and `.github/workflows/azure-deploy-*.yaml`.

```
eagle-demi/
├── helm/                        # OPENSHIFT: Helm charts & templates
│   ├── templates/
│   └── values.yaml
│
├── azure/                       # AZURE: Bicep Infrastructure-as-Code
│   ├── main.bicep               # Root Bicep orchestrator
│   ├── main.bicepparam          # Parameters (Dev/Test settings)
│   └── modules/
│       ├── static-web-app.bicep # Azure Static Web App (Frontend)
│       ├── api-web-app.bicep    # Azure App Service / Web App (Node.js REST API)
│       ├── cosmos-db.bicep      # Cosmos DB (MongoDB API v7.0, PublicNetworkAccess: Disabled)
│       ├── container-apps.bicep # Azure Container Apps (Typesense Search - Internal VNet, 1 vCPU / 2.0Gi RAM)
│       └── cost-budget.bicep    # Budget alert module ($50/mo limit)
│
└── .github/workflows/
    ├── deploy-to-dev.yaml       # OPENSHIFT: Dev deployment
    └── azure-deploy-dev.yaml    # AZURE: Dev deployment
```

---

## 3. Azure Target Architecture

```
User Browser
    │
    ├──▶ 1. Azure Static Web Apps (Angular Frontend - Free Tier CDN)
    │         │
    │         └──▶ 2. Azure App Service / Web App (Node.js REST API)
    │                   │
    │                   ├──▶ 3. Azure Cosmos DB for MongoDB (Project/Doc Metadata - VNet Private)
    │                   ├──▶ 4. Azure Container Apps (Typesense Search Engine - Internal VNet, 1.0 vCPU / 2.0Gi RAM)
    │                   │
    │                   └──────────────────────────────────────────┐
    │                                                              │ (HTTPS S3 API)
    │                                                              ▼
    └──────────────────────────────────────────────────▶ 5. OpenShift MinIO (Document Storage)
```

---

## 4. Mandatory Cost Tagging Policy

To track and audit Azure expenses accurately, **ALL** Azure resources deployed via Bicep must specify the following tags:

```bicep
param defaultTags object = {
  Project: 'DEMI'
  Application: 'eagle-demi'
  Environment: envName // 'dev' | 'test' | 'prod'
  ManagedBy: 'Bicep'
  CostCenter: 'c4b0a8'
}
```

### Cost Management & Budget Alerts
A budget alert module (`azure/modules/cost-budget.bicep`) configures `Microsoft.Consumption/budgets` on the resource group (`c4b0a8-dev-rg`) to send automated email alerts when monthly spend reaches **80%** and **100%** of the target budget (default: **$50/month**).

---

## 5. Connecting & Azure CLI Commands

### 1. Check Login & Switch Subscription
```bash
az account show

# Switch to dev subscription
az account set --subscription "d2f8d048-2af3-44fd-81cc-858c040001f2"
```

### 2. Login Troubleshooting (BC Gov VPN / Conditional Access)
If signing in from CLI outside a managed device:
- Use device code authentication: `az login --use-device-code`
- Must complete sign-in from a **BC Gov Managed Device** connected to **BC Gov VPN (GlobalProtect)** to satisfy Entra ID Conditional Access policies.
- Alternatively, run commands via **Azure Cloud Shell** at `portal.azure.com`.

### 3. Local Bicep Build Validation
```bash
az bicep build --file azure/main.bicep
```

---

## 6. Deployment Procedure & CI/CD Pipeline

### A. Target Azure Resources

| Service | Azure Resource Type | Resource Name | Hosting Model |
|---|---|---|---|
| **Frontend App** | `Microsoft.Web/staticSites` | `demi-frontend-dev` | Azure Static Web App (Free Tier CDN) |
| **Backend API** | `Microsoft.Web/sites` | `demi-api-dev` | Azure Functions (Node 20 Y1 Serverless) |
| **Search Engine** | `Microsoft.App/containerApps` | `demi-typesense-dev` | Azure Container Apps (Typesense 27.1) |
| **Database** | `Microsoft.DocumentDB/databaseAccounts` | `demi-cosmos-dev` | Cosmos DB MongoDB (Serverless) |

---

### B. Automated GitHub Actions Workflow (`.github/workflows/azure-deploy-dev.yaml`)

The GitHub Actions workflow automates infrastructure provisioning and app deployment:

1. **OIDC Passwordless Authentication**:
   - Uses `id-token: write` permission to exchange GitHub OIDC token for Azure access via `azure/login@v2`.
   - Requires repo secrets: `AZURE_CLIENT_ID` and `AZURE_TENANT_ID`.

2. **Automated Steps**:
   - `deploy-infra`: Runs `az bicep build` validation and provisions Bicep IaC stack (`azure/main.bicep`).
   - `deploy-frontend`: Builds Angular production bundle and deploys to Azure Static Web App via `Azure/static-web-apps-deploy@v1`.
   - `deploy-api`: Installs dependencies and deploys API package to Azure Functions via `Azure/functions-action@v1`.

---

### C. Unified CLI Deployment Script (`scripts/deploy-azure.sh`)

To deploy directly from terminal or local development environments:

```bash
# Deploy both Frontend and API
./scripts/deploy-azure.sh all dev

# Deploy Frontend static bundle to Azure Static Web App only
./scripts/deploy-azure.sh frontend dev

# Deploy API package to Azure Functions only
./scripts/deploy-azure.sh api dev
```

