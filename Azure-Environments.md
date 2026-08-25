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
**`demi-cosmos-test` is the ONLY copy of the extracted corpus, and the net is thinner than
"periodic backups" suggests: Periodic, `backupIntervalInMinutes` 240, retention 8 HOURS, Geo — two
restore points.** It is NOT `Continuous7Days`; that reading came from `demi-cosmos-dev`, which no
longer exists. A readable second copy of the text does sit in the `demi-search-test` `chunks` index
(`content` is `retrievable: true, stored: true`, 3.80 GB), but **that restore path has never been
tested**. Re-extraction means ~200 GB of PDFs back through the off-platform GPU box, and ~1,496
documents already 404 in the object store. Treat any destructive operation on `chunks` as one-way.
Full migration + teardown record: [Eagle Search
Archive](https://github.com/bcgov/eagle-dev-guides/wiki/Eagle-Search-Archive) in the eagle-dev-guides
wiki — `docs/azure-test-migration.md` was deleted from the (now archived) eagle-search repo.

## Bicep

```
azure/
├── main.bicep               # root orchestrator
├── main.bicepparam          # dev/sandbox params
├── main.test.bicepparam     # staging (test) params — the live environment
└── modules/
    ├── api-web-app.bicep         # demi-api-<env> + demi-plan-<env> (B1)
    ├── static-site.bicep         # demiweb<env><hash> storage account, $web origin for the frontend
    ├── key-vault.bicep           # unreferenced; never deployed, secrets are app settings
    ├── cosmos-nosql.bicep        # demi-cosmos-<env> + private endpoint
    ├── ai-search.bicep           # demi-search-<env> + private endpoint
    ├── document-storage.bicep    # Azure Blob, Phase 3b — written, not deployed
    ├── identity.bicep            # user-assigned managed identity
    ├── vnet.bicep                # never deployed; the real subnet is the platform vWAN spoke
    └── cost-budget.bicep         # demi-budget-dev
```

**Note (2026-08-23):** the tree above omits four modules that also exist —
`audit-logs.bicep`, `extractor.bicep`, `foundry.bicep` and `observability.bicep`. `main.bicep`
wires `observability`, `auditLogs` and `foundry`.

**Rewritten 2026-08-04 to describe what exists.** It previously deployed a VNet, a Key Vault and a
Static Web App — none of which are in the resource group — and instantiated none of the modules that
build the current architecture. It now wires `identity`, `cosmos-nosql`, `ai-search`, `api-web-app`,
`static-site` and `cost-budget`; `document-storage` sits behind `deployDocumentStorage`, which
defaults false because Phase 3b is not deployed. `vnet` and `key-vault` are left in the tree
unreferenced.

**The frontend stopped being an App Service on 2026-08-14.** `demi-frontend-<env>` (a Linux B1
worker running `npx pm2 serve --spa`) and its dedicated plan `demi-frontend-plan-<env>` were
deleted, along with `frontend-web-app.bicep` and the never-used `static-web-app.bicep`. The bundle
is now blobs in the `$web` container of a storage account, published through a shared **Azure Front
Door Standard** profile, `eagle-edge-<env>` — the CloudFront→S3 pattern. Two things follow and both
bite:

- **The profile lives in `eagle-search`, not here.** This template owns only the origin. Its
  `frontendStaticSiteHostName` output is what eagle-search's `demiFrontendWebHostName` parameter
  wants, and that is what creates DEMI's route.
- **Azure Static Web Apps was not an option and is not one now.** `Microsoft.Web/staticSites` has
  no region in common with the enforced `Resource-Locations` deny on `bcgov-managed-lz-live`
  (CanadaCentral / CanadaEast / global only). Separately, an SWA *linked backend* locks the linked
  App Service to SWA-proxied traffic with a 45 s request cap, which is the opposite of what
  `demi-api` needs. Any doc calling `demi-frontend-*` a Static Web App is wrong and always was.

Verified with `az deployment group what-if` against the live group: **zero creates, zero deletes** —
every live resource is matched. Residual property diffs are read-only fields and ARM defaults.

The rewrite surfaced drift the modules had carried for months: `api-web-app` declared a
`SystemAssigned` identity while the live app has always run as the user-assigned `demi-identity-dev`;
its plan was `Y1`/Dynamic against a live `B1`; fifteen app settings existed only on the live app,
including `AZURE_CLIENT_ID`, `COSMOS_ENDPOINT` and `WEBSITE_VNET_ROUTE_ALL`; and the identity's
Search Index Data Contributor role was a hand-made assignment nothing in git described.

`main.bicep` HAS been deployed to `c4b0a8-test-rg` — the most recent successful RG deployment is
`infra-62bed6e-035331`, Succeeded 2026-08-23T03:58Z (full module chain: cosmos, ai-search,
api-web-app, foundry, observability, audit-logs, static-site).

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

**The App Service line covered two B1 plans when it was measured, and covers one now.**
`demi-frontend-plan-<env>` went with the frontend App Service on 2026-08-14. What replaces it is
LRS blob storage (fractions of a cent for a ~10 MB bundle) plus the Front Door Standard profile,
whose base charge is **per profile** — which is why eagle-search deploys exactly one and both
frontends are endpoints on it. Not re-measured yet; expect the App Service line to roughly halve
and a new Front Door line to appear.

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

`scripts/deploy-azure.sh [all|api|frontend]`. Measured 2026-08-05; the frontend half was replaced
2026-08-14 and everything below about zipdeploy now applies to the **API only**.

**The frontend path is `az storage blob upload-batch` into `$web`** — no zip, no Kudu, no
deployment record to poll, and a blob PUT is live when it returns. `FRONTEND_STORAGE_ACCOUNT` has
no default (the account name carries a `uniqueString` suffix) and the script aborts without it.
Three things moved with it:

- **Cache-Control is stamped per blob at upload time**, because `$web` cannot add a response header
  and the old Node server set it per request. Pass 1 uploads everything `no-store`, pass 2
  re-uploads content-hashed extensions `immutable`, pass 3 puts `env.js` back to `no-store` — it is
  the one unhashed `.js` in the bundle and a stale copy points the browser at the wrong API and
  realm.
- **The security headers moved to the Front Door rule set** (HSTS, CSP, X-Content-Type-Options,
  X-Frame-Options, Referrer-Policy, Permissions-Policy). DEMI has never shipped a CSP, so its one
  goes out as `Content-Security-Policy-Report-Only` first; flip it to enforcing once the console is
  clean.
- **Pruning is gone and that is deliberate.** Blob upload does not merge into the previous deploy
  the way zipdeploy did, so a superseded `main-<hash>.js` is inert rather than a symptom. It costs
  fractions of a cent of LRS and is linked from nothing.

**Two manual steps no template can do.** Static website hosting is a blob data-plane setting with
no ARM property, so run
`az storage blob service-properties update --account-name <acct> --auth-mode login --static-website
--index-document index.html --404-document index.html` once per account — forget it and every blob
uploads fine while the site 404s. And the AFD endpoint hostname is `<name>-<hash>.z01.azurefd.net`
with **the hash assigned at deploy time**, so `frontendHostName` (which becomes the API's
`CORS_ORIGIN`) is filled in from eagle-search's `edgeEndpointHostNames` output *after* the first
Front Door deploy and the template redeployed. Empty means the API allows no browser origin at all.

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

API deploys **merge** into `wwwroot`; nothing is ever removed, so the API accumulated a copy of the
repository and `scripts/package-api.py` now excludes everything non-runtime. (The frontend hit the
same trap harder — 19 hashed bundles where `index.html` referenced 3 — which is why the script used
to prune. That whole mechanism went with the App Service.)

> `src/scripts/` is **runtime** — `src/controllers/db.js` and `wildfire.js` require it. Root
> `scripts/` is deploy tooling and is excluded. `test/scripts/package-api.test.js` pins both halves;
> conflating them breaks the admin sync endpoints with an ENOENT only visible in Azure.

Verify with `scripts/validate-deploy.sh` (read-only). It needs
`FRONTEND_URL=https://<afd-endpoint>` now — there is no hostname it can compose — and that URL must
be the **Front Door** one, not `$web`: the headers it checks are added by the AFD rule set, so
pointing it at the origin fails every one of them, which is exactly the difference it exists to
catch. Give it `FRONTEND_STORAGE_ACCOUNT` too and it also proves static website hosting was
switched on. Its discriminator is
`/api/search/summary`: **404** on any build predating the summariser, **401** once it exists.
`/api/config` returning 200 proves nothing — the old build answers it too.

## Tagging

The platform auto-applies `account_coding`, `billing_group` and `ministry_name` from subscription
tags. Additional tags are additive and only tag usage from the moment they are applied, never
retroactively.

## See also

- [[Environment-Reality-and-Operational-Gotchas]] — what is deployed, and how to deploy to it
- [[BC-Gov-Azure-Landing-Zone]] — platform constraints, private DNS, AI Services Hub
