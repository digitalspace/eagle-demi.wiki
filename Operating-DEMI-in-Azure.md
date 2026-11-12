# Operating DEMI in Azure

This page covers how to deploy and verify DEMI's Azure estate. Devbox access, probes and day-two
reads are [[Operating-DEMI-Data-Plane]]. What is deployed is [[Environment-Reality-and-Operational-Gotchas]];
subscriptions, Bicep and cost are [[Azure-Environments]].

## Deploy the API

The Flex app (`demi-api-fc-test`, `demi-api-fc-prod`) has no Kudu or SCM site. Every deploy is
`az functionapp deployment source config-zip`, which replaces the package whole, so nothing is
merged or pruned.

- **Test**: CI runs `config-zip` on every push to `main` under the API paths.
- **Prod**: `gh workflow run "Deploy DEMI to Azure production" --ref v<tag> -f version=v<tag>`.
- **By hand**:
  ```
  BUILD_ID="$(git describe --tags --always)-$(date -u +%H%M%S)" python3 scripts/package-api.py . /tmp/api.zip
  az functionapp deployment source config-zip -g <resource-group> -n <app-name> --src /tmp/api.zip
  ```
  `scripts/deploy-azure.sh` is frontend-only.

Verify a deploy landed:

- `GET /api/config` reports `BUILD_ID`, which `package-api.py` stamps into the package as
  `build-id.txt`, not an app setting. The old container keeps answering for about two minutes and
  would report a changed setting after a restart, so a setting proves a restart, not new code.
- `az functionapp function list -g <resource-group> -n <app-name>` lists `api` once the Flex host has
  synced triggers. The sync is asynchronous, so poll it: a successful `config-zip` does not mean
  triggers are live.

Traps:

- **Prune `dist` at the repo root only.** Pruning it at every depth strips `node_modules/**/dist`
  (for example `@mongodb-js/saslprep`), and the app then 500s on every request.
- **`src/scripts/` is runtime**: `src/controllers/db.js` and `wildfire.js` require it. Root
  `scripts/` is deploy tooling and is excluded. `test/scripts/package-api.test.js` pins both halves;
  mixing them up breaks the admin sync endpoints with an ENOENT that shows only in Azure.
- **Never ship `.env`** in the package.

## Deploy infrastructure

`scripts/deploy-infra.sh <env>` runs a what-if of the application layer. Flags go after `<env>`, in
any order:

- `--live` deploys instead of what-if.
- `--foundation` (with or without `--live`) includes the foundation layer too.
- Prod additionally needs `CONFIRM_PROD=yes` exported before `--live` is honoured.

Two layers, two module lists:

- **Foundation** — deployed only with `--foundation`: `identity`, `key-vault`, `cosmos-nosql`,
  `observability`, `audit-logs`, `foundry`, `ai-search`, `search-existing`, `apim`, `static-site`,
  `document-storage`, `document-intake`, `cost-budget`.
- **Application** — deployed on every run: `api-function-flex`, `devbox`, `secret-sync`,
  `availability`, `pdf-title-worker`, and the cost-reader role assignment.

**A change to any foundation module needs a `--foundation` run.** The script compares the commit of
the newest successful `infra-fnd-*` deployment against the working tree. If a foundation module
changed since then, or no such deployment exists, it refuses a `--live` application run and warns
on a what-if.

A change to `azure/main.bicep` or a `.bicepparam` file only warns.

An application-mode what-if lists the foundation's resources under "ignore", not as deletions,
because the application template does not manage them. A missing foundation resource fails the
application run with `ResourceNotFound` on its `existing` lookup.

**A new environment needs `--foundation --live` first**, then application runs after.

A failed Foundry module blocks `deploy-api-function-flex`, because the module's endpoint output never
resolves. Once the Foundry private endpoint is Approved, set `deployFoundryPrivateEndpoint=false` to
skip re-creating it.

### Name the optional secrets

`optionalSecretNames` in a param file lists the vault secrets the environment holds. The template
cannot see the vault, so a name states that the secret exists. `deploy-infra.sh` reads the list as
literal strings, so a name cannot contain `${environmentName}`.

| Secret left unnamed | Effect |
|---|---|
| `notify-api-key` | No eagle-notify push |
| `access-gate-password` | `POST /api/gate` answers 404 while the `public` config document has `ACCESS_GATE` false, as in prod, and 503 when it is true. The flag is set apart from the secret on purpose |
| `openshift-token-<env>`, plus `dev-openshift-token` on the nonprod vault, which also serves 6cdc9e-dev | No secret-sync app deploys (`syncNamespaces`) |

### Repoint audit rows

`analyticsDcrEndpoint` and `analyticsDcrImmutableId` send privileged-action audit rows to
`EagleAudit_CL` in `analytics-logs-<env>`; usage counters stay on DEMI's own rule. Existing
`DemiAudit_CL` rows cannot move, because the Logs Ingestion API overwrites a `TimeGenerated` older
than two days. They age out, and `analyticsWorkspaceCustomerId` lets `GET /admin/audit` read both.

### Apply a Cosmos indexing policy alone

`scripts/apply-cosmos-index.sh <test|prod> <container> [--live]` compares the indexing policy
declared for the container in `azure/modules/cosmos-nosql.bicep` with the live one on
`demi-cosmos-<env>`, and prints the diff. It is a dry run unless `--live` is given; prod `--live`
also needs `CONFIRM_PROD=yes`. Use it for an index-only change instead of a `--foundation --live`
run.

Cosmos rebuilds the index in the background, so queries on an added path may scan until it finishes.

## Deploy the PDF title worker

The worker is the Function app `demi-pdf-title-<env>`: Python 3.11 on Flex Consumption, defined in
`azure/modules/pdf-title-worker.bicep`. What it does to a PDF is [[PDF-Titles]].

- It has its own user-assigned identity and its own storage account. It does not use `demi-identity`.
- A timer runs `pdf-title/run.py` on `PDF_TITLE_SCHEDULE` (default every 10 minutes).
- It is a dry run unless `PDF_TITLE_LIVE` is `true`.
- `host.json` sets `functionTimeout` to 20 minutes. `PDF_TITLE_MAX_MINUTES` stops new rows from
  starting and must stay under 15; the host refuses a larger value or an unset one.
- `maximumInstanceCount` is 1.
- It calls the API at `DEMI_API_URL` with `DEMI_API_KEY`, a Key Vault reference to
  `pdf-title-worker-api-key`. Its identity can read only that secret ([[Secret-Sync]]).
- The module deploys when `deployPdfTitleWorker` is `true` and `pdf-title-worker-api-key` is in
  `optionalSecretNames`. Prod's param file sets both and sets `pdfTitleLive` to `true`.

The code is shipped by `azure-deploy-staging-pdf-title.yaml` ([[CI-Deploy-Workflows]]).

## Stream document downloads

`GET /api/documents/<id>/download?inline=1` sends the file from DEMI instead of redirecting to the
object store. The mode is described in [[ADR-011-Public-Read-Surface]]. Five settings control it.

| Setting | Where | Effect |
|---|---|---|
| `DOWNLOAD_STREAM_MAX_BYTES` | Function app setting, default `33554432` (32 MiB) | Largest single answer DEMI streams to a direct caller or a caller with a bearer token or API key, counted as `end - start + 1`. A whole file or an open-ended range over it gets the `302`. An anonymous request through the edge has no cap. `0` turns streaming off and sends every caller to the `302`, except an edge range that starts past byte 0, which still gets the `503`. |
| `DOWNLOAD_STREAM_MAX_CONCURRENT` | Function app setting, default `2` per instance | The direct pool: streams one instance serves at once for callers that are not anonymous requests through the edge. Past it these callers get the `302`. `0` means no limit. |
| `DOWNLOAD_STREAM_EDGE_MAX_CONCURRENT` | Function app setting, default `6` per instance | The edge pool: whole-file streams for anonymous requests through the edge (`X-Edge-Secret`), including `/demi/api/documents/<id>/download?inline=1`. Past it the answer is `503` with `Retry-After: 5`. `0` means no limit. A closed range of 8 MiB or less from Front Door takes no slot from either pool. |
| `enableHttpStream` | `api/index.js`, `app.setup({ enableHttpStream: true })` | The Functions host passes the response body through instead of buffering it. Ships with the API package. |
| `buffer-response="false"` | APIM policy on `forward-request` (`apim.bicep`) | APIM passes the body through. Needs a `--foundation` run of `deploy-infra.sh` (see "Deploy infrastructure"). |

An anonymous request through the edge gets the bytes, a `404` or a `503`, never the `302`; a type not shown inline goes as an attachment. Setting `DOWNLOAD_STREAM_MAX_BYTES=0` on the Function app, without a deploy, restores the `302`. Cached copies then stay at the edge for up to 5 minutes.

A reload recovers a `503` with `Retry-After: 5`. A sustained one with the edge pool full means raising `DOWNLOAD_STREAM_EDGE_MAX_CONCURRENT`; the causes are the `download-refused` reasons below.

A slow client holds a slot for the whole stream, so the pool size is the number of such clients one instance serves.

No Bicep parameter declares these settings, and `deploy-infra.sh` writes `appSettings` as a
whole collection, so the next run removes a value set by hand. To keep one, add it to the Bicep
parameters. Egress cost is in [[Azure-Environments]].

## Restart the API

1. `az functionapp restart` does not recycle the Node worker. Use `stop`, then `start`.
2. Never `stop` or `restart` while `State: Starting`. It cancels the incoming container and hands
   traffic back to the previous one.
3. A warm worker can serve the old build for minutes past the roughly 50-second cold start. Poll
   `BUILD_ID` until it flips rather than trusting the restart.

## Deploy the frontend

Test only. `scripts/deploy-azure.sh frontend` uploads the React bundle
with `az storage blob upload-batch` into `$web`. There is no zip, Kudu or deployment record to poll.
`FRONTEND_STORAGE_ACCOUNT` has no default, because the
account name carries a `uniqueString` suffix, and the script aborts without it.

Before uploading, the script asserts that the built `dist/env.js` keeps `API_LOCATION` empty
(same-origin `/api`, resolved through the gateway; see [[API-Gateway]])
and `configEndpoint` `true`. A bundle built for the wrong environment is never uploaded.

Three consequences:

- **Cache-Control is stamped per blob at upload time**, because `$web` cannot add a response header.
  Pass 1 uploads everything `no-store`, pass 2 re-uploads content-hashed extensions `immutable`, and
  pass 3 puts `env.js` back to `no-store`, since a stale copy points the browser at the wrong API.
- **Nothing is pruned.** A superseded `main-<hash>.js` is inert and costs fractions of a cent.
- **Publishing needs a data-plane role.** `az storage blob upload-batch --auth-mode login` requires
  **Storage Blob Data Contributor** on the account, assigned by `azure/modules/static-site.bicep`
  from `frontendUploaderPrincipalId`, the *object* id of the service principal. Website Contributor
  grants nothing on a storage account and gets a 403 at upload.

Static website hosting is a blob data-plane setting with no ARM property. Bicep rejects it with
`BCP037`, and a raw ARM template compiles and silently drops it. Run one idempotent command per
account:

```
az storage blob service-properties update --account-name <acct> --auth-mode login \
  --static-website --index-document index.html --404-document index.html
```

Without it, every blob uploads while the site 404s and the deploy output says nothing.

## Point Front Door at the frontend, and open CORS

1. Deploy the Front Door profile from `eagle-edge`, whose `Deploy edge` workflow runs on push to
   `main`. `demiFrontendWebHostName` in its `azure/main.test.bicepparam` is the DEMI origin.
   The endpoint hostname is `<name>-<hash>.<zone>.azurefd.net`, so read it from the profile's
   `edgeEndpointHostNames` output.
2. Put that hostname in `frontendHostName` in `azure/main.test.bicepparam` and redeploy. It feeds
   the API's `CORS_ORIGIN` app setting and the Flex app's platform `cors.allowedOrigins`, and both
   layers matter: the platform setting answers the preflight first. It is committed empty so that it
   fails **closed**: `src/http/router.js` then allows only `http://localhost:4200`.
3. Wait about three minutes. After ARM reports `Succeeded`, the platform CORS setting and the Front
   Door rule sets keep returning a hard error that looks like a failed deploy. Poll; a cache purge
   does not help.
4. Check the frontend in a browser with the console open. A `curl` header check passes while every
   API call is CORS-blocked.

During an origin change, list the old and the incoming host together in `frontendHostNames` and drop
the old one only once the old origin is gone.

The rule set is the only place the SPA fallback and the security headers exist: HSTS, CSP,
X-Content-Type-Options, X-Frame-Options, Referrer-Policy and Permissions-Policy. DEMI's CSP goes out
as `Content-Security-Policy-Report-Only`.

## Verify a deploy

CI runs the post-deploy check. The staging API workflow curls `https://<function default hostname>/health`
after the function registers. The eagle-demi-admin deploy curls the site through the **Front Door**
hostname, not `$web`, because the AFD rule set supplies the security headers and the origin fails them.

### Verify document streaming

After a deploy that touches the API, APIM or the edge, check a public document. After an edge
deploy, wait 10 minutes first: Front Door edges converge unevenly, and until they do some answer
404 for every document download. The id `5887d0df3fa55712b70aaf38` is a public PDF on test.

1. Fetch the file:
   ```
   curl -s -o /dev/null -D - "https://test.projects.eao.gov.bc.ca/demi-search/documents/5887d0df3fa55712b70aaf38/download?inline=1"
   ```
   Expect `200`, `Content-Type: application/pdf`, a `Content-Length`, a `Last-Modified` and
   `Cache-Control: public, max-age=300`. Never a `302` here: one means a bug, or
   `DOWNLOAD_STREAM_MAX_BYTES` is `0`. For a `503`, look for `download-refused` below.
2. Fetch a range:
   ```
   curl -s -o /dev/null -D - -H "Range: bytes=0-1023" "https://test.projects.eao.gov.bc.ca/demi-search/documents/5887d0df3fa55712b70aaf38/download?inline=1"
   ```
   Expect `206` and `Content-Range: bytes 0-1023/<size>`.
3. A second identical request through Front Door shows `X-Cache: TCP_HIT` once the edge route is
   deployed.

To see refused and whole-file streams, query `AppTraces` in workspace `demi-logs-<env>`:

```
AppTraces
| where tostring(Properties.evt) in ("download-whole", "download-refused")
| summarize n = count() by evt = tostring(Properties.evt), reason = tostring(Properties.reason), bin(TimeGenerated, 1d)
```

`download-refused` is a `503`. Its `reason` is `slot` (pool full), `stat` (the store stat failed, or
no ETag or date) or `open` (the store read failed or sent no bytes in 10 seconds). A credentialed
caller's piece past byte 0 shows `cap` or `off`.

`download-whole` is a stream outside Front Door's pieces: a request that bypassed the range fetching,
or an anonymous `/demi/api` request. The `302` log lines say `over the stream cap` or `streams open`
and carry `edge`, `ranged` and `anonymous`.

### Count views and egress

In the Front Door log workspace, `AzureDiagnostics` holds one row per request:

```
AzureDiagnostics
| where Category == "FrontDoorAccessLog"
| where requestUri_s has "/demi-search/documents/" and requestUri_s has "inline=1"
| summarize requests = count(), bytes = sum(tolong(responseBodyBytes_s)) by bin(TimeGenerated, 1d), cacheStatus_s
```

`cacheStatus_s` separates edge hits from requests that reached DEMI. `DemiEventsHourly_CL` counts only the latter, so the full view count comes from this Front Door log.

To read `document.download` events, query `DemiEventsHourly_CL` in workspace `demi-audit-<env>`,
as `GET /admin/analytics` does. `DemiEvents_CL` is an Auxiliary-plan table and `summarize` over it
returns 0 rows.

## Log caps and alerts

- **Daily cap**: `demi-logs-<env>` stops collecting at 2 GB a day in prod and 0.5 GB elsewhere, until its own reset hour (not midnight UTC). That also silences the audit-drop alert.
- **Quota alert**: `demi-logs-quota-<env>` fires at 80% of the cap over a rolling 24 hours. The caps are sized against `budgetAmount`: 1 GB a day at about $2.76/GB is $83 a month.
- **Chunk ingest failures**: `demi-chunk-ingest-failures-<env>` fires on 5 or more `chunk write incomplete`, `chunk ingest rejected` or `Chunk ingest failed` lines (from `src/controllers/nosql/document.js`) in an hour, checked every 15 minutes. It names the cause of an RU burn that `demi-cosmos-ru-<env>` sees only as cost.

## CI/CD

Every workflow, its trigger, identity and Azure roles is [[CI-Workflows]]. How a version is cut,
tagged and shipped to production is [[Release-Process]].

A merge to `main` redeploys test and restarts the Flex app container. A detached job inside the
container dies with the restart; a devbox job survives, because it runs on a separate VM. Resume a
killed in-container job from its checkpoint.

Infrastructure has no CI path: `scripts/deploy-infra.sh` is hand-run (see "Deploy infrastructure").

## See also

- [[BC-Gov-Azure-Landing-Zone]]: the platform rules
- [[Secret-Sync]]: Key Vault and the secret names
