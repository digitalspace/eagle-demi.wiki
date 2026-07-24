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
│       ├── function-app.bicep   # Azure Functions (Node.js API)
│       ├── cosmos-mongo.bicep   # Cosmos DB (MongoDB API)
│       ├── container-apps.bicep # Azure Container Apps (Typesense Search)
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
    ├──▶ 1. Azure Static Web Apps (Angular Frontend)
    │         │
    │         └──▶ 2. Azure Functions (Node.js REST API)
    │                   │
    │                   ├──▶ 3. Azure Cosmos DB for MongoDB (Project/Doc Metadata)
    │                   ├──▶ 4. Azure Container Apps (Typesense Search Engine)
    │                   │
    │                   └──────────────────────────────────────────┐
    │                                                              │ (HTTPS S3 API)
                                                                   ▼
                                                       5. OpenShift MinIO (Document Storage)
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

## 6. Local-to-Azure App Service Deployment Procedure (Direct Zip Workflow)

### Rationale: Why Deploy Directly From Local CLI?

1. **Pending GitHub Runner Tokens**: Automated GitHub Actions workflows are currently pending access tokens and service principal secrets for the GitHub runner environment. Direct deployment from the local CLI serves as the active deployment mechanism.
2. **Rapid Iteration Cycle**: Code updates, performance tuning, and spatial index fixes deploy directly to Azure in ~1–2 minutes without waiting for external pipeline queues.
3. **Explicit Dependency Control**: Native Node C++ bindings or `node_modules` production trees are compiled and bundled directly locally prior to zip upload, avoiding remote build timeouts on Azure App Service.

### Target Resources

| Service | Target App Service | Resource Group | Runtime Stack |
|---|---|---|---|
| **Backend API** | `demi-api-dev` | `c4b0a8-dev-rg` | Node 20 LTS (Express API) |
| **Frontend App** | `demi-frontend-dev` | `c4b0a8-dev-rg` | Node 20 LTS (Angular 19 SPA) |

---

### Step-by-Step Deployment Commands

#### A. Deploying Backend API (`demi-api-dev`)

```bash
# 1. Package backend source code and production dependencies
python3 -c "
import zipfile, os
exclude_dirs = {'.git', 'frontend', '.angular', 'dist', 'coverage'}
with zipfile.ZipFile('/tmp/api-deploy.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for root, dirs, files in os.walk('/root/repos/eagle-demi'):
        dirs[:] = [d for d in dirs if d not in exclude_dirs]
        for file in files:
            if file.endswith('.zip') or file.endswith('.tar.gz'): continue
            full_path = os.path.join(root, file)
            rel_path = os.path.relpath(full_path, '/root/repos/eagle-demi')
            z.write(full_path, rel_path)
"

# 2. Deploy zip package to Azure App Service
az webapp deployment source config-zip \
  --resource-group c4b0a8-dev-rg \
  --name demi-api-dev \
  --src /tmp/api-deploy.zip
```

#### B. Deploying Frontend SPA (`demi-frontend-dev`)

```bash
# 1. Build optimized Angular production bundle
cd /root/repos/eagle-demi
yarn --cwd frontend build

# 2. Package dist directory
python3 -c "
import zipfile, os
with zipfile.ZipFile('/tmp/frontend-deploy.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for root, dirs, files in os.walk('/root/repos/eagle-demi/frontend/dist'):
        for file in files:
            full_path = os.path.join(root, file)
            rel_path = os.path.relpath(full_path, '/root/repos/eagle-demi/frontend/dist')
            z.write(full_path, rel_path)
"

# 3. Deploy zip package to Azure App Service
az webapp deployment source config-zip \
  --resource-group c4b0a8-dev-rg \
  --name demi-frontend-dev \
  --src /tmp/frontend-deploy.zip
```

#### C. Verification

```bash
# Verify API Config Endpoint
curl -s -i "https://demi-api-dev.azurewebsites.net/api/config"

# Verify Frontend Endpoint
curl -s -i "https://demi-frontend-dev.azurewebsites.net/map"
```
