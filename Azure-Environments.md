# Azure environments

Subscriptions, infrastructure-as-code layout, and what DEMI costs. License plate `c4b0a8: EPIC.AI`.

What is deployed and how it behaves is [[Environment-Reality-and-Operational-Gotchas]]; deploying
to it is [[Operating-DEMI-in-Azure]]; devbox and data-plane reads are [[Operating-DEMI-Data-Plane]].

## Subscriptions

- Tenant: `Government of BC` (`bcgov.onmicrosoft.com`), `6fdb5200-3d0d-4a8a-b036-d3685e359adc`

| Environment | Subscription | ID | Role |
|---|---|---|---|
| dev | `c4b0a8-dev - EPIC.AI` | `d2f8d048-2af3-44fd-81cc-858c040001f2` | Owner |
| test | `c4b0a8-test - EPIC.AI` | `7897ceb1-9a86-4639-87d7-7f9ff67142b3` | Owner |
| tools | `c4b0a8-tools - EPIC.AI` | `82efd4f0-7548-4fe6-8741-9e6c3297092f` | Owner |
| prod | `c4b0a8-prod - EPIC.AI` | `be5924ac-1083-4a1b-be92-7b444882cfd9` | Owner |

**Env model: test = staging, dev = empty sandbox, prod = the full DEMI backend.**
Test holds the full DEMI estate (`demi-*-test` in `c4b0a8-test-rg`) alongside eagle-notify and
eagle-public's storage and edge. `c4b0a8-dev-rg` holds one platform action group and nothing else;
redeploy `azure/main.bicepparam` when a sandbox is needed.

**`demi-cosmos-test` is the only copy of the extracted corpus.** Its backup is Periodic, with
`backupIntervalInMinutes` 240, retention 8 hours and Geo redundancy, which gives two restore points.

The `demi-search-test` `chunks` index holds a second readable copy of the text (`content` is
`retrievable: true, stored: true`), but that restore path has never been exercised. Re-extraction
means sending the whole PDF corpus back through the extraction job, and a known set of
documents already 404s in the object store. Treat any destructive operation on `chunks` as one-way.

The retired eagle-search service is recorded on
[Eagle Search Archive](https://github.com/bcgov/eagle-dev-guides/wiki/Eagle-Search-Archive) in the
eagle-dev-guides wiki.

### Prod estate

`rg-demi-prod` in `c4b0a8-prod` holds the full DEMI backend. The React demo frontend is
test-only. `eagle-public` reaches DEMI through `demi-apim-prod`.

| Resource | Name | Note |
|---|---|---|
| Database | `demi-cosmos-prod` | Cosmos DB for NoSQL, serverless, keyless (`disableLocalAuth`), `publicNetworkAccess: Disabled`. Database `demi`; containers `projects`, `documents`, `chunks`, `apikeys`, `boundaries`, `config` — no `wildfires`, `mines`, `regulatoryRecords`, `userdata`, `appLogins`, `accessRequests` or `serviceInventory` (test only) |
| API | `demi-api-fc-prod` | Flex Consumption (FC1), `kind: functionapp,linux`, functions `api`, `apiRoot`, `reconcileEagle`. VNet-integrated via `snet-demi-func-fc1-prod`. `ENVIRONMENT=prod`, Keycloak `https://loginproxy.gov.bc.ca/auth` realm `eao-epic` client `eagle-admin-console`. Timer `reconcileEagle` runs on `RECONCILE_SCHEDULE` (`0 0 10 * * *`), prod only |
| API gateway | `demi-apim-prod` | API Management Consumption, gateway `https://demi-apim-prod.azure-api.net`, fronts `demi-api-fc-prod`; see [[API-Gateway]] |
| Key Vault | `demi-kv-prod` | Source of truth for the API's secrets; see [[Secret-Sync]]. Purge protection cannot be turned off, so a deleted vault keeps its name for the 90-day retention window |
| Search | `demi-search-prod` | AI Search Basic, one replica, one partition, keyless, `publicNetworkAccess: Disabled` |
| Identity | `demi-identity-prod` | UAMI; holds Search Index Data Contributor on `demi-search-prod`, Log Analytics Reader on `demi-audit-prod` and `demi-logs-prod`, Cost Management Reader on `rg-demi-prod`, and its client id is the API's `AZURE_CLIENT_ID`. Same grants on `demi-identity-test`, scoped to `c4b0a8-test-rg` |
| Private endpoints | `eagle-backup-pe-prod`, `pe-cosmos-nosql-prod`, `pe-demi-kv-prod`, `pe-demi-search-prod` | All in `c4b0a8-prod-cond-ext-pe-subnet` |
| Logging | `demi-logs-prod`, `demi-insights-prod`, `demi-audit-prod`, `demi-audit-dcr-prod` | Log Analytics, App Insights, audit workspace and its data collection rule |
| Alerts / budget | `demi-alerts-prod`, `demi-budget-prod`, `evgt-demi-kv-prod` | Action group and monthly budget. Alerts `demi-reconcile-drift-prod`, `demi-cosmos-ru-prod`, `demi-chunk-ingest-failures-prod` and webtest `demi-search-availability-prod` fire into the group. The Event Grid system topic on `demi-kv-prod` raises a Sev2 alert into the same group 30 days before a secret expires (`SecretNearExpiry`) |
| Storage | `demistgproduvtikwlcqtpga` | The Flex app's own storage account. No `$web` |

Access to the private data planes goes through a devbox VM ([[Operating-DEMI-Data-Plane]]); prod's is `demi-devbox-prod` (subnet `snet-servers`, Bastion
`bastion-prod`). `rg-eagle-search-prod` holds only `eagle-search-identity-prod`. The vault's secrets
are in [[Secret-Sync]].

`demi-cosmos-prod`'s `projects`, `documents` and `chunks` containers are a copy of test's, made with
`src/scripts/copy-to-env.js` over the private endpoint `pe-demi-cosmos-prod-copy` in the test group
(test's own corpus comes from prod Eagle). `apikeys` and `boundaries` are not copied.

`demi-search-prod` is shared with eagle-search: it holds eagle-search's indexes (`eagle-chunks`,
`eagle-documents`, `eagle-projects`) beside DEMI's own `chunks`,
`projects` and `documents`. DEMI's indexers `chunks-indexer`, `documents-indexer`
and `projects-indexer` run every five minutes (`PT5M`) from datasources `demi-chunks-ds`,
`demi-documents-ds` and `demi-projects-ds`, which read `demi-cosmos-prod` over the shared private
link `demi-cosmos-prod-link`. The indexers run as `eagle-search-identity-prod`, which holds Cosmos
Data Reader, the control-plane `Cosmos DB Account Reader Role` on `demi-cosmos-prod`, and Search
Index Data Contributor on `demi-search-prod`.

## Bicep

```
azure/
├── main.bicep                 # root orchestrator
├── main.test.bicepparam       # staging (test) params
├── main.prod.bicepparam       # prod params
├── ai-search.prod.bicepparam  # params for the standalone demi-search-prod deploy
├── document-backup.<env>.bicepparam  # params for the standalone document-backup deploy
├── search/                    # committed index, indexer and datasource JSON
└── modules/                   # identity, key-vault, cosmos-nosql, cosmos-alerts, ai-search,
                               # search-existing, api-function-flex, apim, devbox, secret-sync,
                               # pdf-title-worker, availability, observability, audit-logs,
                               # cost-budget, static-site, foundry, document-storage,
                               # document-intake, document-backup
```

`main.bicep` always wires `api-function-flex` when the Flex subnet id is set. Foundation modules
need `deployFoundation`, which the infra preflight sets and the `foundation` input forces ([[Deploying-DEMI-Infrastructure]]).
Each of these deploys only when its flag is true:

| Module | Gate |
|---|---|
| `ai-search`, or `search-existing` for a shared service | `deploySearch` |
| `document-storage`, `document-intake`, `foundry`, `static-site` | `deployDocumentStorage`, `deployDocumentIntake`, `deployFoundry`, `deployStaticSite` |
| `apim` | `deployApim`, `true` in both environments |
| `devbox` | `deployDevbox`, `true` in both environments, with a devbox subnet id |
| `secret-sync` | `deploySecretSync`, `false` in prod |
| `pdf-title-worker` | `deployPdfTitleWorker` and its API-key secret in `optionalSecretNames` |

Prod deploys none of `ai-search`, `document-intake`, `foundry` or `static-site`.
Both param files turn on `document-storage`, which creates the documents account `demidocs<env>…`. The account exists on test. Prod gets it at its next infrastructure apply. Its settings are in [[Architecture]], "The documents account".
`document-backup` deploys on its own from its two param files, by hand, outside `infra.yaml`.

The frontend is not an App Service. The bundle is blobs in the `$web` container of a storage
account, published through a shared **Azure Front Door Standard** profile, `eagle-edge-<env>`. Two
facts follow:

- **The profile lives in `eagle-edge`; this template owns only the origin.** Its
  `frontendStaticSiteHostName` output feeds eagle-edge's `demiFrontendWebHostName` parameter, which
  creates DEMI's route. That value must be the static-website endpoint
  (`<account>.z9.web.core.windows.net`), the only one that serves `index.html` for a directory path.
- **Azure Static Web Apps is not an option.** `Microsoft.Web/staticSites` has no region in common
  with the enforced `Resource-Locations` deny on `bcgov-managed-lz-live` (CanadaCentral, CanadaEast,
  global only). A *linked backend* also locks the App Service to SWA-proxied traffic with a 45 s
  request cap, which `demi-api` cannot live with.

The app's managed identity cannot create containers: creation is control-plane, and the data-plane
token gets `403 ... cannot be authorized by AAD token in data plane`. Containers come from ARM or
Bicep only.

`main.prod.bicepparam` sets `deploySearch=false` with `existingSearchEndpoint` (module
`search-existing.bicep`, pointing at the shared `demi-search-prod`) and `deployEnrichment=false`, which leaves prod without the `wildfires`, `mines` and `regulatoryRecords` containers.
Deploying is in [[Deploying-DEMI-Infrastructure]].

### eagle-centre settings

The centre routes serve eagle-centre, the staff launchpad. Each setting is a Bicep parameter in
`azure/main.bicep`, passed to `api-function-flex.bicep` as an app setting. Who is admitted and how: [[Centre-Access-Model]] § Centre users.

| App setting | Bicep parameter | Test | Prod |
|---|---|---|---|
| `DEMI_CENTRE_ENABLED` | `centreEnabled` | `true` | empty (off) |
| `DEMI_CENTRE_CLIENTS` | `centreClients` | `eagle-admin-console,eagle-agent-test` | empty |
| `DEMI_CENTRE_AUDIENCES` | `centreAudiences` | `epic-centre` | empty |
| `DEMI_CENTRE_LOCAL_USERS` | `centreLocalUsers` | two Keycloak user ids | empty |
| `DEMI_CENTRE_KC_READ_CLIENT_ID` | `centreKcReadClientId` | empty | empty |
| `DEMI_CENTRE_KC_READ_CLIENT_SECRET` | `centreKcReadClientId` | empty, because the id is empty | empty |
| `DEMI_CENTRE_KC_MANAGE_CLIENT_ID` | `centreKcManageClientId` | empty | empty |
| `DEMI_CENTRE_KC_MANAGE_CLIENT_SECRET` | `centreKcManageClientId` | empty, because the id is empty | empty |
| `DEMI_CENTRE_MAIL` | `centreMail` | empty (off) | empty (off) |
| `DEMI_CENTRE_DST_EMAIL` | `centreDstEmail` | empty | empty |
| `DEMI_CENTRE_WEB_URL` | `centreWebUrl` | the eagle-centre test host on Front Door | empty |
| `DEMI_CENTRE_SUBMIT_API_URL` | `centreSubmitApiUrl` | empty | empty |
| `CENTRE_SSL_CHECK_SCHEDULE` | `centreSslCheckSchedule` | `0 0 13 * * *` | empty |
| `CENTRE_SSL_RECIPIENTS` | `centreSslRecipients` | empty | empty |

A client secret setting is a Key Vault reference (`centre-kc-read-secret`, `centre-kc-manage-secret`) only when its client id is set. With the id empty the secret setting is empty. An empty client id turns that Keycloak client off.

- `DEMI_CENTRE_MAIL` is `true` or empty.
- An empty `DEMI_CENTRE_DST_EMAIL` skips the access-request mail to the team.
- No code reads `DEMI_CENTRE_SUBMIT_API_URL`, `CENTRE_SSL_CHECK_SCHEDULE` or `CENTRE_SSL_RECIPIENTS`. The deploy sets them, and they change nothing.

Prod has the centre off. With `centreEnabled` false the app setting is written empty, not `false`, and the
API mounts no centre route, so each centre path answers 404.

`deployCentreData` (`true` in test, `false` in prod) declares the Cosmos `appLogins`, `accessRequests` and `serviceInventory` containers in
`cosmos-nosql.bicep`.

The Cosmos accounts keep the full-text and vector search preview capabilities enrolled but unused. Removing them needs its own decision, because native fuzzy full-text was a silent no-op.

`demi-search-prod` itself is deployed separately from `azure/ai-search.prod.bicepparam`, which pins
`semanticSearch: 'disabled'`. The free tier latches off after a 402 and silently drops that worker
to BM25.

## Edge gate

Setting `EDGE_GATE` on `demi-api-fc-<env>` (Bicep param `edgeGate`) refuses requests that did not come
through Front Door. The check is in `dispatch` in `src/http/router.js`, after the route match.

| `EDGE_GATE` | Behaviour | Set on |
|---|---|---|
| empty | Off | Prod |
| `log` | Serves the request and records why it skipped Front Door | Test |
| `enforce` | Answers 403, or 503 when the API key registry cannot be read | |

A request passes when it came through the APIM gateway and also carries one of the Front Door edge
secret, a non-empty `X-APIM-Subscription` (eagle-api's keyed `/machine` push) or an `X-Api-Key`
header. Paths under `/health` always pass, and Function admin endpoints and timers do not go through
`dispatch`. The gateway and edge secrets are in [[API-Gateway]].

Every request line (`evt: 'request'`) in `log` or `enforce` mode carries `edgeGate` when the request
skipped Front Door. Its value is `no-gateway` (the request skipped APIM), `no-edge` (it came through
APIM with no edge secret, subscription or key), `bad-key` (an `X-Api-Key` that is not valid) or
`key-lookup-failed` (the API key registry could not be read, so the key was not checked). The line
already names the caller in `principal`, `keyId` and `client`. A failed lookup also writes the error
`[demi-api] API key lookup failed`.

In `log` mode only, the API also writes the warn `[demi-api] edge gate: request did not come through
Front Door` (`evt: 'edge-gate'`, `path`, `reason`), and only when it did not verify the caller: an
anonymous or refused request, or a route with no auth guard. A keyed or token caller that skips Front
Door gets no warn, only the `edgeGate` property. `enforce` writes no warn. It answers 403 for every
reason except `key-lookup-failed`. That reason is an outage, not a bad key, so `enforce` answers 503
with `{"error":"Authentication is unavailable. Retry the request."}` and the caller can retry. In
`log` mode the same request is served, and the warn carries `reason: 'key-lookup-failed'`.

Keycloak sign-in fails the same way when the realm key set (JWKS) cannot be read: a fetch or network
failure or an empty key set. Strict and `passiveAuth` routes both answer
503 with the same body, and the caller does not get the anonymous view. The API writes the error
`[demi-api] JWKS signing key lookup failed`. A token whose `kid` is not in the key set is a bad
token: strict routes answer 401 `Unauthorized. JWT verification failed.`, and `passiveAuth` routes
serve the anonymous view.

APIM Consumption keeps no gateway logs, so the request lines are the only count of direct traffic.
Run this on `demi-logs-<env>`; every row should be a known caller:

```kusto
AppTraces
| where Properties.evt == "request" and isnotempty(Properties.edgeGate)
| summarize count() by tostring(Properties.path), tostring(Properties.edgeGate), tostring(Properties.principal)
```

## Cost

Month-to-date cost in CAD, measured 2026-08-26.

`c4b0a8-test-rg` cost about 210 CAD. The group is shared, so eagle-notify and eagle-public contribute
to the App Service, Storage and Front Door lines.

| Service | MTD (CAD) |
|---|---|
| Azure Cognitive Search | 90.95 |
| Microsoft Defender for Cloud | 54.94 |
| Virtual Network | 21.48 |
| Azure Front Door Service | 16.15 |
| Azure App Service | 15.83 |
| Everything else (Cosmos DB 5.51, PostgreSQL 2.91, Log Analytics 1.03, Storage 0.75) | 10.20 |

`rg-demi-prod` cost about 20 CAD: Azure Cognitive Search 18.45 and Virtual Network 1.83.

**Defender for Cloud is roughly a quarter of the test-group bill.** Fourteen plans sit on Standard,
including `VirtualMachines`, `AppServices`, `StorageAccounts`, `KeyVaults`, `CosmosDbs` and
`Containers`. Platform or security policy sets these tiers, so ask the platform team before changing
any plan other than the storage override below.

Defender for Storage is off on 13 storage accounts in `c4b0a8-test-rg` through a per-account
override (measured 2026-10-14). An account that inherits the subscription plan costs about 0.63 CAD a
day. Every storage module in `azure/modules/` except `document-intake` and `document-storage`
declares the override (`Microsoft.Security/defenderForStorageSettings`, `isEnabled: false`), so
deploying one of those modules sets it on that module's account.

The 5 accounts in `rg-demi-prod` inherit the plan (measured 2026-10-14). Defender goes off on an
account when its module is next deployed: the foundation deploy covers `demifc…` and `demipt…`, and
the document-backup deploy covers `eaglebak…`. `demistg…` stays on until set by hand. The eagle-edge prod accounts carry the override.

The intake account `demiin<env>…` and the documents account `demidocs<env>…` keep Defender on, with
malware scanning on upload. On the documents account only the `sync-state-<env>` container is
excluded. The scan cap is `documentCapGBPerMonth`, set to 10000 GB in both environments.

The intake cost is in [[Document-Intake]] and the decision in [[ADR-015-Malware-Scanning-on-Intake]]. Canada Central list prices (measured 2026-12-04, no discount): the Defender for Storage plan is 14.02 CAD per account per month, and scanning is 0.2147 CAD per GB. The bulk load of the stored corpus is a one-time charge, because each blob is scanned once.

**The Virtual Network line is per private endpoint.** Test carries eight and prod four, all
load-bearing. AI Search Basic is the only controllable line, and dropping it loses fuzzy search: see
[[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]].

### Streamed download cost

Front Door Standard charges $0.083/GB to the client and $0.02/GB from the origin to the edge. On
prod, public documents average 2.78 MB (p95 9.7 MB), and 1.16% are over 32 MiB (measured 2026-10-08).
About 6,000 human-like download requests a day come to about 17 GB, or $55 a month before cache
hits.

Scrapers that pass the edge rules can add 50 GB on a burst day. Rerun the Front Door log query in
[[Operating-DEMI-in-Azure]] for actual volume before a prod change.

### Budgets and alerts

`demi-budget-<env>` is a monthly anomaly guard scoped to one resource group, not the subscription.
Test is 800 CAD (`budgetAmount` in `azure/main.test.bicepparam`) and prod is 700 CAD
(`azure/main.prod.bicepparam`). Neither budget blocks spend.

The annual ceiling `epic-ceiling` is 50,000 CAD per year at management group `c4b0a8`, covering dev,
test, tools and prod.

Budgets lag billing by 24 to 48 hours. `demi-cosmos-ru-<env>` (`azure/modules/cosmos-alerts.bicep`)
checks every 15 minutes and fires when Cosmos used more than `cosmosRuPerHourAlert` request units in
the last hour. Serverless Cosmos in canadacentral costs 0.3812 CAD per million RU. The 3,000,000 RU/h
threshold on test and prod is therefore about 1.1 CAD/h. `demi-chunk-ingest-failures-<env>` alerts on the cause: see
[[Extraction-Pipeline]].

### Reading the cost

`GET /api/admin/cost` runs the Cost Management query as `demi-identity-<env>`, month to date for the
resource group, cached one hour per API instance. Callers with a DEMI admin role and no Azure portal
access use it. No screen shows it. `budget` is `null` when `BUDGET_NAME`
is unset.

To query Cost Management directly:

```
az rest --method post \
  ".../providers/Microsoft.CostManagement/query?api-version=2023-03-01"
```

Group on `ServiceName`. `az consumption usage list` does not work here: it returns `pretaxCost` as
the literal string `"None"` on these subscriptions.

## See also

- [[BC-Gov-Azure-Landing-Zone]]: platform constraints, private DNS, tagging, AI Services Hub
- [[Secret-Sync]]: Key Vault, the secret-sync Function app, required secret names
