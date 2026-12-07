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

The `Infrastructure` workflow (`infra.yaml`) deploys the Bicep. Triggers, layers, the preflight, optional secrets and index-only changes are on [[Deploying-DEMI-Infrastructure]].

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
| `buffer-response="false"` | APIM policy on `forward-request` (`apim.bicep`) | APIM passes the body through. Needs an infra run with the `foundation` input on (see [[Deploying-DEMI-Infrastructure]]). |

An anonymous request through the edge gets the bytes, a `404` or a `503`, never the `302`; a type not shown inline goes as an attachment. Setting `DOWNLOAD_STREAM_MAX_BYTES=0` on the Function app, without a deploy, restores the `302`. Cached copies then stay at the edge for up to 5 minutes.

A reload recovers a `503` with `Retry-After: 5`. A sustained one with the edge pool full means raising `DOWNLOAD_STREAM_EDGE_MAX_CONCURRENT`; the causes are the `download-refused` reasons below.

A slow client holds a slot for the whole stream, so the pool size is the number of such clients one instance serves. A 119 MB PDF streamed whole through the Front Door edge to a client capped at about 373 KB/s took 328 seconds with no cut (measured 2026-11-12 on test). Front Door fetches the origin in ranges of 8 MiB or less, so no request into the Function runs long enough to hit the ~230 s platform limit.

No Bicep parameter declares these settings, and an infra apply writes `appSettings` as a
whole collection, so the next apply removes a value set by hand. To keep one, add it to the Bicep
parameters. Egress cost is in [[Azure-Environments]].

### Store sync and the flip to Azure

DEMI keeps two full copies of the documents: NRS and the Azure documents account ([[Architecture]], "The documents account"). `STORAGE_BACKEND` picks the one DEMI reads and writes. Two timers copy between them in both directions, whichever backend is set, so NRS stays whole for eagle-api and rollback stays possible.

| Timer | Setting | Param | Schedule in the param files | Covers |
|---|---|---|---|---|
| `storeSync` | `STORE_SYNC_SCHEDULE` | `storeSyncSchedule` | every 5 minutes | Rows whose `_ts` moved in the last 2 hours. Each row's `s3Key`, plus `pdf-title-backup/<s3Key>` when the row has a `pdfTitle`. A 4-minute budget |
| `storeSyncFull` | `STORE_SYNC_FULL_SCHEDULE` | `storeSyncFullSchedule` | daily, 02:30 UTC | Every key listed on NRS, in the documents container and in the sync records. A 25-minute budget |

`api/index.js` registers a timer only when its setting is set. The schedule is UTC, because no `WEBSITE_TIME_ZONE` is set. Both param files set both schedules, and the Bicep writes them as app settings. An infra apply only changes settings, so the timers appear after the next API deploy or restart. `STORAGE_BACKEND` is `minio` in test and prod.

The prefixes `zips/` and `DO_NOT_DELETE_restic_backup/` are never synced. A key left over when the budget ends counts as `deferred`, and the next pass retries it.

Which way a key copies is not decided by clocks. Each key has a zero-byte record in the container `sync-state-<env>`, and a pass compares each side with it.

The metadata holds `azuremd5` and `nrsetag`, the checksum and ETag when the key last synced. It also holds `origin`, the side that first held the key (`nrs` or `demi`). The record has its own container because a write on a document blob would add a version and change its ETag.

| State | Action (counter) |
|---|---|
| Both sides match the record | None (`present`) |
| NRS changed since the record | NRS to Azure (`toAzure`) |
| Azure changed, or there is no record and the primary is `azure` | Azure to NRS (`toNrs`) |
| Both changed | No write (`conflict`) |
| On Azure only, no record | Azure to NRS (`toNrs`) |
| On NRS only, no record, or `origin=nrs` | NRS to Azure (`toAzure`) |
| In Azure only, record present, key not a backup | eagle-api deleted it on NRS. Nothing is copied back and Azure keeps the bytes (`nrsDeleted`) |
| In Azure only, record present, key under `pdf-title-backup/` | The Azure backup is deleted with the record (`azureRemoved`) |
| On NRS only, record present, key a backup or `origin=demi` | The NRS object is deleted with the record (`nrsRemoved`) |
| On both sides, no record, primary is `minio` | NRS wins: the record is written when the bytes match, otherwise NRS is copied to Azure |

Four more rules apply:

- A conflict is never resolved by the sync. It can happen when DEMI writes one key on both stores before a pass runs, so drain PDF titles before a flip.
- A key whose row holds a PDF title `lease` or `inFlight` is skipped (`held`), because the bytes may be about to change.
- A copy to Azure also queues extraction for the key's rows that are not extracted yet.
- A key with no Content-MD5 on Azure is read once to compute it (`noMd5`).

A restore of an original (`restore-originals` or a title copy-back) rewrites the key on the primary store only. The next pass sends the restored bytes to the other side.

Sync-out to eagle-api first checks that the object is in NRS, because eagle-api answers `/document/stored` with 400 for a key it cannot find. A key only in Azure is copied to NRS first. When that copy fails, the sync-out message retries and nothing is posted.

**Read the pass summary.** Each pass logs one line:

```
[store-sync] pass=full rows=<n> keys=<n> nrsObjects=<n> nrsBytes=<n> azureObjects=<n> azureBytes=<n> present=<n> toAzure=0 toNrs=0 nrsDeleted=0 nrsRemoved=0 azureRemoved=0 conflict=0 held=0 noMd5=0 deferred=0 failed=0
```

`pass` is `recent` or `full`. `rows` and `keys` count the Cosmos rows read and the keys synced. The rest are the counters named in the table, plus `held`, `noMd5` and `deferred` above. The line always ends in `failed`, because the alert reads it.

The alert `demi-store-sync-<env>` fires when no `pass=full` summary line arrives in 26 hours. It also fires when a line in the last 2 hours has `failed` or `conflict` above 0. It mails through the action group `demi-alerts-<env>`.

The alert deploys only when the param `deployStoreSyncAlert` is `true`. Turn it on per environment, after that environment logs its first `pass=full` line, because with no timer the missing full-pass line fires the alert every hour. It defaults to `false`, and neither param file sets it.

#### Bulk load into the documents account

The first fill of the documents account uses `backup-originals.js copy`, run on the devbox, with the settings and steps of "Run a backup" in [[Document-Backup]].

Give it the documents account and container, tier Hot and the record container. Run it as the devbox's own identity, the API identity, not the backup writer. That identity already holds Storage Blob Data Contributor on `documents-<env>` and `sync-state-<env>`, so no extra grant is needed.

```
node src/scripts/backup-originals.js copy --bucket <bucket> --account <documents account> --container documents-<env> --tier Hot --sync-state sync-state-<env> --bucket-list bucket.jsonl --rows rows.jsonl --exclude-prefix DO_NOT_DELETE_restic_backup/ --exclude-prefix zips/
```

Run it without `--live` first and compare `planned` with the bucket list minus the excluded prefixes. A live run writes one record per copied key with `origin=nrs`, and its summary line ends in `failed=0` when the copy is whole. Rerun to resume.

#### Flip to Azure

The param files set `storageBackend = 'minio'` until the flip. Do the flip as an infra apply ([[Deploying-DEMI-Infrastructure]]), never by an app-setting edit alone, because the next apply resets a hand-set value.

1. Wait for two daily full passes in a row where the second ends `toAzure=0 toNrs=0 conflict=0 noMd5=0 deferred=0 failed=0`. Object and byte counts must match once the excluded prefixes and the `nrsDeleted` keys are taken out.
2. Drain PDF titles: no row has a `pdfTitle` with `lease` or `inFlight`. A lease open at the flip carries an NRS ETag and fails its check.
3. Wait for one more daily full pass after the drain. It must end `toAzure=0 toNrs=0 conflict=0 held=0 deferred=0 failed=0`.
4. Set `storageBackend = 'azure'` in the environment's param file and apply infra.
5. Watch Front Door 503s for the first hours. Bulk zip links issued before the flip stop working, so users ask again. The public `ETag` header changes once, so caches revalidate once.

After the flip the timers keep NRS level by copying DEMI's writes to it.

#### Roll back to NRS

1. Wait for two daily full passes. The second must end `toNrs=0 deferred=0 failed=0`. This puts DEMI's recent writes and every `pdf-title-backup/` key on NRS, so a restore after the rollback finds its backup.
2. Set `storageBackend = 'minio'` and apply infra. In an emergency, edit the `STORAGE_BACKEND` app setting, then stop and start the app. The next infra deploy overwrites that value unless the param matches.
3. After the rollback, the next full pass copies to Azure only the keys written during the rollback.

## Check centre certificates

The timer `centreSslRun` checks the certificates in the eagle-centre service inventory ([[Centre-Access-Model]] § Centre service inventory). One run reads the certificate of every host an active URL uses, 8 hosts at a time. It stores each result and sets `lastChecked` to the check time, then mails the notices that are due.

The schedule is `CENTRE_SSL_CHECK_SCHEDULE` (param `centreSslCheckSchedule`), in UTC. `api/index.js` registers the timer only when it is set, so an empty value means no timer. Both settings are in the table in [[Azure-Environments]] § eagle-centre settings. As with the store-sync timers, an infra apply changes the setting and the timer appears after the next API deploy or restart.

Two runs never overlap. A run takes the lease `ssl-run`, a row in the `serviceInventory` container, for 30 minutes and releases it at the end. A run that finds a live lease checks nothing and logs `lease=skipped`.

**Read the run summary.** A run that gets as far as the lease check logs one line, also when it skips:

```
[demi-api] centre ssl run checked=<n> failed=<n> due=<n> sent=<n> mailFailed=<n> lease=<taken|skipped>
```

- `checked`: certificates attempted, failed ones included.
- `failed`: part of `checked`, not an addition to it: certificates whose check ended in an error, plus results that could not be saved.
- `due`: notices due across all certificates, before any recipient is looked at.
- `sent`: recipients whose mail eagle-notify accepted.
- `mailFailed`: recipients whose mail failed.

A recipient with nothing new to send counts in neither `sent` nor `mailFailed`.

When the lease cannot be taken because the read or write fails, no summary line is written. An error in the run itself is logged after the summary. In both cases `api/index.js` logs `[centre-ssl-run] run failed` with the error text, so search for that line when the summary is missing.

Mail is off until all of these are set:

- `CENTRE_SSL_RECIPIENTS` (param `centreSslRecipients`): comma-separated addresses. Empty means no mail, and `due` is still counted.
- `DEMI_CENTRE_MAIL` set to `true` (param `centreMail`). Any other value logs `centre mail off` and sends nothing.
- `NOTIFY_API_BASE` (param `notifyApiBase`) and the centre read client, `DEMI_CENTRE_KC_READ_CLIENT_ID` with its secret (param `centreKcReadClientId`). Without them the send fails.

Each recipient gets one mail with all their pending notices. Only the answer 202 from eagle-notify counts as sent, and a sent notice is recorded so the next run does not send it again.

Each mail result is logged as `[demi-api] centre mail <sent|off|failed> template=centre-ssl-renewal status=<code>`. `status=0` is logged for every `off` result and for any error before or during the call: a missing `NOTIFY_API_BASE` or read client, a failed Keycloak token request, or no answer from eagle-notify. The error text attached to the line tells these apart.

Which notices are due comes from `CENTRE_SSL_NOTICE_DAYS` (default `60,30,14,7,1`, days before expiry) and `CENTRE_SSL_FAILING_NOTICE_HOURS` (default 24, how long a check must fail before a notice). Hosts under `CENTRE_SSL_PLATFORM_DOMAINS` (default `devops.gov.bc.ca`, the host itself or any subdomain) never get a notice, so `due=0` for such a host is expected.

In the param files, test sets the schedule to `0 0 13 * * *`, daily at 13:00 UTC, and sets no recipients. Prod sets neither, so it has no timer. Neither file sets `centreMail`.

## Restart the API

1. `az functionapp restart` does not recycle the Node worker. Use `stop`, then `start`.
2. Never `stop` or `restart` while `State: Starting`. It cancels the incoming container and hands
   traffic back to the previous one.
3. A warm worker can serve the old build for minutes past the roughly 50-second cold start. Poll
   `BUILD_ID` until it flips rather than trusting the restart.

The site update strategy decides what a deploy or an app-setting change does to traffic.

- **`Recreate`** is the platform default. It restarts every instance at once and gives about a minute of 5xx.
- **`RollingUpdate`** replaces instances in batches while the others keep serving.
- **Set by Bicep**: `api-function-flex.bicep` sets `RollingUpdate` (`siteUpdateStrategy` under `functionAppConfig`), so an infra apply carries it.
- **Set by hand**, for an environment without that apply (az CLI 2.87.0 or later):
  ```
  az functionapp update-strategy config set -g <resource-group> -n <app-name> --type RollingUpdate
  az functionapp update-strategy config show -g <resource-group> -n <app-name>
  ```
- **Per environment**: test (`c4b0a8-test-rg`) and prod (`rg-demi-prod`) both run `RollingUpdate`, set by hand with the command above.

On test under `RollingUpdate`, a deploy with the app idle, a deploy under load, and an app-setting
add and remove each left no failed `/health` request on a one-per-second probe. Setting the strategy
caused none either. Microsoft documents that an app on one instance can see a brief gap; the test showed none.

Under `RollingUpdate`, old and new builds answer side by side for a few minutes. There is no
automatic rollback. The only signal of which build answers is `BUILD_ID` from `/config`; repeat the
request until it is stable.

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
X-Content-Type-Options, X-Frame-Options, Referrer-Policy and Permissions-Policy. DEMI's CSP is
enforced (`cspReportOnly: false` in `eagle-edge` `azure/main.bicep`), so a host the SPA calls must be in
its `connect-src`: notify-api, DataBC and Esri tiles, Keycloak, App Insights and the NRPTI API, which the Project
details screen reads from the browser.

## Verify a deploy

CI runs the post-deploy check. The staging API workflow curls `https://<function default hostname>/health`
after the function registers.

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
caller's piece past byte 0 shows `cap` or `off`. Before a `stat` refusal, a stat that timed out or
reset is tried once more and logs a `stream stat retry` line, found with
`AppTraces | where Message contains "stream stat retry"`.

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
- **Chunk ingest failures**: `demi-chunk-ingest-failures-<env>` fires on 5 or more `chunk write incomplete`, `chunk ingest rejected` or `Chunk ingest failed` lines (from `src/controllers/nosql/document.js` and `src/domain/document-ingest.js`) in an hour, checked every 15 minutes. It names the cause of an RU burn that `demi-cosmos-ru-<env>` sees only as cost.

## CI/CD

Every workflow, its trigger, identity and Azure roles is [[CI-Workflows]]. How a version is cut,
tagged and shipped to production is [[Release-Process]].

A merge to `main` redeploys test and restarts the Flex app container. A detached job inside the
container dies with the restart; a devbox job survives, because it runs on a separate VM. Resume a
killed in-container job from its checkpoint.

`infra.yaml` deploys infrastructure; a merge to `main` that touches `azure/**` runs its what-if on test, then applies when `INFRA_APPLY` is `true` on `test-infra` (see [[Deploying-DEMI-Infrastructure]]).

## See also

- [[BC-Gov-Azure-Landing-Zone]]: the platform rules
- [[Secret-Sync]]: Key Vault and the secret names
