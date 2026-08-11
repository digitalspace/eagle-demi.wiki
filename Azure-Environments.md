# Azure environments

Subscriptions, infrastructure-as-code layout, and what DEMI costs. License plate `c4b0a8: EPIC.AI`.

For what is actually deployed and the traps around it, see
[[Environment-Reality-and-Operational-Gotchas]].

## Subscriptions

- Tenant: `Government of BC` (`bcgov.onmicrosoft.com`), `6fdb5200-3d0d-4a8a-b036-d3685e359adc`

| Environment | Subscription | ID | Role |
|---|---|---|---|
| dev | `c4b0a8-dev - EPIC.AI` | `d2f8d048-2af3-44fd-81cc-858c040001f2` | Owner |
| test | `c4b0a8-test - EPIC.AI` | `7897ceb1-9a86-4639-87d7-7f9ff67142b3` | Owner |
| tools | `c4b0a8-tools - EPIC.AI` | `82efd4f0-7548-4fe6-8741-9e6c3297092f` | Owner |
| prod | `c4b0a8-prod - EPIC.AI` | `be5924ac-1083-4a1b-be92-7b444882cfd9` | Owner |

**Env model (2026-08-11): test = staging, dev = empty sandbox, prod = later from a tag.**
Test holds the full DEMI estate (`demi-*-test` in `c4b0a8-test-rg`) plus the eagle-search stack.
Dev's estate was torn down 2026-08-11 after the migration gates passed — `c4b0a8-dev-rg` holds one
platform action group and nothing else; redeploy `azure/main.bicepparam` when a sandbox is needed.
`demi-cosmos-test` is the ONLY copy of the extracted corpus (Azure periodic backups are the net).
Full migration + teardown record: `docs/azure-test-migration.md` in the eagle-search repo.

## Bicep

```
azure/
├── main.bicep               # root orchestrator
├── main.bicepparam          # dev/sandbox params
├── main.test.bicepparam     # staging (test) params — the live environment
└── modules/
    ├── api-web-app.bicep         # demi-api-<env> + demi-plan-<env> (B1)
    ├── frontend-web-app.bicep    # demi-frontend-<env> + demi-frontend-plan-<env> (B1)
    ├── static-web-app.bicep      # unreferenced; the frontend is an App Service, not a SWA
    ├── key-vault.bicep           # unreferenced; never deployed, secrets are app settings
    ├── cosmos-nosql.bicep        # demi-cosmos-<env> + private endpoint
    ├── ai-search.bicep           # demi-search-<env> + private endpoint
    ├── document-storage.bicep    # Azure Blob, Phase 3b — written, not deployed
    ├── identity.bicep            # user-assigned managed identity
    ├── vnet.bicep                # never deployed; the real subnet is the platform vWAN spoke
    └── cost-budget.bicep         # demi-budget-dev
```

**Rewritten 2026-08-04 to describe what exists.** It previously deployed a VNet, a Key Vault and a
Static Web App — none of which are in the resource group — and instantiated none of the modules that
build the current architecture. It now wires `identity`, `cosmos-nosql`, `ai-search`, `api-web-app`,
`frontend-web-app` and `cost-budget`; `document-storage` sits behind `deployDocumentStorage`, which
defaults false because Phase 3b is not deployed. `vnet`, `key-vault` and `static-web-app` are left in
the tree unreferenced.

Verified with `az deployment group what-if` against the live group: **zero creates, zero deletes** —
every live resource is matched. Residual property diffs are read-only fields and ARM defaults.

The rewrite surfaced drift the modules had carried for months: `api-web-app` declared a
`SystemAssigned` identity while the live app has always run as the user-assigned `demi-identity-dev`;
its plan was `Y1`/Dynamic against a live `B1`; fifteen app settings existed only on the live app,
including `AZURE_CLIENT_ID`, `COSMOS_ENDPOINT` and `WEBSITE_VNET_ROUTE_ALL`; and the identity's
Search Index Data Contributor role was a hand-made assignment nothing in git described.

It has still **never been deployed**, and doing so for the first time is its own decision — it needs
a credential that does not exist, and it is not how live app settings change.

Containers cannot be created by the app's managed identity — container creation is control-plane, and
the data-plane token gets `403 ... cannot be authorized by AAD token in data plane`. Containers come
from ARM or Bicep only.

## Cost

`demi-budget-dev` is 100 CAD/month. Actual spend is roughly double that.

First post-Typesense reading, month-to-date over 2026-08-01 to 08-04: 26.08 CAD, or about 6.5 CAD/day,
which annualises to roughly 200 CAD/month. (The budget API's own `currentSpend` said 24.56 — same
story, it lags.)

| Service | MTD (CAD) | ~/month | Note |
|---|---|---|---|
| Azure Cognitive Search | 9.55 | ~74 | Basic, fixed whether queried or idle |
| Microsoft Defender for Cloud | 6.29 | ~48 | Second-largest line, and was not recorded anywhere |
| Azure Cosmos DB | 4.67 | ~36 | Serverless RU + storage on ~1.13M chunks |
| Virtual Network | 3.80 | ~29 | Three private endpoints during this window; two since |
| Azure App Service | 1.70 | ~13 | B1 Basic |
| Storage | 0.07 | ~0.5 | |

The table is a measurement of that specific window and is left as measured. Two notes on how to read
it:

**Defender for Cloud is about 24% of the bill and nobody had counted it.** Fourteen plans sit on
Standard (`VirtualMachines`, `SqlServers`, `AppServices`, `StorageAccounts`,
`SqlServerVirtualMachines`, `KeyVaults`, `Arm`, `OpenSourceRelationalDatabases`, `CosmosDbs`,
`Containers`, `CloudPosture`, `AI`, `Discovery`, `FoundationalCspm`) on a dev subscription holding one
App Service, one Cosmos account and one storage account. Do not turn these off. This is a BC Gov
landing zone and Defender tiers are almost certainly set by platform or security policy rather than by
this team. Ask the platform team before touching anything, and treat it as a question rather than a
saving to take.

**The Virtual Network line was never a single ~$7/month private endpoint**, which this project
believed for a while. During the measured window `c4b0a8-dev-rg` held three endpoints —
`demi-mongo-pe`, `pe-cosmos-nosql-dev` and `pe-demi-search-dev` — and the ~29 CAD was split across
them. Since 2026-08-04 there are two; the teardown realised roughly a third of the line, about
10 CAD/month. The remaining two are load-bearing, so this does not shrink further.

AI Search Basic is the only controllable line, and dropping it means losing fuzzy search — see
[[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]] for what the cheaper option actually delivers.

### Reading the cost

Use Cost Management directly:

```
az rest --method post \
  ".../providers/Microsoft.CostManagement/query?api-version=2023-03-01"
```

grouping on `ServiceName`. `az consumption usage list` does not work here — it returns `pretaxCost` as
the literal string `"None"` on this subscription.

## Deploying

`scripts/deploy-azure.sh [all|api|frontend]`. Measured 2026-08-05.

The API path is `POST /api/zipdeploy?isAsync=true` with an AAD bearer, then a poll of
`/api/deployments/latest` until the record reaches a terminal state — **4 = SUCCESS, 3 = FAILED**.
A healthy deploy takes about thirty seconds and the upload returns `202` in under two.

Three traps, each of which cost real time on 2026-08-05:

- **The CLI's exit code is not the deployment's outcome.** `az … deployment source config-zip`
  returns success on upload. A killed client once left the record at `status: 1` while the files had
  *already* extracted, so Azure listed an **older** deployment as active while `wwwroot` held the new
  code. That mismatch reverts the app on the next container recycle. Poll the record; it is the only
  authority. A `504` on the upload is normal here and is *not* failure.
- **Never `POST /api/publish` (OneDeploy).** It forces an Oryx remote build that runs `yarn install`
  on the server, and this app's VNet has no route to the package registry —
  `ESOCKETTIMEDOUT` on `@azure/cosmos`. It ignores **both** `SCM_DO_BUILD_DURING_DEPLOYMENT=false`
  and `ENABLE_ORYX_BUILD=false`, which are already set. Its `clean=true` is silently dropped
  (`CleanOutputPath False`) — the only reason that failure did not wipe `wwwroot`.
- **A stalled deploy leaves a lock.** `/home/site/locks/deployment/info.lock` rejects new uploads
  with `409`. It carries a ~40-minute TTL and self-expires; `az functionapp stop/start` does **not**
  clear it, because the app restart does not recycle the SCM site.

Deploys **merge** into `wwwroot`; nothing is ever removed. So the frontend accumulated 19 hashed
bundles where `index.html` referenced 3, and the API accumulated a copy of the repository. The
script now prunes unreferenced frontend bundles after each upload, and `scripts/package-api.py`
excludes everything non-runtime.

> `src/scripts/` is **runtime** — `src/controllers/db.js` and `wildfire.js` require it. Root
> `scripts/` is deploy tooling and is excluded. `test/scripts/package-api.test.js` pins both halves;
> conflating them breaks the admin sync endpoints with an ENOENT only visible in Azure.

Verify with `scripts/validate-deploy.sh` (read-only, 25 checks). Its discriminator is
`/api/search/summary`: **404** on any build predating the summariser, **401** once it exists.
`/api/config` returning 200 proves nothing — the old build answers it too.

## Tagging

The platform auto-applies `account_coding`, `billing_group` and `ministry_name` from subscription
tags. Additional tags are additive and only tag usage from the moment they are applied, never
retroactively.

## See also

- [[Environment-Reality-and-Operational-Gotchas]] — what is deployed, and how to deploy to it
- [[BC-Gov-Azure-Landing-Zone]] — platform constraints, private DNS, AI Services Hub
