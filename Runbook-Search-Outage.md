# Runbook: search is down or returns nothing

Neither deploy workflow applies index definitions, so the live AI Search index and the deployed app
can disagree, and every query that touches a missing field fails. Background: [[CI-Deploy-Workflows]]
and `azure/search/README.md` in the repo.

## Symptom

- eagle-public search returns "Document search is unavailable", and the browser console shows nothing
  else. Project search may still work, because it uses a different index.
- Search returns 200 with zero results, or a filter that matches nothing. The field exists in the
  index but every row holds `null`, because the data source still projects the old column list.

## 1. Name the cause

The Function host answers this check, not the edge.

```bash
curl -s https://demi-api-fc-prod.azurewebsites.net/health/search-schema
```

`{"ok":true}` means every committed field is in the live index. A 503 names the index and the
missing fields (`{"ok":false,"indexes":{"documents":{"ok":false,"missing":["fileSize"]}}}`). A 404
means the deployed build lacks that endpoint, so use the query itself:

```bash
curl -s "https://www.projects.eao.gov.bc.ca/demi-search/search?dataset=Document&pageSize=1"
```

502 is the drift shape. 200 with `searchResultsTotal` above zero means search is up and the problem
is elsewhere.

## 2. Read the 502 body

A search 502 carries a `code`, and sometimes a `traceId`:

| `code` | Meaning | Next step |
|---|---|---|
| `SEARCH_SCHEMA_DRIFT` | The live index cannot answer a field the app asks for; the body's `field` names it | Go to step 3 |
| `SEARCH_UPSTREAM` | The service did not answer: a role, a timeout, a Cosmos fault | Not this runbook; check the identity's role assignment and Cosmos health |

The upstream error text never appears in the body, because it can carry the index name and the
caller's OData filter. It is in Log Analytics (`demi-logs-prod`, `demi-logs-test`):

```kusto
AppTraces
| where Message startswith "[search]" and Message has "failed"
| project TimeGenerated, Message, Properties
| order by TimeGenerated desc
```

`Could not find a property named '<field>'` is schema drift, and this page fixes it. Throttling,
timeouts and 403 are not drift, and the fix here will not help. The `traceId` in the body is the
request id that every log line for that request carries.

## 3. Confirm the drift

This read-only command exits 1 when a committed field is missing from the live index:

```bash
scripts/demi-devbox.sh drift --env prod     # or --env test
```

It runs `apply-search-definitions.js --check` on the devbox under a temporary Search Service
Contributor grant and revokes the grant afterwards. The comparison is against the definitions in the
devbox checkout, which tracks `main`. That is the right comparison even when prod runs an older tag,
because the index must also satisfy whatever deploys next.

## 4. Fix it, per environment

```bash
scripts/demi-devbox.sh apply --env prod --only documents    # or --env test
```

`--only` keeps the run to one index and its indexer. The script dry-runs first, prints what it would
write and asks before writing. It reads the resource group, subscription, service and indexer
identity off the environment it is given, so a prod run cannot inherit test defaults:

| | test | prod |
|---|---|---|
| `SUBSCRIPTION` | `7897ceb1-9a86-4639-87d7-7f9ff67142b3` | `be5924ac-1083-4a1b-be92-7b444882cfd9` |
| `RG` | `c4b0a8-test-rg` | `rg-demi-prod` |
| `SERVICE` | `demi-search-test` | `demi-search-prod` |
| `IDENTITY` | `demi-identity-test` | `demi-identity-prod` |
| devbox VM | `demi-devbox-test` | `demi-devbox-prod` |

The script works in this order, because any other order takes the site down or fills the index with
nulls:

1. **PUT the index and its indexer.** Adding a field is supported in place. The script refuses a
   drop, a retype or a changed analyzer, because each is a rebuild; do it by hand from
   `azure/search/README.md`, "Restoring one".
2. **PUT the data source**, if its committed `SELECT` differs from the live one. Without this the
   indexer keeps projecting the old columns and the new field stays `null` with no error. Only data
   sources that differ are written.
3. **Reset and run that indexer**, and wait for the run to finish. A schema-only change re-pulls
   nothing, because the high-water mark is `_ts`, so the reset fills the new column.

The script refuses to reset while an execution is in progress, because a `PT5M` tick that finishes
after the reset writes its old high-water mark back and undoes it. The wait tolerates a `409` on the
run POST (already running from the reset) and checks `initialTrackingState` to confirm the reset took.

Then rerun step 1's curl. Never reset `chunks-indexer` to fix a metadata index: it takes hours over
about 1.1M rows (measured 2026-08-23).

**Timeout behaviour.** `INDEXER_TIMEOUT` (default 1800 s) bounds the wait. If the deadline passes
with the indexer still running, the script prints `DEMI_WARN … still running` and exits 0, because the
run was posted and is working. A `Failure` status on the run exits non-zero.

`chunks-indexer` needs `INDEXER_TIMEOUT_LONG` (default 4800 s), because `run-command` is cut off at 90
minutes. A chunks reset therefore always uses `--no-wait`, and `watch` resumes the wait against the
same indexer without rerunning the reset:

```bash
scripts/demi-devbox.sh apply --env prod --only chunks --datasources demi-chunks-ds --no-wait
scripts/demi-devbox.sh watch --env prod --datasources demi-chunks-ds
```

If the script stops early:

- Run `az login --tenant <tenant id> --scope "https://graph.microsoft.com//.default"` when it reports
  that the login cannot read role assignments. An expired Graph token does not fail the grant
  loudly; it fails the command on the devbox as a 403 an hour later.
- The devbox VM must exist in the environment. The script starts `demi-devbox-prod`; deallocate it
  afterwards with `az vm deallocate -g rg-demi-prod -n demi-devbox-prod`.

## 5. Or roll back

Rolling back is faster than a fix when the previous release was healthy, and it is the right move
when the index change is a rebuild. Deploy the last known-good tag through "Deploy DEMI to Azure
production" ([[CI-Deploy-Workflows]]). Deploy source is always a tag, never a branch:

```bash
gh release list -R digitalspace/eagle-demi --limit 5
gh workflow run "Deploy DEMI to Azure production" -R digitalspace/eagle-demi -f version=<tag>
```

In production, the `rollback` job runs by itself when `deploy-api` fails after publishing, either on
a failed post-deploy smoke test or when the app never comes up. A warm-up curl before the smoke test
prevents false rollbacks from Flex cold starts ([[CI-Deploy-Workflows]]).

Rolling back the app does not roll back an index already widened, and it does not have to: a wider
index serves a narrower `$select`.

## 6. Break-glass: skip a broken probe

Use this only when the deploy gate cannot answer, not when the schema drifted. The case is
`/health/search-schema` or `/health/search-data` returning 500 on the app serving production. A 404
is `allow_missing_schema_probe` (a first deploy), and a 503 is real drift (go to step 3).

First confirm the tag does not widen the index. The bypass skips the check that would catch it, and
`drift` compares against `main` on the devbox's clone, not the tag being deployed. The check therefore holds
only when `main` already contains that tag:

```bash
scripts/demi-devbox.sh drift --env prod
```

Exit 0 means `main`'s index definitions match or are narrower than the live index. Only then dispatch
the deploy with the probe skipped, on a tag at or after `v0.114.4`, the first with the
`skip_schema_probe` input:

```bash
gh workflow run azure-deploy-prod.yaml -R digitalspace/eagle-demi --ref <tag> \
  -f version=<tag> -f skip_schema_probe=true
```

The run logs a warning naming the dispatcher and the tag, then deploys normally. The input bypasses
both the schema and data probes, not the risk they guard against, so treat every use as an incident.
If it is used often, fix the probe endpoint instead.

Because the data probe is skipped too, run the document and project search queries from the deploy's
own smoke test ([[CI-Deploy-Workflows]]) and confirm both return results, not just 200.

## Afterwards

- Run `scripts/demi-devbox.sh drift --env prod` as the last step of every prod release
  ([[Release-Process]]) and after any deploy that touches `azure/search/` or search code.
- Three alerts page on this outage from different angles, all to the same action group:
  - `demi-search-failures-<env>`: three or more `[search] … failed` trace lines in five minutes.
  - `demi-search-5xx-ratio-<env>`: over 20% of `/search` requests answering 5xx in five minutes, over
    at least five requests.
  - `demi-search-availability-<env>`: public web test under 90% over fifteen minutes.
- Field-by-field background and every hand recipe the script wraps: `azure/search/README.md` in the
  repo.
