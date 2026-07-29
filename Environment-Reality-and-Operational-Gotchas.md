# Environment Reality & Operational Gotchas

Verified 2026-07-29 against the live dev environment. Written because several existing docs
described a system that does not exist, and that gap produced real bugs.

**Verify before believing an older doc.** Where this page and another disagree, check the
live system.

## What actually exists

| | Reality |
|---|---|
| Environments | **Dev only.** The `c4b0a8-test` and `c4b0a8-prod` subscriptions contain **zero** DEMI resources |
| API | `demi-api-dev.azurewebsites.net` — Azure Function App, Express behind an `expressApi` `{*rest}` catch-all |
| Frontend | `demi-frontend-dev.azurewebsites.net` — Azure Web App, `pm2 serve --spa` |
| Database | Cosmos DB `demi-mongo-dev-*` — **MongoDB API**, serverless, private endpoint |
| Search | Container app `demi-typesense-dev` — running, healthy, index populated |
| Object store | `nrs.objectstore.gov.bc.ca`, bucket `asnpnn` |
| Nightly sync | Azure Functions timer `nightlySyncTimer` |
| Resource group | `c4b0a8-dev-rg`, subscription `c4b0a8-dev - EPIC.AI` |

## Documented claims that are false

| Claim | Where | Reality |
|---|---|---|
| mongo drivers removed, uses `@azure/cosmos` native SQL models | `DEMI_PLAN.md` (now corrected) | `mongodb` is the only driver; `@azure/cosmos` imported nowhere |
| Container app job `demi-sync-job-dev` runs nightly | `DEMI_PLAN.md` (now corrected) | No such job — it's a Functions timer |
| `helm/` chart, docling-serve Deployment on ClusterIP :5000 | old `CLAUDE.md` | Gone; Azure Functions + Web App via Bicep |
| MinIO at `minio-6cdc9e-dev.apps.silver.devops.gov.bc.ca` | Azure app settings | **No MinIO exists in `6cdc9e-dev`.** The 503 was the router's page for a hostname with no backend |

The first of these was not merely cosmetic: it led to Cosmos-SQL `WHERE` strings being
written against what was actually the MongoDB driver, bridged by a substring "translator"
that silently dropped unrecognised predicates. All `isPublished` gating became dead code
that failed open. See [ADR-004](ADR-004-Read-ACL-Authorization-Model).

## The database is already Cosmos DB

Account `demi-mongo-dev-*`, `kind: MongoDB`, capability `EnableMongo`. The `mongodb` npm
driver is the **correct and required** client. `@azure/cosmos` — the NoSQL-API SDK — cannot
connect to a Mongo-API account.

"Migrate off MongoDB" therefore means migrating to the **NoSQL API**, which requires a new
account (existing ones cannot be converted), moving ~4,100 projects and ~19,000 documents,
choosing partition keys, and rewriting the Typesense change-stream integration to use the
change feed. A project, not a refactor.

## Operational gotchas

**`az functionapp restart` does not recycle the Node worker.** App-setting changes appear to
have no effect and you will chase phantom bugs. Use `az functionapp stop` then
`az functionapp start`. Confirmed twice.

**Cosmos is behind a private endpoint.** Connecting from a laptop or container fails with
"Request blocked by network firewall". To run a script against the database, execute it
*inside* the app:

```bash
# creds: az webapp deployment list-publishing-profiles -g c4b0a8-dev-rg -n demi-api-dev \
#          --query "[?publishMethod=='MSDeploy'].{u:userName,p:userPWD}" -o json
curl -u "$U:$P" -X POST https://demi-api-dev.scm.azurewebsites.net/api/command \
  -H 'Content-Type: application/json' \
  -d '{"command":"node -e \"...\"","dir":"site/wwwroot"}'
```

Azure Cloud Shell also works.

**Deploy packaging trap.** Excluding `dist` by directory name at every depth also strips
`node_modules/**/dist` — notably `@mongodb-js/saslprep` — producing a deployment that 500s on
every request with a missing-module error. Prune only at the repo root. Fixed in
`.github/workflows/azure-deploy-*.yaml` and `scripts/package-api.py`.

**Never ship `.env`** in the deploy package; it holds live credentials and Azure app settings
already supply the environment. Excluded in the workflows.

**Cosmos rejects `cursor.sort()` on unindexed fields.** The query layer catches errors and
returns `[]`, so the failure surfaces as a silently blank page rather than an error. Sorting
is currently done in memory (and therefore per-page). Add a Cosmos index before moving the
sort back into the query.

**`_id` is not consistently typed.** Records imported from EPIC have genuine `ObjectId`s;
DEMI-created records use string ids. A lookup matching only the string form 404s every
imported document — `getItem` must try both.

**Object store needs `MINIO_PORT=443`, `MINIO_USE_SSL=true`, and a pinned region.** Without an
explicit region the SDK performs a bucket-region lookup on every presign, which hangs ~135 s
before failing. The bucket layout is `<projectId>/<file>`; EPIC-imported records carry legacy
`etl/<slug>/…` keys whose binaries are not in this bucket.

## CI/CD

All three workflows currently fail at **Azure Login**. `AZURE_TENANT_ID` is present in repo
secrets; **`AZURE_CLIENT_ID` is missing**. It requires an Entra app registration with a
federated credential for `digitalspace/eagle-demi` and Contributor on the subscription.
Creating one needs Microsoft Graph access, which conditional access blocks without
`az login --scope https://graph.microsoft.com//.default` plus directory permission.

**Before adding that credential:** `azure-deploy-prod.yaml` and `azure-deploy-test.yaml`
trigger on **every push to `main`**, with no tag and no approval, exactly like dev. Harmless
while auth fails and no prod exists, but it should be gated to `workflow_dispatch` first.

Manual deploy, which is what has been used:

```bash
# API  (package from repo root, prune only at root, exclude .env)
az functionapp deployment source config-zip -g c4b0a8-dev-rg -n demi-api-dev --src /tmp/api.zip
# Frontend (zip the contents of frontend/dist)
az webapp deploy -g c4b0a8-dev-rg -n demi-frontend-dev --src-path /tmp/frontend.zip --type zip
```

## Known incomplete work

- **Extraction never runs.** `src/extract.js` executes only under `require.main === module` and nothing schedules it. Uploads store the file; no text is extracted.
- **`document_chunks` is indexed but never queried** — Deep Search is metadata-only, so the extraction pipeline's output is unreachable from the UI.
- **The Typesense change stream is a no-op on Cosmos** — the watcher exits when `db.command({hello:1})` reports no `setName`, which the Mongo API never does. Sync is nightly-full only.
- **Incremental sync is unscheduled** — `src/scripts/incremental-sync.js` is complete but reachable only via `npm run db:sync-incremental`.
- **Chunk collection mismatch** — `extract.js` writes to `epic`, `seed-documents.js` to `document_chunks`.
