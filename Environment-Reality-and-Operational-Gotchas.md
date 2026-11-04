# Environment reality and operational gotchas

What is deployed and how it behaves. Where another page disagrees with the live system, the live
system wins. Deploying and verifying it is [[Operating-DEMI-in-Azure]]; probing it is [[Operating-DEMI-Data-Plane]].

## What exists

| | Reality |
|---|---|
| Environments | Test (`c4b0a8-test-rg`) and prod (`rg-demi-prod`) each hold a full DEMI backend; only test has a frontend. Dev is an empty sandbox — `c4b0a8-dev-rg` holds one platform action group. `c4b0a8-tools` holds no DEMI resources. `SEARCH_API_PATH` is a `Config` field in eagle-api's Mongo, `/demi-search` in both test and prod; empty is the kill switch and makes eagle-api search its own Mongo, which is eagle-api's fallback, not DEMI's. Which surface reads which route: [[Sources-and-Status]] |
| Subscriptions | test `c4b0a8-test - EPIC.AI` (`7897ceb1-9a86-4639-87d7-7f9ff67142b3`), prod `c4b0a8-prod - EPIC.AI` (`be5924ac-1083-4a1b-be92-7b444882cfd9`). Both estates are listed in [[Azure-Environments]] |
| API | `demi-api-fc-test.azurewebsites.net`, Flex Consumption (FC1), `kind: functionapp,linux`. Reached through the gateway ([[API-Gateway]]) |
| Frontend | Storage static website, test only. Blobs in `$web` on `demiwebtestvymaysch2agdq`, no compute of its own. Origin host `demiwebtestvymaysch2agdq.z9.web.core.windows.net` |
| Frontend edge | Azure **Front Door Standard**, profile `eagle-edge-test`, endpoint `demi-frontend-test-eaa9cyfydsb0ejet.a02.azurefd.net`. **Deployed from `eagle-edge`, not from this repo** — one profile fronts both DEMI and eagle-public because the AFD base charge is per profile |
| API gateway | `demi-apim-<env>`, Azure API Management Consumption, in both test and prod, fronts the Flex app `demi-api-fc-<env>`. Details: [[API-Gateway]] |
| Secret rotator | `demi-secret-rotator-<env>`, a Flex Consumption app with one hourly timer, `secretRotatorHourly`, in test and prod. It rotates `edge-secret`, `apim-gateway-secret`, `analytics-shared-header` and `analytics-audit-header` in `demi-kv-<env>`, and renews the expiry of every other secret. Its own identity, `demi-rotator-identity-<env>`. Steps and kill switch: the eagle-demi README, "Secret rotator"; the two secrets on the request path: [[API-Gateway]] "Rotation" |
| Database | `demi-cosmos-test` — Cosmos DB for **NoSQL**, serverless, keyless (`disableLocalAuth: true`), `publicNetworkAccess: Disabled` |
| Search | `demi-search-test` — Azure AI Search **Basic**, one replica, one partition, keyless, `publicNetworkAccess: Disabled` |
| Summariser | `demi-foundry-test` — Azure AI Foundry in canadaeast, deployment `gpt-4.1-mini`, behind a private endpoint. Test only; there is no Foundry account in prod |
| Dev access | VM `demi-devbox-test`, deallocated when idle. The only route to the private Cosmos/Search data planes from a laptop — see [[Operating-DEMI-Data-Plane]] § Reach the data plane |
| Private endpoints | `pe-cosmos-nosql-test`, `pe-demi-search-test`, `pe-demi-foundry-test`, `pe-demi-cosmos-prod-copy`. All load-bearing |
| Object store | `nrs.objectstore.gov.bc.ca`, S3 API via the MinIO client. Test reads bucket `zdspnb` with no key prefix; prod reads bucket `ozwdez` with no prefix. Bucket `asnpnn/ozwdez/` holds a copy of prod used only as a backfill source, not read by the app. There is no MinIO in OpenShift — this is the shared BC Gov store |

The API is Flex Consumption, so `az functionapp` is the right command family in both environments —
no app anywhere in this estate takes `az webapp`. Flex has no Kudu/SCM site and no SSH: nothing can
reach it that way, and dev access to Cosmos/Search goes through the devbox VM instead.

## The network is not what the Bicep describes

The resource group has no VNet, and must not get one: the landing zone owns it. Subnet ids are parameters pointing into the platform vWAN spoke, one per environment:

```
test: /subscriptions/…/resourceGroups/c4b0a8-test-networking/providers/Microsoft.Network/
        virtualNetworks/c4b0a8-test-vwan-spoke/subnets/c4b0a8-test-cond-ext-pe-subnet
prod: /subscriptions/…/resourceGroups/c4b0a8-prod-networking/providers/Microsoft.Network/
        virtualNetworks/c4b0a8-prod-vwan-spoke/subnets/c4b0a8-prod-cond-ext-pe-subnet
```

Pass one as `privateEndpointSubnetId`; the Flex app takes its own delegated subnet, `snet-demi-func-fc1-<env>`, as `apiFlexSubnetId`. Nothing in this repo references the spoke's sibling subnet `snet-app-service`. `main.bicep` does not build networking.

Azure Policy attaches private DNS, not this repo: each endpoint carries a zone group named `deployedByPolicy` whose zone lives in another subscription. A hand-made zone would compete with the platform's and fail on `virtualNetworkLinks`. Create the endpoint only; see [[BC-Gov-Azure-Landing-Zone]].

**Hub BGP routes swallow the OpenShift API's public range:** the landing-zone hub advertises BC Gov's whole public range, `142.34.0.0/16`, over BGP. A subnet with no route table sends traffic for `api.silver.devops.gov.bc.ca` (`142.34.194.119`) to the hub, which drops it. Policy forbids creating route tables, so attach the platform's `openshift-public-endpoint` (networking resource group), which disables BGP propagation and adds two `/32` Internet routes for the OpenShift API:

```
az network vnet subnet update -g c4b0a8-<env>-networking --vnet-name c4b0a8-<env>-vwan-spoke \
  -n <subnet> --route-table openshift-public-endpoint
```

On test, `snet-servers` (the devbox) and `snet-demi-func-fc1-test` carry it, the second for `demi-secret-sync-test`. Prod subnets have none and policy blocks creating one, so prod has no sync app. Its OpenShift secrets stay in OpenShift. `demi-api-fc-<env>` and `analytics-api-fc-<env>` share the Flex subnet, and the route table has no observed effect on them.

## App settings on `demi-api-fc-test`

| Setting | State |
|---|---|
| `COSMOS_ENDPOINT` | `https://demi-cosmos-test.documents.azure.com:443/` — the NoSQL account |
| `COSMOS_NOSQL_DATABASE` | `demi`. The only database-name setting the code reads; it defaults to `demi` and `COSMOS_DATABASE` is ignored |
| `AZURE_CLIENT_ID` | the client id of `demi-identity-test`, which selects the identity |
| `SEARCH_ENDPOINT`, `SEARCH_INDEX` | `https://demi-search-test.search.windows.net`, **`chunks`**. `SEARCH_INDEX_PROJECTS` / `SEARCH_INDEX_DOCUMENTS` are **`projects`** / **`documents`** |
| `STORAGE_BACKEND` | `minio`, set explicitly rather than left to the default in `src/config.js` |
| `MINIO_*` | seven settings: host, bucket name, key prefix, port and SSL are plain values; `MINIO_ACCESS_KEY` and `MINIO_SECRET_KEY` are Key Vault references, resolved from `demi-kv-test` — see [[Secret-Sync]] |
| `WEBSITE_VNET_ROUTE_ALL` | `1`. Flex already routes all outbound traffic through its integrated subnet, so this is inert — kept because it costs nothing and a wrong guess would be a total outage |
| `WEBSITE_DNS_SERVER` | `10.53.244.4`, the hub resolver. Without it a VNet-integrated app resolves private-endpoint names to public addresses and every call is rejected |
| `CORS_ORIGIN` | the Front Door endpoint hostname. Empty fails closed, so the frontend breaks in one visible request |
| `APIM_GATEWAY_SECRET` | Key Vault reference to `apim-gateway-secret`. Counts only until the first vault read succeeds; after that `APIM_GATEWAY_SECRET_URI` decides, and the rotator changes the value without a restart. With neither set, the API ignores the gateway headers. See [[API-Gateway]] |
| `EDGE_SECRET` | Key Vault reference to `edge-secret`. Counts only until the first vault read succeeds; after that `EDGE_SECRET_URI` decides, and the rotator changes the value without a restart. With neither set, the edge check is off. See [[API-Gateway]] "Front Door edge secret" and "Rotation" |
| `SUMMARY_ENABLED`, `FOUNDRY_*` | the summariser, on in test |
| `AUDIT_WORKSPACE_CUSTOMER_ID`, `APP_LOGS_WORKSPACE_CUSTOMER_ID` | `demi-audit-test`, `demi-logs-test` workspace ids. Back `/admin/audit`, `/admin/analytics`; empty answers 503 |
| `COST_SCOPE`, `BUDGET_NAME` | `c4b0a8-test-rg` resource id, `demi-budget-test`. Back `/admin/cost`; empty `COST_SCOPE` answers 503, empty `BUDGET_NAME` drops `budget` from the response |

No `ENABLE_ORYX_BUILD` or `WEBSITE_RUN_FROM_PACKAGE`: Flex takes its runtime from
`functionAppConfig.runtime` and rejects those, unlike the App Service settings a legacy app needs.

`demi-api-fc-prod` carries the same names with prod values. Three differ by design: `CORS_ORIGIN` and
`ENRICHMENT_SOURCES` are empty, and `SUMMARY_ENABLED` is `false`.

`appSettings` is a whole-collection PUT, so a template run that omits a setting deletes it from the running app. Every credential setting is a Key Vault reference the Bicep composes from a secret *name* (`@Microsoft.KeyVault(SecretUri=...)`), never a value. A template run therefore cannot blank one. `scripts/deploy-infra.sh` checks before deploying that `demi-kv-<env>` holds every name the app will resolve; see [[Secret-Sync]].

## Two ceilings accepted on purpose

Neither is a bug and neither has a fix on the current SKUs.

- **The `$web` endpoint stays publicly reachable, so Front Door can be bypassed.** A request straight to `demiwebtestvymaysch2agdq.z9.web.core.windows.net` gets the same bundle without the security headers. Three dead ends block a fix:

  - AFD **Standard** cannot reach an origin over Private Link (Premium only, about ten times the price).
  - Storage `networkAcls` accepts resource-instance rules, but not for `Microsoft.Cdn/profiles`.
  - Storage cannot inspect `X-Azure-FDID`, which is how an App Service origin proves the request came through the profile.

  The contents are a public React bundle, so a bypasser loses only their own browser's headers. Public access is not a `Deny-PublicPaaSEndpoints` collision, because that assignment sets `StoragePublicIpDenyEffect` to `Disabled`.
- **The edge cannot authenticate:** `$web` is anonymous and an AFD rule can only rewrite headers, so the shell is open to anyone with the hostname.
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

- **`POST /admin/sync/nrpti` 504s at 240 s** on the App Service request timeout and keeps running
  server-side regardless. Use `?async=true` and watch `/db/stats` records until stable.
- **List reads are capped**, so never answer a data-loss question from a list response; read the ids
  individually. [[Search-and-Retrieval]] owns the page-size rules.
- **`_id` is mixed.** EPIC imports carry real ObjectIds, DEMI-created rows use strings.
- **The object store needs port 443, SSL, and a pinned region**, or presign hangs about 135 s while
  the SDK does a bucket-region lookup. eagle-api reads its credentials from the OpenShift secret
  `nr-object-store-credential` in each namespace (`6cdc9e-test`, `6cdc9e-prod`); DEMI reads Key
  Vault secrets `minio-access-key` / `minio-secret-key` in `demi-kv-test` / `demi-kv-prod` instead.
- **Rotated secrets are not changed by hand or by an eagle-edge deploy.** Writing a new version of one of the four rotated secrets skips the order the rotator keeps between the vault, APIM, Front Door and the checkers. An eagle-edge deploy run with `EDGE_SECRET_BOOTSTRAP=1` and a value overwrites the value in every `stampedgesecret` rule; without that variable the deploy leaves the rules alone. A Front Door `409` on a rotator write is retried on the next hourly run. The rotator's CI identity needs Website Contributor on the app, granted by hand after the first infrastructure deploy, or the workflow skips with a notice.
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
- **A chunk-ingest retry loop is a cost incident:** one client retried a 38,090-chunk document every 12 minutes and held `demi-cosmos-test` at 4-8M RU an hour.
  - `POST /documents/:id/chunks` caps a document at `MAX_CHUNKS_PER_DOCUMENT` chunks (413 over it).
  - A document that failed three times inside 24 hours gets 409 until the cause is fixed and the call retried with `?force=true`; see [[Extraction-Pipeline]].
  - The alerts `demi-cosmos-ru-<env>` and `demi-chunk-ingest-failures-<env>` are in [[Azure-Environments]].
- **A Cosmos bulk write does not throw on partial failure:** it returns a status per operation, so counting what was sent over-reports what landed. Use `bulkVerified` (`src/db/cosmos-nosql.js`), which retries rejected operations with backoff and returns `succeeded`, `failed` and `failedIds`. A 412 precondition answer is not retried and comes back in `skippedIds`.

## Power BI and Fabric are licence-blocked

Signing in to `app.powerbi.com` is refused: the organisation does not allow users to purchase Microsoft Fabric free. Self-service purchase is disabled tenant-wide, so Power BI Pro and Fabric free both need a request through CITZ (My Service Centre, or the [JSM portal](https://citz-do.atlassian.net/servicedesk/customer/portal/3), quoting `c4b0a8`).

This gate differs from the landing-zone policy. `Deny-Fabric-Capacity` blocks the ARM capacity resource; the purchase restriction blocks licensing on the tenant side. Conditional access also rejects the Azure CLI from an unmanaged device, so `az rest` against Microsoft Graph cannot list licences.

A portal dashboard would need portal access plus Log Analytics Reader for every viewer, which does not scale to EAO staff. Audit, usage and cost avoid that: `demi-identity-<env>` holds Log Analytics Reader on `demi-audit-<env>` and `demi-logs-<env>` and Cost Management Reader on the resource group. `demi-api` answers `/admin/audit`, `/admin/analytics` and `/admin/cost` on its own credential; see [[Azure-Environments]] and [[ADR-008-Audit-and-Usage-Analytics-Store]].

## See also

- [[API-Gateway]] — APIM, the Front Door edge secret, caller IP
- [[Operating-DEMI-in-Azure]] — deploying, restarting and verifying
- [[Operating-DEMI-Data-Plane]] — devbox access, probes, audit and cost reads
- [[Architecture]] — what the application does with all this
- [[Search-and-Retrieval]] — AI Search, including its private-endpoint traps
- [[Azure-Environments]] — subscriptions, estates, Bicep, cost
- [[BC-Gov-Azure-Landing-Zone]] — the platform rules behind most of the above
