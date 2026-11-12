# Operating DEMI in Azure

This page covers how to deploy and verify DEMI's Azure estate. Devbox access and probes are
[[Operating-DEMI-Data-Plane]]. What is deployed is [[Environment-Reality-and-Operational-Gotchas]];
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
  `scripts/deploy-azure.sh` is frontend-only; it does not deploy the API.

Verify a deploy landed:

- `GET /api/config` reports the `BUILD_ID` that `package-api.py` stamped into the package. It is the
  only signal that the deployed code is answering.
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

Deployment names carry the layer and the commit: `infra-fnd-<sha>-<hhmmss>` for a foundation run,
`infra-app-<sha>-<hhmmss>` for an application run.

An application-mode what-if lists the foundation's resources under "ignore", not as deletions,
because the application template does not manage them. A missing foundation resource fails the
application run with `ResourceNotFound` on its `existing` lookup.

**A new environment needs `--foundation --live` first**, then application runs after.

ARM deployment duration, measured 2026-09-18 with `az deployment group show --query
properties.duration`: a foundation run takes about 4 min and an application run about 20 s, on test
and prod. The script's first step dominates wall-clock time. It starts the devbox VM and lists Key
Vault secret names through a run-command, which took about 2 min on test and about 33 min on prod.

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
- A timer runs `pdf-title/run.py` on the schedule in `PDF_TITLE_SCHEDULE`, default every 10 minutes
  (`0 */10 * * * *`).
- It is a dry run unless `PDF_TITLE_LIVE` is `true`.
- `host.json` sets `functionTimeout` to 20 minutes. `PDF_TITLE_MAX_MINUTES` stops new rows from
  starting and must stay under 15; the host refuses a larger value or an unset one.
- `maximumInstanceCount` is 1.
- It calls the API at `DEMI_API_URL` with `DEMI_API_KEY`, a Key Vault reference to
  `pdf-title-worker-api-key`. Its identity can read only that secret ([[Secret-Sync]]).
- The module deploys when `deployPdfTitleWorker` is `true` and `pdf-title-worker-api-key` is in
  `optionalSecretNames`. Prod's param file sets both and sets `pdfTitleLive` to `true`.
- It runs as `demi-pdf-title-test` and `demi-pdf-title-prod`. Prod settings are in [[PDF-Titles]].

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

An anonymous request through the edge is never redirected. It gets the bytes, a `404` for a missing
file, or a `503`. A file whose type is not shown inline is sent as an attachment. The only way back
to the `302` is `DOWNLOAD_STREAM_MAX_BYTES=0`, set on the Function app without a deploy. After
that, cached copies stay at the edge for up to 5 minutes. An edge range that starts past byte 0 still
gets the `503`.

A `503` with `Retry-After: 5` has three causes: the store could not be read or sent no bytes within
10 seconds, the edge pool is full, or the object has no ETag or modification date. A ranged piece
from a credentialed caller that starts past byte 0 also gets the `503` where the `302` would have
been sent. A reload recovers it. A sustained `503` with the edge pool full means raising
`DOWNLOAD_STREAM_EDGE_MAX_CONCURRENT`.

On test, a 119 MB file streamed whole to a slow client for 291 seconds through APIM and the edge
without being cut. A slow client holds a slot for that long, so the pool size is the number of such
clients one instance serves at once.

No Bicep parameter declares these settings, and `deploy-infra.sh` writes `appSettings` as a
whole collection, so the next run removes a value set by hand. To keep one, add it to the Bicep
parameters. Egress cost is in [[Azure-Environments]].

## Restart the API

1. `az functionapp restart` does not recycle the Node worker. Use `stop`, then `start`.
2. Never `stop` or `restart` while `State: Starting`. It cancels the incoming container and hands
   traffic back to the previous one.
3. A warm worker can serve the old build for minutes past the roughly 50-second cold start. Poll a
   discriminator until it flips rather than trusting the restart.

## Deploy the frontend

Test only; there is no prod frontend. `scripts/deploy-azure.sh frontend` uploads the React bundle
with `az storage blob upload-batch` into `$web`. There is no zip, Kudu or deployment record to poll.
A blob PUT is live when it returns. `FRONTEND_STORAGE_ACCOUNT` has no default, because the
account name carries a `uniqueString` suffix, and the script aborts without it.

Before uploading, the script asserts that the built `dist/env.js` keeps `API_LOCATION` empty
(same-origin `/api`, resolved through the gateway; see [[API-Gateway]])
and `configEndpoint` `true`. A bundle built for the wrong environment is never uploaded.

Three consequences:

- **Cache-Control is stamped per blob at upload time**, because `$web` cannot add a response header.
  Pass 1 uploads everything `no-store`, pass 2 re-uploads content-hashed extensions `immutable`, and
  pass 3 puts `env.js` back to `no-store`, since a stale copy points the browser at the wrong API.
- **Nothing is pruned.** A blob upload does not merge into the previous deploy, so a superseded
  `main-<hash>.js` is inert and costs fractions of a cent.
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

Without it, every blob uploads while the site 404s and the deploy output says nothing. The
eagle-demi-admin deploy workflow catches this by curling the site through Front Door after upload.

## Point Front Door at the frontend, and open CORS

1. Deploy the Front Door profile from `eagle-edge`, whose `Deploy edge` workflow runs on push to
   `main`. `demiFrontendWebHostName` in its `azure/main.test.bicepparam` is the DEMI origin.
   The endpoint hostname is `<name>-<hash>.<zone>.azurefd.net`. Azure assigns the hash and the zone,
   so read the hostname from the profile's `edgeEndpointHostNames` output.
2. Put that hostname in `frontendHostName` in `azure/main.test.bicepparam` and redeploy. It feeds
   the API's `CORS_ORIGIN` app setting and the Flex app's platform `cors.allowedOrigins`. It is
   committed empty so that it fails **closed**: `src/http/router.js` falls back to an allowlist of
   only `http://localhost:4200`, and the frontend breaks visibly instead of the API reflecting
   every origin.
3. Wait about three minutes. After ARM reports `Succeeded`, the platform CORS setting and the Front
   Door rule sets keep returning a hard error that looks like a failed deploy. Poll instead of
   judging the first check; a cache purge does not help.
4. Check the frontend in a browser with the console open. A `curl` header check passes while every
   API call is CORS-blocked.

Both CORS layers matter: the platform `cors` collection answers the preflight first, so setting only
`CORS_ORIGIN` is not enough.

During an origin change, list the old and the incoming host together in `frontendHostNames` and drop
the old one only once the old origin is gone.

The rule set is the only place the SPA fallback and the security headers exist: HSTS, CSP,
X-Content-Type-Options, X-Frame-Options, Referrer-Policy and Permissions-Policy. DEMI's CSP goes out
as `Content-Security-Policy-Report-Only`.

## Verify a deploy

CI runs the post-deploy check.

- The staging API workflow curls `https://<function default hostname>/health` after the function
  registers.
- The eagle-demi-admin deploy curls the site through Front Door. It uses the **Front Door**
  hostname, not `$web`. The security headers come from the AFD rule set, so the origin fails them.
- `/api/config` returning 200 proves nothing about a build, because every build answers it.
  `/api/search/summary` tells builds apart: **404** before the summariser, **401** once it exists.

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
   `DOWNLOAD_STREAM_MAX_BYTES` is `0`. A `503` with `Retry-After: 5` means the store could not be
   read or the edge pool is full; look for `download-refused` below.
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

`download-refused` is a `503`. Its `reason` is `slot` (pool full), `stat` (the store stat failed or
the object has no ETag or date) or `open` (the store read failed or sent no bytes in time). A
credentialed caller's piece past byte 0 can also show `cap` or `off`.
`download-whole` is a stream outside Front Door's pieces: a request that bypassed the range
fetching, or an anonymous `/demi/api` request. The `302` log lines say `over the stream cap` or
`streams open` and carry `edge`, `ranged` and `anonymous`.

### Count views and egress

In the Front Door log workspace, `AzureDiagnostics` holds one row per request:

```
AzureDiagnostics
| where Category == "FrontDoorAccessLog"
| where requestUri_s has "/demi-search/documents/" and requestUri_s has "inline=1"
| summarize requests = count(), bytes = sum(tolong(responseBodyBytes_s)) by bin(TimeGenerated, 1d), cacheStatus_s
```

`cacheStatus_s` separates edge hits from requests that reached DEMI. A hit never reaches DEMI, so
`DemiEventsHourly_CL` counts origin fetches only. Once the edge route serves documents, the full
view count comes from this Front Door log.

To read `document.download` events, query `DemiEventsHourly_CL` in workspace `demi-audit-<env>`,
as `GET /admin/analytics` does. `DemiEvents_CL` is an Auxiliary-plan table and `summarize` over it
returns 0 rows.

## Data plane access and day-two tasks

Devbox access, probes, the Functions dispatcher, audit, analytics and cost reads, and the prod
search flip are in [[Operating-DEMI-Data-Plane]].

## CI/CD

Every workflow, its trigger, identity and Azure roles is [[CI-Workflows]]. How a version is cut,
tagged and shipped to production is [[Release-Process]].

A merge to `main` redeploys test and restarts the Flex app container. A detached job inside the
container dies with the restart; a devbox job survives, because it runs on a separate VM. Resume a
killed in-container job from its checkpoint.

Infrastructure has no CI path: `scripts/deploy-infra.sh` is hand-run (see "Deploy infrastructure").

## See also

- [[BC-Gov-Azure-Landing-Zone]]: the platform rules behind most of the above
- [[Secret-Sync]]: Key Vault and the secret names the Function apps read
