# Environment reality and operational gotchas

> **2026-08-11:** environment is now **test** (`c4b0a8-test-rg`) — staging under the
> dev=sandbox/test=staging model. Host names below updated; the measurements were taken on the
> identical dev estate before its teardown and carry over (same SKUs, same template).
> New traps found during the greenfield build: `WEBSITE_DNS_SERVER=10.53.244.4` required for PE
> resolution; the Functions adapter cannot serve 304s, streamed responses, or `compression()`
> output; Foundry's PE races account PUTs (pre-create as `plsc-demi-foundry-<env>`); Bicep
> `string(bool)` emits `'True'` vs config's `'true'` compare.
>
> **2026-08-14:** the frontend App Service `demi-frontend-test` and its plan
> `demi-frontend-plan-test` were **deleted**. The bundle is now blobs in a storage account's `$web`
> container behind Azure Front Door Standard. Anything below about `pm2 serve`, zipdeploy or
> pruning the frontend describes a resource that no longer exists.

Verified 2026-08-04 against live dev. Start here: this page says what exists, and where another page
disagrees, check the live system rather than the doc.

It was originally written because several docs described a system that did not exist, and that gap
produced real bugs. That is still the reason it leads.

## What exists

| | Reality |
|---|---|
| Environments | **Test holds the full estate** (`c4b0a8-test-rg`) and is the live environment. Dev is an empty sandbox — torn down 2026-08-11, one action group left. `c4b0a8-tools` and `c4b0a8-prod` hold zero DEMI resources. **eagle-public TEST search is served by demi-api** (`SEARCH_API_PATH: /demi-search`); prod is still `/eagle-search` |
| Resource group | `c4b0a8-test-rg`, subscription `c4b0a8-test - EPIC.AI` (`7897ceb1-9a86-4639-87d7-7f9ff67142b3`) |
| API | `demi-api-test.azurewebsites.net`. Registered as `kind: functionapp,linux`, hosted on the **B1 Basic** plan `demi-plan-test`. Express behind an `expressApi` `{*rest}` catch-all |
| Frontend | Storage static website. Blobs in `$web` on `demiwebtest…`, no compute of its own. Origin host `demiwebtest….z13.web.core.windows.net` |
| Frontend edge | Azure **Front Door Standard**, profile `eagle-edge-test`, endpoint `demi-frontend-test-<hash>.z01.azurefd.net`. **Deployed from `eagle-search`, not from this repo** — one profile fronts both DEMI and the eagle-public preview because the AFD base charge is per profile. It is the only place the security headers and the SPA fallback exist |
| Database | `demi-cosmos-test` — Cosmos DB for **NoSQL**, serverless, keyless (`disableLocalAuth: true`), `publicNetworkAccess: Disabled` |
| Search | `demi-search-test` — Azure AI Search **Basic**, `publicNetworkAccess: Disabled` |
| Private endpoints | Exactly two: `pe-cosmos-nosql-dev`, `pe-demi-search-test`. Both load-bearing |
| Object store | `nrs.objectstore.gov.bc.ca`, bucket `asnpnn`, S3 API via the MinIO client |

Gone, and not coming back: the Cosmos DB for MongoDB API account (`demi-mongo-dev-pcbd7cygyic52`,
deleted 2026-08-04 with its private endpoint), the `demi-typesense-dev` container app (deleted
2026-07-31), and the `nightlySyncTimer` Functions timer. There is no MinIO in OpenShift — the object
store is the shared BC Gov one. Added to that list 2026-08-14: `demi-frontend-test` and
`demi-frontend-plan-test`. The frontend was a B1 worker running `npx pm2 serve --spa`, i.e. paying
for a Node process whose only job was reading static files off a disk and setting six response
headers; storage does the first for fractions of a cent and Front Door does the second.

It is a Function App by `kind` on a Basic App Service plan, so `az webapp` is the right command family
and "Y1 Consumption" in any older document is wrong. Two consequences follow from B1: the 10-minute
timeout is `host.json` configuration rather than a platform ceiling, so it can be raised; and one vCPU
with a single worker means one blocked request takes down every endpoint, which is exactly what the
Cosmos ranked-query defect did.

## The network is not what the Bicep describes

There is no VNet in the resource group, and there must not be — the landing zone owns one. As of
2026-08-04 `main.bicep` says so: subnet IDs are parameters pointing into the platform spoke, and
`azure/modules/vnet.bicep` is left unreferenced rather than deleted, because it is the only written
record of the topology this was designed against before the landing zone supplied one. Instantiating
it would build a second, disconnected network.

(Before that rewrite, `main.bicep` deployed its own VNet and instantiated none of the modules that
build the current architecture. Older notes describing that state are out of date.)

The real subnet is the platform vWAN spoke:

```
/subscriptions/…/resourceGroups/c4b0a8-dev-networking/providers/Microsoft.Network/
  virtualNetworks/c4b0a8-dev-vwan-spoke/subnets/c4b0a8-dev-cond-ext-pe-subnet
```

Pass that as `peSubnetId`. Do not deploy `main.bicep` expecting it to build networking, and do not
expect it to be how live app settings change.

Private DNS is attached by Azure Policy, not by this repo. Each endpoint carries a zone group named
`deployedByPolicy` whose zone lives in a different subscription (`bcgov-managed-lz-live-dns`). Rolling
our own would have failed on `virtualNetworkLinks` — the VNet is in `c4b0a8-dev-networking`, which
this identity cannot even list — and would have created a second zone competing with the platform's.
Create the endpoint only, and let policy wire DNS. See [[BC-Gov-Azure-Landing-Zone]].

## App settings on `demi-api-test`

| Setting | State |
|---|---|
| `COSMOS_ENDPOINT` | `https://demi-cosmos-test.documents.azure.com:443/` — the NoSQL account |
| `COSMOS_NOSQL_DATABASE` | `demi`. Not `COSMOS_DATABASE`, which reads `epic` and is inert |
| `AZURE_CLIENT_ID` | the UAMI client id, which selects the identity |
| `SEARCH_ENDPOINT`, `SEARCH_INDEX` | `https://demi-search-test.search.windows.net`, **`chunks`**. `SEARCH_INDEX_PROJECTS` / `_DOCUMENTS` default to **`projects`** / **`documents`**. Renamed from `demi-*` on 2026-08-22; the old indexes still exist and still index, as the rollback target |
| `STORAGE_BACKEND` | `minio`, set explicitly 2026-08-04. It was previously carried by the default in `src/config.js`, and the "never a side effect" rule should not rest on a default |
| `MINIO_*` | eight settings, still the live object store |
| `WEBSITE_VNET_ROUTE_ALL`, `WEBSITE_DNS_SERVER` | required for private-endpoint DNS |
| `ENABLE_ORYX_BUILD` | `false`, and must stay that way |
| `WEBSITE_RUN_FROM_PACKAGE` | `0` — the package is unzipped into `wwwroot`, not mounted read-only |

Deleted along the way: `USE_COSMOS_NOSQL` and `AzureWebJobs.nightlySyncTimer.Disabled` (2026-08-01,
with the switch and the timer they controlled), and `MONGODB_URI` / `MONGODB_DATABASE` (2026-08-04,
with the account).

There is no rollback any more, by design. It used to be `git revert` plus a redeploy, and only while
the Mongo settings and account still stood. A revert now restores code that points at nothing.

## Deployment

Cosmos is private-endpoint-only and keyless, so anything touching the database has to run inside the
network. The repo README carries the SSH-tunnel recipe, which is the only route that works.

- **`az functionapp restart` does not recycle the Node worker.** Use `stop` then `start`. Confirmed
  twice. And `stop`/`start` still does not prove new code or a new app setting is live — a warm worker
  served the old build after both, for minutes past the ~50 s cold start. Poll a discriminator until
  it flips.
- **`config-zip` merges rather than clean-deploys.** A file deleted from the repo will not disappear
  from `wwwroot`. Verify by content, never by mtime, since the zip carries source mtimes.
- **`ENABLE_ORYX_BUILD` must stay `false`.** Oryx runs `yarn install` inside the VNet, which has no
  route to `registry.yarnpkg.com`. Build the package from a checkout that already has `node_modules`.
- **`az webapp deploy` 502s** on a ~27 MB package. `POST /api/zipdeploy?isAsync=true` accepts it in
  about 1.6 s. Kudu status 3 is FAILED and 4 is SUCCESS; `complete: true` on its own means nothing.
- **SCM basic auth: check it, do not assume either way.** This entry used to state flatly that basic
  auth is disabled by landing-zone policy and that Kudu 401s to publishing credentials. That was false
  on 2026-08-04: `basicPublishingCredentialsPolicies/scm` read `allow: true`, and every Kudu call in
  that day's `wwwroot` sweep authenticated with publishing credentials and returned 200. Either the
  policy changed or the original 401 came from a different app or moment. Try publishing credentials
  first (`az webapp deployment list-publishing-credentials -n <app> -g <rg>`) and fall back to an AAD
  bearer if the policy is turned off again. Re-read `properties.allow` rather than trusting this line.
- **Deploy zip trap.** Pruning `dist` by name at every depth also strips `node_modules/**/dist`, for
  example `@mongodb-js/saslprep`, shipping an app that 500s on every request. Prune at the repo root
  only.
- **Never ship `.env`** in the deploy package.

Everything above is the **API**. The frontend has none of it — no zip, no Kudu, no deployment
record, no lock — and three problems of its own:

- **Static website hosting cannot be turned on by ARM.** `staticWebsite` is a blob data-plane
  setting; Bicep rejects it with `BCP037`, and writing it into a raw ARM template compiles and is
  then silently dropped, which is worse. It is one idempotent command per account:
  `az storage blob service-properties update --account-name <acct> --auth-mode login
  --static-website --index-document index.html --404-document index.html`. Skip it and every blob
  uploads successfully while the site 404s — nothing in the deploy output says so.
  `scripts/validate-deploy.sh` checks it, which is the only reason leaving it out of the template
  is safe.
- **The AFD endpoint hostname carries a hash assigned at deploy time.** It is
  `<name>-<hash>.z01.azurefd.net` and it can only be observed, never composed — so nothing may
  hardcode or guess one. Two values are therefore filled in *after* the first Front Door deploy and
  the templates redeployed: `frontendHostName` in `azure/main.test.bicepparam` (both the API's
  `CORS_ORIGIN` app setting and the platform-level `cors.allowedOrigins` come from it) and
  `FRONTEND_URL` when running the validator. Both are committed empty/commented-out on purpose:
  empty fails **closed** — `src/app.js` falls back to an allowlist holding only
  `http://localhost:4200`, so the frontend breaks in one visible request rather than the API
  silently reflecting every origin, which is what an unset `CORS_ORIGIN` used to mean.
- **CI needs a data-plane role, not Website Contributor.** `demi-cicd-test` publishes with
  `az storage blob upload-batch --auth-mode login`, which requires **Storage Blob Data
  Contributor** on the account (assigned by `static-site.bicep` from `frontendUploaderPrincipalId`,
  the *object* id of the service principal). Website Contributor grants nothing on a storage
  account; leaving it at that gets a 403 at upload.

### Two ceilings accepted on purpose

Neither is a bug and neither has a fix on the current SKUs. Record them so nobody spends a day
rediscovering it.

- **The `$web` endpoint stays publicly reachable, so Front Door can be bypassed.** A request
  straight to `demiwebtest….z13.web.core.windows.net` gets the same bundle with none of the
  security headers. Three separate dead ends: AFD **Standard** cannot reach an origin over Private
  Link (Premium only, ~10x the price); storage `networkAcls` accepts resource-instance rules but
  **not** for `Microsoft.Cdn/profiles`; and storage cannot inspect the `X-Azure-FDID` header, which
  is how an App Service origin would prove the request came through the profile. Accepted because
  the contents are a public Angular bundle — what a bypasser loses is their own browser's headers.
  Note this also means `publicNetworkAccess` staying on for these accounts is **not** the usual
  `Deny-PublicPaaSEndpoints` collision; that policy set does not extend to storage accounts here
  (checked against the live subscription 2026-08-14).
- **Nothing at the edge can authenticate.** `$web` is anonymous by definition, and an AFD *rule set*
  rule can only rewrite and set headers — there is no action that challenges a request for
  credentials. DEMI's Keycloak login is unaffected, it is inside the app, but the shell is open to
  anyone with the hostname. The upgrade that does not change SKU is a **WAF custom rule** attached
  to the endpoint: Standard supports custom rules (match + Block, e.g. on an IP CIDR), and it is
  only the *managed* rule sets that are Premium-only. Anything that actually prompts for a
  credential is an Entra app registration in front, not a Front Door feature.

## Reaching the data plane

Kudu's `/api/command` cannot reach Cosmos, but not for the obvious reason. Measured 2026-07-31: the
SCM container does have the VNet data path. What it lacks is a managed identity (`IDENTITY_ENDPOINT`
unset), and with local auth disabled there is no key to fall back on. For the same reason app settings
cannot be read back from the SCM container.

So Kudu is usable wherever a token can be supplied from outside — auth minted outside, network from
inside, which is exactly how the AI Search spike drove the data plane. For Cosmos the route is the App
Service SSH tunnel into the *app* container. Kudu remains correct for deploying and for reading
`wwwroot` through the VFS API.

Prefer an API endpoint over out-of-band database access where one exists. `GET /admin/index-progress`
issues no container query at all, so it answers when `/db/stats` counts are timing out.

## Runtime gotchas

- **`POST /admin/sync/nrpti` 504s at 240 s** on the App Service request timeout and keeps running
  server-side regardless. Use `?async=true` and watch `/db/stats` records until stable.
- **`pageSize` caps at 1000** on list reads whatever you ask for. Never answer a data-loss question
  from a list response; read the ids individually.
- **`_id` is mixed.** EPIC imports carry real ObjectIds, DEMI-created rows use strings.
- **The object store needs port 443, SSL, and a pinned region**, or presign hangs about 135 s while the
  SDK does a bucket-region lookup. Credentials are in the OpenShift secret `eagle-api-minio-keys`,
  namespace `6cdc9e-dev`.
- **Sorting was done in memory** because Cosmos DB *for MongoDB* rejected `cursor.sort()` on any field
  without a supporting index, and the query layer swallowed the error into `[]` — a silently blank
  page. That constraint was Mongo-API-specific. Under the NoSQL API, `/name` is indexed precisely so
  `ORDER BY` works; re-check before carrying the old rule forward.
- **The OpenShift `eagle-demi-api` pod crash-loops on its own unpaginated `/documents`.** Seed
  documents from `eagle-api` directly.

## CI/CD is blocked

All three workflows fail at Azure Login. `AZURE_TENANT_ID` is present in repo secrets;
`AZURE_CLIENT_ID` is missing. It needs an Entra app registration with a federated credential for
`digitalspace/eagle-demi` and Contributor on the subscription, and creating one needs Microsoft Graph
access, which conditional access blocks.

Before adding that credential: `azure-deploy-prod.yaml` and `azure-deploy-test.yaml` trigger on every
push to `main`, with no tag and no approval, exactly like dev. Inert today, but gate them to
`workflow_dispatch` first.

Manual deploy is what has been used throughout. The repo README has the current commands.

## Power BI and Fabric are licence-blocked, and it is not the policy you think

Measured 2026-08-11. Signing in to `app.powerbi.com` returns:

> Your organisation doesn't currently allow its users to purchase Microsoft Fabric free.
> Contact your IT admin for more information.

Self-service purchase is disabled tenant-wide, so **both** Power BI Pro and Fabric free need a
request through CITZ (My Service Centre, or the
[JSM portal](https://citz-do.atlassian.net/servicedesk/customer/portal/3), quoting `c4b0a8`).

This is a **different gate** from the landing-zone policy, and conflating the two wastes a day.
`Deny-Fabric-Capacity` blocks the ARM capacity resource; this blocks licensing on the tenant side.
Power BI Pro creates no `Microsoft.Fabric/capacities` resource, so the policy never applied to it —
it is the purchase restriction that stops it.

Checking the licence list directly is also blocked: conditional access rejects the Azure CLI from an
unmanaged device, so `az rest` against Microsoft Graph fails whatever scope is requested.

The consequence for dashboards: anything portal-based (Azure Workbooks, Log Analytics) needs every
viewer to have Azure portal access plus Log Analytics Reader on the workspace. That is fine for the
dev team and wrong for EAO staff at large, which is the reason to pursue the licence rather than
settle. Swapping the visualisation layer later changes no query, no table and no ingest path.

## See also

- [[Architecture]] — what the application does with all this
- [[Search-and-Retrieval]] — AI Search, including its private-endpoint traps
- [[Azure-Environments]] — subscriptions, Bicep layout, cost
- [[BC-Gov-Azure-Landing-Zone]] — the platform rules behind most of the above
