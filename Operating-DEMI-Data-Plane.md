# Operating the DEMI Data Plane

This page covers day-two work against the private Cosmos and Search data planes: devbox access,
probes, the Functions dispatcher, audit, analytics and cost reads, and the prod search flip.
Deploying and verifying the Azure estate is [[Operating-DEMI-in-Azure]].

## Reach the data plane

Cosmos and AI Search are private-endpoint-only and keyless, so anything touching them has to run
inside the network, as the API's own identity. In test that route is the devbox VM
`demi-devbox-test`: `scripts/demi-devbox.sh run --env test -- '<command>'` starts the VM if needed,
waits for its VM agent, and runs `sudo -u demi /usr/local/bin/demi-run '<command>'` through
run-command. `demi-run` logs in as the UAMI, exports `COSMOS_ENDPOINT`/`SEARCH_ENDPOINT`/etc, and
execs the command as one process. The script needs `az` on your machine, and `jq` unless
`DEVBOX_RUNNER` is set. Deallocate the VM after.

Interactive sessions go through Bastion (`bastion-test`, Developer SKU: portal browser shell only,
no native client or `scp`). The full recipe, including where the output goes and the storage roles
it needs, is in the repo README's "Running anything against the database".

Flex Consumption has no Kudu and no SSH. Prod has the same devbox route: `demi-devbox-prod` (Bastion
`bastion-prod`, keypair in `demi-kv-prod`).

Devbox VMs run B2s, because the prod landing zone installs Defender, AzureMonitor and ChangeTracking
extensions, and on a B1s that install wedges the VM agent so `run-command` dies. A killed
`run-command` wedges the agent the same way; `az vm redeploy` clears it.

Prefer an API endpoint over out-of-band database access where one exists. `GET /admin/index-progress`
issues no container query at all, so it answers when `/db/stats` counts are timing out.

After any deploy touching `azure/search/` or search code, run the index drift check:
`scripts/demi-devbox.sh drift --env <env>` runs `apply-search-definitions.js --check` on the devbox
under a temporary Search Service Contributor grant and exits 1 when a committed field is missing
from a live index — the failure class that is otherwise invisible until a query names the field
and 400s. The repo README documents the underlying command. `GET /health/search-schema` checks the
same thing over HTTP, unauthenticated, without touching the devbox: 200 means every live index can
answer what the app asks; 503 names the index and the missing field. Outage response, the fix
(`demi-devbox.sh apply`) and rollback: [Runbook-Search-Outage](https://github.com/digitalspace/eagle-demi/blob/main/docs/runbook-search-outage.md).

`scripts/with-search-admin.sh` grants the app identity Search Service Contributor at the search
service scope for one command. It revokes the role on exit, also after a failure or Ctrl-C.

The grant is temporary because that identity also runs the internet-facing API. A standing grant
would let a bug or compromise there delete an index.

An ABAC (attribute-based access control) condition on the Owners group of management group `c4b0a8` denies role-assignment write and delete for six privileged roles. Search Service Contributor is not one of them, so the grant and its revoke both pass.

`drift` is one run command. `apply` is three or four, one per phase, because each call is a 20-45 s
ARM round trip and per-index writes loop inside one payload:

- dry run
- index and data source PUTs in one call
- indexer reset, run and wait
- a pre-create call, only when `--datasources` names a data source that does not exist yet

The wait for the indexer reset runs on the devbox (`src/scripts/reset-and-run-indexers.js`), not as
a poll from the workstation. A running execution shows only in `lastResult`; `executionHistory`
lists finished runs, and the script reads both.

The script refuses to reset while `lastResult` shows a running execution (`DEMI_BUSY`). Wait for the run to end, then start the script again.

After the reset it waits up to 60 s for an execution that straddles it, because that run writes its old high-water mark back and undoes the reset. A retry that resets again first waits until no execution runs.

A run command queues behind any extension the VM agent is still working through. Before its first
remote call, and again after each `apply` prompt, `demi-devbox.sh` waits up to 20 minutes
(`DEVBOX_READY_TIMEOUT`) until the agent is `Ready` and no extension or handler is transitioning,
creating, updating or deleting.

Failed and `NotReady` extensions are listed and not waited on; the prod ChangeTracking-Linux handler
sits at `NotReady/1011`. On timeout the script exits 1 and names the agent status and the busy
extensions.

**Run-command output is capped at 4 KB and a run at 90 minutes** in the default mode,
`az vm run-command invoke`. That is why `reset-and-run-indexers.js` logs one `DEMI_POLL` line every
4th tick.

`DEVBOX_RUN_MODE=managed` writes output to append blobs in container `devbox-run-output` on the
`demifc*` storage account instead, through a user-delegation SAS. The SAS carries only the blob roles
of the operator's own `az` login. Each operator therefore needs, granted by hand:

- Storage Blob Data Contributor on the container
- Storage Blob Delegator on the storage account, unless they already have Owner or Contributor over it

With Reader the VM gets `403 AuthorizationPermissionMismatch`. The container is declared in
`azure/modules/api-function-flex.bicep`.

## Probe a change

- **Take the baseline before the change.** "Answers in seconds" is not a result if the old build also
  answered in two.
- **One output file per probe.** A timed-out `curl` does not rewrite its `-o` file, so a shared file
  makes the next probe re-read the previous answer.
- **Pick probes where the competing explanations predict different answers.** A probe that cannot
  fail proves nothing.
- **An ACL probe needs a record the caller must not see.** Comparing anonymous and privileged counts
  proves nothing when every record is public and both pages are capped. Create a throwaway record
  with `read: [sysadmin, staff, demi-admin]`, expect 0 anonymous and 1 privileged, then delete it.
- **A fallback probe needs a nonsense term.** The Cosmos fallback ignores keywords and returns the
  head of the corpus, so a common word returns rows either way. A nonsense term returns nothing when
  search is healthy and rows when it has fallen back.

## Write code against the Functions dispatcher

The Functions HTTP trigger (`api/index.js`, dispatched by `src/http/router.js`) always returns a
single `HttpResponseInit` — never a 304, never a streamed response, never platform-level
`compression()` output. Strip conditional headers and buffer static files instead of relying on
either.

## Read audit, analytics and cost

`GET /admin/audit`, `GET /admin/analytics` and `GET /admin/cost` on `demi-api` answer under a
`sysadmin`, `staff` or `demi-admin` role, with no Azure portal access. No screen shows them: call them with curl.

Each answers 503 while its app setting is empty. `/admin/cost` also answers 503 while Azure
rate-limits the query and no cached figure exists, and it caches one hour per API instance. The
settings are in [[Environment-Reality-and-Operational-Gotchas]], and what each table holds is in
[[ADR-008-Audit-and-Usage-Analytics-Store]].

### Bytes per client

Use this to find who pulled how much during a bulk scrape. The Front Door log ends at the 302, so
it has no byte counts.

`DemiEvents_CL` cannot be queried directly. It is on the Auxiliary plan, and a direct query returns
no rows. Read the hourly rollup `DemiDownloadsHourly_CL` instead. The summary rule
`demi-downloads-hourly` writes one row per document per hour, with `Downloads` and `Bytes`. `Bytes`
is the sum of `Detail.bytes` on the `document.download` events, which is the file size recorded on
the document.

1. Open the `demi-audit-<env>` workspace in the portal, under Logs.
2. Run the query below, with `test` swapped for the environment. It joins the rollup with the Front
   Door access log in `eagle-logs-<env>` on document id and hour.

```kusto
let perDownload = DemiDownloadsHourly_CL
  | where Downloads > 0 and isnotnull(Bytes)
  | project Hour = _BinStartTime, DocumentId, BytesEach = Bytes / Downloads;
workspace('eagle-logs-test').AzureDiagnostics
| where Category == 'FrontDoorAccessLog' and requestUri_s has '/download'
| where httpStatusCode_s in ('200', '302')
| extend DocumentId = extract(@'/documents/([^/?]+)/download', 1, requestUri_s),
         Hour = bin(TimeGenerated, 1h)
| join kind=inner perDownload on Hour, DocumentId
| summarize Downloads = count(), Bytes = sum(BytesEach) by Day = bin(Hour, 1d), clientIp_s
| top 50 by Bytes
```

The result is an estimate. It uses the recorded file size, not the bytes sent. A download with no
recorded size adds nothing to `Bytes`. `clientIp_s` follows `X-Forwarded-For` when the caller sends
one; `socketIp_s` is the address Front Door accepted the connection from.

## Import the centre inventory

`src/scripts/import-centre-inventory.js` loads EPIC.centre's application URLs, certificates and sent notices into `serviceInventory`. It writes to Cosmos, so run it where the data plane is reachable, as in "Reach the data plane" above.

```
node src/scripts/import-centre-inventory.js --dir <dir> [--apply]
```

- `<dir>` holds `application_urls.csv`, `ssl_certificates.csv` and `ssl_notifications.csv`, each from a psql `\copy (select * from <table>) to '<table>.csv' csv header`. A missing column stops the run.
- Without `--apply` it is a dry run: it prints `mode=dry-run` and, per table, `written=` and `skipped=` counts with a `reason=` line for each skip cause. `--apply` writes.
- Rows already stored are skipped, so a rerun writes nothing new. A certificate is written only when a URL uses its origin.
- A notice stores its recipient as the SHA-256 of the trimmed, lower-cased address. The address itself is not stored.
- A URL id is `url:<EPIC.centre id>`. Of two active URLs for one app and environment, the first created is kept. Inactive URLs stay inactive.

## Flip prod search between backends

Which backend eagle-public calls in prod is one field in eagle-api's Mongo `Config`, with its own
runbook: `docs/prod-flip-runbook.md` in the `eagle-demi` repo.

## Cosmos repository behaviour

These rules come from `src/repositories/` and `src/db/cosmos-nosql.js`. They matter when you read or repair rows by hand.

### Partitions and walks

| Case | Behaviour |
|---|---|
| Document with `projectId: null` | The row lives in partition `[null]` and is point-readable. |
| Document with no `projectId` property | The row lives in `PartitionKey.None` (`[{}]`), a different partition. `String(null)` addresses a partition `'null'` where nothing lives. |
| Whole-container walk | Use no `ORDER BY`. The SDK's query-plan path drops `x-ms-continuation`, so `fetchAll` stops after the first 1,000 rows. |
| Chunk reads | `chunks` is partitioned by `documentId` and scoped by `projectId`. `visibilityFor(access, field)` uses its field for both, so chunk reads pass `SCOPE_FIELD`. The partition field would match project ids against document ids and return nothing. |
| Chunks the index lost | A `$count` by `documentId` is not a safe check, because index rows Cosmos no longer holds can make the counts match. When over 20 chunks are missing and they are over half of those checked, the read is indexer lag and nothing is rewritten. Such a document needs a purge. |

### Bulk writes and index builds

| Case | Behaviour |
|---|---|
| `bulkVerified` retry budget | 4 attempts, doubling from 1 s, each wait capped at 20 s plus up to 250 ms of jitter. Ingest and the ACL cascade run inside `/api` requests that APIM cuts at 30 s. A larger Cosmos retry hint wins up to the cap. |
| Offline walks | They raise `maxAttempts` and `maxBackoffMs`; the chunk backfill uses 60 s. A serverless throttle lasts minutes, and short linear waits run out inside it. |
| Short bulk response | The SDK does not reconcile the result array with the operations sent, so a short or empty response is possible. Each unanswered operation counts as failed. |
| Whole-request 429 | It throws with no per-operation statuses and is retried as a whole. |
| Index rebuild | A query against a partly rebuilt index answers short without an error. Bulk cutovers wait on the `x-ms-documentdb-collection-index-transformation-progress` header, which the SDK returns only with `populateQuotaInfo`. |

### Container rules

| Container | Behaviour |
|---|---|
| `documents` | `setAclForProject` re-derives each document's `read` from its `ownRead` snapshot, capped at the project level. A document whose own ACL was flattened before `ownRead` existed stays private after a re-publish. Re-seed that project to rewrite `read` and `ownRead`. |
| `updates` | An update with no `status` is announced only by the push that carries it. If eagle-notify is down then, it stays unannounced, because the timer retries only DEMI sends for such rows. |
| `boundaries` | `seed/transform.js` stamps rows `read: ['public']`. A row with no `read[]` is invisible to every caller until the boundaries seed stage runs over it again. |
| `config` | eagle-api pushes the `public` document on each Config write (`PUT /eagle/config/public`). `src/scripts/seed-public-config.js` bootstraps it. A key added to either config document is not served until it is added to the `PUBLIC_KEYS` allowlist in `src/domain/public-config.js`. |
| `credentials` | `revokeForProject` runs from `src/scripts/sync-track-teams.js` on the `syncTrackTeams` timer with cause `project-closed`. Track's feed has no work-complete state. An ordinary grant expiry is not announced: the holder sees each `end` on `GET /api/me`, the grantor on `GET /api/credentials`. |
| `wildfires` | There is no read endpoint. The frontend draws its fire layer from the DataBC WFS, and DEMI serves only the bounded `sources.wildfire` aggregate the sync patches onto each project. |
| `inspections` | Eagle's `inspectionId`, `elementId` and `itemId` are the inspector app's client ids, stored as sent. Parent links are `inspection` and `element`. |

## See also

- [[Operating-DEMI-in-Azure]] — deploy, restart, verify
- [[Environment-Reality-and-Operational-Gotchas]] — what exists, network reality, app settings,
  indexer and runtime gotchas
- [Runbook-Search-Outage](https://github.com/digitalspace/eagle-demi/blob/main/docs/runbook-search-outage.md) — index/app schema drift, diagnose, fix, roll back
- [[Edge-Ban-Detector]] — the hourly timer that bans scraper addresses at Front Door
