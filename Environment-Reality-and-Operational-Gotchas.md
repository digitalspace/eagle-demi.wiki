# Environment reality and operational gotchas

What is deployed and how it behaves. Where another page disagrees with the live system, the live
system wins. Deploying and verifying it is [[Operating-DEMI-in-Azure]]; probing it is [[Operating-DEMI-Data-Plane]].

## What exists

| | Reality |
|---|---|
| Environments | Test (`c4b0a8-test-rg`) and prod (`rg-demi-prod`) each hold a full DEMI backend; only test has a frontend. Dev is an empty sandbox: `c4b0a8-dev-rg` holds one platform action group. `c4b0a8-tools` holds no DEMI resources. `SEARCH_API_PATH` is a `Config` field in eagle-api's Mongo, `/demi-search` in both; empty makes eagle-api search its own Mongo, its fallback and not DEMI's. Which surface reads which route: [[Sources-and-Status]] |
| Subscriptions | test `c4b0a8-test - EPIC.AI` (`7897ceb1-9a86-4639-87d7-7f9ff67142b3`), prod `c4b0a8-prod - EPIC.AI` (`be5924ac-1083-4a1b-be92-7b444882cfd9`). |
| API | `demi-api-fc-test.azurewebsites.net`, Flex Consumption (FC1), `kind: functionapp,linux`. Reached through the gateway ([[API-Gateway]]) |
| Frontend | Storage static website, test only. Blobs in `$web` on `demiwebtestvymaysch2agdq`, no compute of its own. Origin host `demiwebtestvymaysch2agdq.z9.web.core.windows.net` |
| Frontend edge | Azure **Front Door Standard**, profile `eagle-edge-test`, endpoint `demi-frontend-test-eaa9cyfydsb0ejet.a02.azurefd.net`. **Deployed from `eagle-edge`, not from this repo**: one profile fronts DEMI and eagle-public, because the AFD base charge is per profile |
| API gateway | `demi-apim-<env>`, Azure API Management Consumption, in both test and prod, fronts the Flex app `demi-api-fc-<env>`. Details: [[API-Gateway]] |
| Secret rotator | `demi-secret-rotator-<env>`, a Flex Consumption app with one hourly timer, `secretRotatorHourly`, in test and prod, under `demi-rotator-identity-<env>`. It rotates `edge-secret`, `apim-gateway-secret`, `analytics-shared-header` and `analytics-audit-header` in `demi-kv-<env>`, and renews the expiry of every other secret. Steps and kill switch: the eagle-demi README, "Secret rotator"; [[API-Gateway]] "Rotation" |
| Database | `demi-cosmos-test` — Cosmos DB for **NoSQL**, serverless, keyless (`disableLocalAuth: true`), `publicNetworkAccess: Disabled` |
| Search | `demi-search-test` — Azure AI Search **Basic**, one replica, one partition, keyless, `publicNetworkAccess: Disabled` |
| Summariser | `demi-foundry-test` — Azure AI Foundry in canadaeast, deployment `gpt-4.1-mini`, behind a private endpoint. Test only; there is no Foundry account in prod |
| Dev access | VM `demi-devbox-test`, deallocated when idle: the only route to the private Cosmos and Search data planes from a laptop ([[Operating-DEMI-Data-Plane]] § Reach the data plane) |
| Private endpoints | `demi-docs-pe-test`, `demi-intake-pe-test`, `eagle-backup-pe-test`, `pe-cosmos-nosql-test`, `pe-demi-foundry-test`, `pe-demi-kv-test`, `pe-demi-search-test`, `pe-notify-cosmos-test`. All load-bearing |
| Object store | Two copies of the documents. NRS is `nrs.objectstore.gov.bc.ca`, an S3 API via the MinIO client: test bucket `zdspnb` and prod bucket `ozwdez`, both with no key prefix. Bucket `asnpnn/ozwdez/` holds a copy of prod used only as a backfill source, not read by the app. There is no MinIO in OpenShift — NRS is the shared BC Gov store. The other copy is the Azure documents account `demidocs<env>…`, container `documents-<env>`. `STORAGE_BACKEND` picks the one DEMI reads and writes; a timer sync keeps the other level ([[Operating-DEMI-in-Azure]]) |

The API is Flex Consumption, so `az functionapp` is the right command family in both environments;
no app here takes `az webapp`. Flex has no Kudu/SCM site and no SSH, so dev access to Cosmos and
Search goes through the devbox VM.

## The network is not what the Bicep describes

The resource group has no VNet, and must not get one: the landing zone owns it. Subnet ids are parameters pointing into the platform vWAN spoke, one per environment:

```
/subscriptions/…/resourceGroups/c4b0a8-<env>-networking/providers/Microsoft.Network/
  virtualNetworks/c4b0a8-<env>-vwan-spoke/subnets/c4b0a8-<env>-cond-ext-pe-subnet
```

Pass one as `privateEndpointSubnetId`. The intake and documents accounts can take their own subnet through `intakePrivateEndpointSubnetId` and `documentPrivateEndpointSubnetId` ([[Deploying-DEMI-Infrastructure]], "Add a private endpoint subnet"). The Flex app takes its own delegated subnet, `snet-demi-func-fc1-<env>`, as `apiFlexSubnetId`. Nothing here references the spoke's sibling subnet `snet-app-service`, and `main.bicep` does not build networking.

Azure Policy attaches private DNS: each endpoint carries a zone group named `deployedByPolicy` whose zone lives in another subscription. A hand-made zone would compete with the platform's and fail on `virtualNetworkLinks`, so create the endpoint only ([[BC-Gov-Azure-Landing-Zone]]).

**Hub BGP routes swallow the OpenShift API's public range:** the landing-zone hub advertises BC Gov's whole public range, `142.34.0.0/16`, over BGP. A subnet with no route table sends traffic for `api.silver.devops.gov.bc.ca` (`142.34.194.119`) to the hub, which drops it. Policy forbids creating route tables, so attach the platform's `openshift-public-endpoint`, which disables BGP propagation and adds two `/32` Internet routes for the API:

```
az network vnet subnet update -g c4b0a8-<env>-networking --vnet-name c4b0a8-<env>-vwan-spoke \
  -n <subnet> --route-table openshift-public-endpoint
```

On test, `snet-servers` (the devbox) and `snet-demi-func-fc1-test` carry it, the second for `demi-secret-sync-test`. Prod subnets have none, so prod has no sync app ([[Secret-Sync]]). `demi-api-fc-<env>` and `analytics-api-fc-<env>` share the Flex subnet, and the route table has no observed effect on them.

## App settings on `demi-api-fc-test`

| Setting | State |
|---|---|
| `COSMOS_ENDPOINT` | `https://demi-cosmos-test.documents.azure.com:443/` — the NoSQL account |
| `COSMOS_NOSQL_DATABASE` | `demi`. The only database-name setting the code reads; it defaults to `demi` and `COSMOS_DATABASE` is ignored |
| `AZURE_CLIENT_ID` | the client id of `demi-identity-test`, which selects the identity |
| `SEARCH_ENDPOINT`, `SEARCH_INDEX` | `https://demi-search-test.search.windows.net`, **`chunks`**. `SEARCH_INDEX_PROJECTS` / `SEARCH_INDEX_DOCUMENTS` are **`projects`** / **`documents`** |
| `STORAGE_BACKEND` | `minio` or `azure`, set explicitly from the `storageBackend` param rather than left to the default in `src/config.js`. `minio` reads NRS; `azure` reads the documents account. The flip is a separate infra apply ([[Operating-DEMI-in-Azure]]) |
| `AZURE_STORAGE_ACCOUNT`, `AZURE_STORAGE_CONTAINER` | the documents account and its `documents-<env>` container. Set whenever `deployDocumentStorage` is true, whichever backend is primary |
| `STORE_SYNC_STATE_CONTAINER`, `STORE_SYNC_SCHEDULE`, `STORE_SYNC_FULL_SCHEDULE` | the `sync-state-<env>` container and the two sync timers' schedules. An empty schedule registers no timer |
| `MINIO_*` | seven settings: host, bucket name, key prefix, port and SSL are plain values; `MINIO_ACCESS_KEY` and `MINIO_SECRET_KEY` are Key Vault references, resolved from `demi-kv-test` — see [[Secret-Sync]] |
| `WEBSITE_VNET_ROUTE_ALL` | `1`. Inert on Flex, which routes all outbound traffic through its integrated subnet; kept because a wrong guess would be a total outage |
| `WEBSITE_DNS_SERVER` | `10.53.244.4`, the hub resolver. Without it a VNet-integrated app resolves private-endpoint names to public addresses and every call is rejected |
| `CORS_ORIGIN` | the Front Door endpoint hostname. Empty fails closed, so the frontend breaks in one visible request |
| `APIM_GATEWAY_SECRET`, `EDGE_SECRET` | Key Vault references to `apim-gateway-secret` and `edge-secret`. Each counts only until the first vault read succeeds; after that `APIM_GATEWAY_SECRET_URI` or `EDGE_SECRET_URI` decides, and the rotator changes the value without a restart. With neither set, the gateway headers are ignored and the edge check is off. See [[API-Gateway]] |
| `SUMMARY_ENABLED`, `FOUNDRY_*` | the summariser, on in test |
| `AUDIT_WORKSPACE_CUSTOMER_ID`, `APP_LOGS_WORKSPACE_CUSTOMER_ID` | `demi-audit-test`, `demi-logs-test` workspace ids. Back `/admin/audit`, `/admin/analytics`; empty answers 503 |
| `COST_SCOPE`, `BUDGET_NAME` | `c4b0a8-test-rg` resource id, `demi-budget-test`. Back `/admin/cost`; empty `COST_SCOPE` answers 503, empty `BUDGET_NAME` drops `budget` from the response |

No `ENABLE_ORYX_BUILD` or `WEBSITE_RUN_FROM_PACKAGE`: Flex takes its runtime from
`functionAppConfig.runtime` and rejects those.

`demi-api-fc-prod` carries the same names with prod values. Three differ by design: `CORS_ORIGIN` and
`ENRICHMENT_SOURCES` are empty, and `SUMMARY_ENABLED` is `false`.

`appSettings` is a whole-collection PUT, so a template run that omits a setting deletes it from the running app. Every credential setting is a Key Vault reference composed from a secret *name* (`@Microsoft.KeyVault(SecretUri=...)`). A template run cannot blank one. `scripts/infra-preflight.sh` checks that `demi-kv-<env>` holds every name the app will resolve; see [[Secret-Sync]].

## Two ceilings accepted on purpose

Neither is a bug and neither has a fix on the current SKUs.

- **The `$web` endpoint stays publicly reachable, so Front Door can be bypassed.** A request straight to the origin host gets the same bundle without the security headers. Three dead ends block a fix:

  - AFD **Standard** cannot reach an origin over Private Link (Premium only, about ten times the price).
  - Storage `networkAcls` accepts resource-instance rules, but not for `Microsoft.Cdn/profiles`.
  - Storage cannot inspect `X-Azure-FDID`, which is how an App Service origin proves the request came through the profile.

  The contents are a public React bundle, so a bypasser loses only their own browser's headers. Public access does not collide with `Deny-PublicPaaSEndpoints`, which sets `StoragePublicIpDenyEffect` to `Disabled`.
- **The edge cannot authenticate:** `$web` is anonymous and an AFD rule can only rewrite headers, so anyone with the hostname can open the shell.
  - The Keycloak login is inside the app and unaffected.
  - A **WAF custom rule** (match plus Block, for example an IP CIDR) works on Standard; only managed rule sets are Premium-only.
  - A credential prompt needs an Entra app registration in front.

## Search indexer and datasource gotchas

Index, indexer and data-source definitions are owned by [[Search-and-Retrieval]], including the
api-version split. The operational traps:

- **The indexer identity needs the control-plane `Cosmos DB Account Reader Role` on the Cosmos
  account.** Data-plane access alone fails the indexer PUT with `Unable to retrieve account
  endpoint`. In prod that identity is `eagle-search-identity-prod`.
- **The shared private link to Cosmos is created in `Pending`** and must be approved on the Cosmos
  side (`az cosmosdb private-endpoint-connection approve`) or nothing indexes.
- **`apply-search-definitions.js` treats an index name absent from the live service as a greenfield
  create, not an update.** Check the live index list before running it against an environment for
  the first time.

## Runtime gotchas

- **List reads are capped**, so never answer a data-loss question from a list response; read the ids
  individually ([[Search-and-Retrieval]] owns the page-size rules).
- **`_id` is mixed.** EPIC imports carry real ObjectIds, DEMI-created rows use strings.
- **The object store needs port 443, SSL, and a pinned region** (`MINIO_REGION`).
  Without it presign hangs about 135 s on a bucket-region lookup. eagle-api reads its credentials from the OpenShift secret
  `nr-object-store-credential` in each namespace (`6cdc9e-test`, `6cdc9e-prod`); DEMI reads Key
  Vault secrets `minio-access-key` / `minio-secret-key` in `demi-kv-test` / `demi-kv-prod` instead.
- **A bucket that nests prod's copy under a prefix needs `MINIO_KEY_PREFIX`.** Documents carry the prod-bucket key eagle-api recorded (`etl/<slug>/<file>`). Dev bucket `asnpnn` holds 92,472 objects under `ozwdez/` and none at the root.
- **Rotated secrets are not changed by hand.** A new version of one of the four skips the order the rotator keeps between the vault, APIM, Front Door and the checkers (deploy rules: [[API-Gateway]] "Rotation"). The rotator's CI identity needs Website Contributor on the app, granted by hand after the first infrastructure deploy, or the workflow skips with a notice.
- **Azure Functions matches HTTP routes in discovery order, not by specificity** (Functions host issue 9876). DEMI registers one catch-all route and matches its own table in `src/http/routes.js`.
- **Azure drops an app setting whose value is empty.** Every queue name (`BULK_DOWNLOADS_QUEUE`, `CHUNK_RESTAMP_QUEUE`, `SEARCH_DEFINITIONS_QUEUE`, `SYNC_OUT_QUEUE`) treats unset as the feature off, never as a fallback queue.
- **A container 404 on the user, group and inspection containers means not provisioned.** The project cascade and the reconcile skip it with one warning.
- **The per-batch audit "flushed" line logs at debug**: at info it measured up to 50 MB a day, about 10% of the non-prod `dailyQuotaGb`. `LOG_LEVEL=debug` proves delivery.
- **The `[demi-api] Authenticated ...` lines for APIM, registry key and bearer callers log at debug**: the request line already carries `principal`, `keyId` and `client`. The break-glass `ADMIN_API_KEY` line stays at info.
- **`/health/search-schema` is anonymous**, so deploy jobs can probe before they hold a token. APIM Consumption has no per-caller rate limit there, so the controller caps list lengths and probes per request.
- **`ACCESS_GATE_PASSWORD` is compared only in `controllers/gate.js`**, and the browser learns only the `ACCESS_GATE` boolean in the public config document. Prod runs it empty: no gate, and `POST /gate` answers 404.
- **`/name` is indexed on the NoSQL API** precisely so `ORDER BY` works, so sorting belongs in the
  query rather than in memory.
- **The OpenShift `eagle-demi-api` pod crash-loops on its own unpaginated `/documents`.** Seed
  documents from `eagle-api` directly.
- **The bulk-download queue trigger needs `messageEncoding: "none"` in `host.json`.** The producer
  sends a bare job UUID as the message body; the default base64 encoding would hand the trigger a
  decoded-then-re-decoded string that is not the id. See [[Bulk-Download]].
- **`s3Key` has `maxVis: 0` in the document catalog.** Any read that is not `systemAccess()` gets it
  redacted empty, including an admin-level API caller. Sampling `s3Key` through the API proves
  nothing about what is actually stored — check Cosmos directly for that.
- **A chunk-ingest retry loop is a cost incident:** one client retried a 38,090-chunk document every 12 minutes and held `demi-cosmos-test` at 4-8M RU an hour. The caps that stop it are in [[Extraction-Pipeline]], and the alerts `demi-cosmos-ru-<env>` and `demi-chunk-ingest-failures-<env>` in [[Azure-Environments]].
- **A Cosmos bulk write does not throw on partial failure:** it returns a status per operation, so counting what was sent over-reports what landed. Use `bulkVerified` (`src/db/cosmos-nosql.js`), which retries rejected operations with backoff and returns `succeeded`, `failed` and `failedIds`. A 412 precondition answer is not retried and comes back in `skippedIds`.

## Power BI and Fabric are licence-blocked

Signing in to `app.powerbi.com` is refused: self-service purchase of Microsoft Fabric free is disabled tenant-wide. Power BI Pro and Fabric free both need a request through CITZ (My Service Centre, or the [JSM portal](https://citz-do.atlassian.net/servicedesk/customer/portal/3), quoting `c4b0a8`).

This gate differs from the landing-zone policy: `Deny-Fabric-Capacity` blocks the ARM capacity resource, while the purchase restriction blocks licensing on the tenant side. Conditional access also rejects the Azure CLI from an unmanaged device, so `az rest` against Microsoft Graph cannot list licences.

A portal dashboard would need portal access plus Log Analytics Reader for every viewer, which does not scale to EAO staff. Instead `demi-api` answers `/admin/audit`, `/admin/analytics` and `/admin/cost` on its own identity, `demi-identity-<env>`, which holds Log Analytics Reader on `demi-audit-<env>` and `demi-logs-<env>` and Cost Management Reader on the resource group. See [[Azure-Environments]] and [[ADR-008-Audit-and-Usage-Analytics-Store]].

## See also

- [[API-Gateway]] — APIM, the Front Door edge secret, caller IP
- [[Operating-DEMI-in-Azure]] — deploying, restarting and verifying
- [[Operating-DEMI-Data-Plane]] — devbox access, probes, audit and cost reads
- [[Architecture]] — what the application does with all this
- [[Search-and-Retrieval]] — AI Search, including its private-endpoint traps
- [[Azure-Environments]] — subscriptions, estates, Bicep, cost
- [[BC-Gov-Azure-Landing-Zone]] — the platform rules behind most of the above
