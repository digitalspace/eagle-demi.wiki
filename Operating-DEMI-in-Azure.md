# Operating DEMI in Azure

How to deploy, verify and probe DEMI's Azure estate. What is deployed and why it is shaped that way
is [[Environment-Reality-and-Operational-Gotchas]]; subscriptions, Bicep and cost are
[[Azure-Environments]].

## Deploy the API

The Flex app (`demi-api-fc-test`, `demi-api-fc-prod`) has no Kudu or SCM site. Every deploy is
`az functionapp deployment source config-zip`, which uploads the package to a blob deployment
container and replaces it whole — there is no merge into an existing `wwwroot` and nothing to prune.

- **Test**: CI runs `config-zip` on every push to `main` under the API paths.
- **Prod**: `gh workflow run "Deploy DEMI to Azure production" --ref v<tag> -f version=v<tag>`.
- **By hand**:
  ```
  BUILD_ID="$(git describe --tags --always)-$(date -u +%H%M%S)" python3 scripts/package-api.py . /tmp/api.zip
  az functionapp deployment source config-zip -g <resource-group> -n <app-name> --src /tmp/api.zip
  ```
  `scripts/deploy-azure.sh` is frontend-only; it does not deploy the API.

Verify a deploy landed:

- `GET /api/config` reports the `BUILD_ID` `package-api.py` stamped into the package. This is the
  only honest signal that the new code is answering.
- `az functionapp function list -g <resource-group> -n <app-name>` lists `api` once the Flex host has
  finished syncing triggers from the new package. That sync is asynchronous — poll it rather than
  assuming the `config-zip` call returning success means triggers are live.

Traps:

- **Do not prune `dist` by name at every depth in the package.** That also strips
  `node_modules/**/dist`, for example `@mongodb-js/saslprep`, shipping an app that 500s on every
  request. Prune at the repo root only.
- **`src/scripts/` is runtime** — `src/controllers/db.js` and `wildfire.js` require it. Root
  `scripts/` is deploy tooling and is excluded. `test/scripts/package-api.test.js` pins both halves;
  conflating them breaks the admin sync endpoints with an ENOENT only visible in Azure.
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
  `document-storage`, `cost-budget`.
- **Application** — deployed on every run: `api-function-flex`, `devbox`, `secret-sync`,
  `availability`, and the cost-reader role assignment.

**A change to any foundation module needs a `--foundation` run.** The script compares the commit
the newest successful `infra-fnd-*` deployment ran from against the working tree. When a foundation
module changed since then, or no `infra-fnd-*` deployment is on record, it refuses a `--live`
application run and warns on a what-if instead. A change to `azure/main.bicep` or a `.bicepparam`
file only warns either way, because those files change for application work too and the script
cannot tell which half an edit touched.

Deployment names carry the layer and the commit: `infra-fnd-<sha>-<hhmmss>` for a foundation run,
`infra-app-<sha>-<hhmmss>` for an application run.

An application-mode what-if lists the foundation's resources under "ignore", not as deletions —
that is expected, since the application template does not manage them. If a foundation resource is
actually missing, the application run fails instead, with `ResourceNotFound` on the `existing`
lookup for it.

**A new environment needs `--foundation --live` first**, then application runs after.

Measured 2026-09-17/18, ARM deployment duration (`az deployment group show --query
properties.duration`): a foundation run takes about 3 min 54 s on both test and prod; an
application run takes about 20 s on both. The script's wall-clock time is dominated by its first
step, which starts the devbox VM and lists Key Vault secret names through a run-command — about
2 min on test, and about 33 min on prod on 2026-09-18 (16 min for the VM to start, 16 min for the
run-command).

### Apply a Cosmos indexing policy alone

`scripts/apply-cosmos-index.sh <test|prod> <container> [--live]` compares the indexing policy
declared for the container in `azure/modules/cosmos-nosql.bicep` with the live one on
`demi-cosmos-<env>`, and prints the diff. It is a dry run unless `--live` is given; prod `--live`
also needs `CONFIRM_PROD=yes`. Use it for an index-only change instead of a `--foundation --live`
run. Cosmos rebuilds the index in the background after the update. Queries that filter on a newly added path may scan until the rebuild finishes.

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
- It calls the API at `DEMI_API_URL` with `DEMI_API_KEY`, a Key Vault reference to the secret
  `pdf-title-worker-api-key`. Its identity can read only that secret.
- The module deploys when `deployPdfTitleWorker` is `true` and `pdf-title-worker-api-key` is in
  `optionalSecretNames`. Prod's param file sets neither, so prod has no worker.
- It is not deployed on test.

The code is shipped by `azure-deploy-staging-pdf-title.yaml` ([[CI-Workflows]]).

## Restart the API

1. `az functionapp restart` does not recycle the Node worker. Use `stop`, then `start`.
2. Never `stop` or `restart` while `State: Starting`. It cancels the incoming container and hands
   traffic back to the previous one.
3. A warm worker can serve the old build for minutes past the roughly 50-second cold start. Poll a
   discriminator until it flips rather than trusting the restart.

## Deploy the frontend

Test only; there is no prod frontend. `scripts/deploy-azure.sh frontend` uploads the React bundle
with `az storage blob upload-batch` into `$web` — no zip, no Kudu, no deployment record to poll, and
a blob PUT is live when it returns. `FRONTEND_STORAGE_ACCOUNT` has no default, because the account
name carries a `uniqueString` suffix, and the script aborts without it.

Before uploading, the script asserts the built `dist/env.js` keeps `API_LOCATION` empty (same-origin
`/api`, resolved through the gateway per-environment — see
[[Environment-Reality-and-Operational-Gotchas]]) and `configEndpoint` `true`. A bundle built for the
wrong environment fails this check and is never uploaded.

Three consequences:

- **Cache-Control is stamped per blob at upload time**, because `$web` cannot add a response header.
  Pass 1 uploads everything `no-store`, pass 2 re-uploads content-hashed extensions `immutable`,
  pass 3 puts `env.js` back to `no-store` — it is the one unhashed `.js` in the bundle, and a stale
  copy points the browser at the wrong API and realm.
- **There is no pruning, deliberately.** Blob upload does not merge into the previous deploy the way
  zipdeploy does, so a superseded `main-<hash>.js` is inert rather than a symptom. It costs
  fractions of a cent of LRS and is linked from nothing.
- **Publishing needs a data-plane role.** `az storage blob upload-batch --auth-mode login` requires
  **Storage Blob Data Contributor** on the account, assigned by `azure/modules/static-site.bicep`
  from `frontendUploaderPrincipalId`, the *object* id of the service principal. Website Contributor
  grants nothing on a storage account and gets a 403 at upload.

Static website hosting is a blob data-plane setting with no ARM property: Bicep rejects it with
`BCP037`, and writing it into a raw ARM template compiles and is then silently dropped, which is
worse. Run one idempotent command per account:

```
az storage blob service-properties update --account-name <acct> --auth-mode login \
  --static-website --index-document index.html --404-document index.html
```

Skip it and every blob uploads successfully while the site 404s — nothing in the deploy output says
so. The eagle-demi-admin deploy workflow catches it: after upload it curls the site through Front
Door.

## Point Front Door at the frontend, and open CORS

1. Deploy the Front Door profile from `eagle-edge` (its `Deploy edge` workflow runs on push to
   `main`; `demiFrontendWebHostName` in `azure/main.test.bicepparam` there is the DEMI origin). The
   endpoint hostname is
   `<name>-<hash>.<zone>.azurefd.net` and Azure assigns both the hash and the zone, so read it from
   the profile's `edgeEndpointHostNames` output; it cannot be composed.
2. Put that hostname in `frontendHostName` in `azure/main.test.bicepparam` and redeploy. It feeds
   both the API's `CORS_ORIGIN` app setting and the Flex app's platform `cors.allowedOrigins`. It
   is committed empty on purpose: empty fails **closed** — `src/http/router.js` falls back to an
   allowlist holding only `http://localhost:4200`, so the frontend breaks in one visible request
   rather than the API reflecting every origin.
3. Wait about three minutes. The platform CORS setting and Front Door rule sets keep returning a hard error
   that looks exactly like a failed deploy for that long after ARM reports `Succeeded`. Poll rather
   than concluding from the first check. A cache purge fixes neither, because this is configuration
   and not cached content.
4. Check the frontend in a browser with the console open. A `curl` header check passes while every
   API call is CORS-blocked.

Both CORS layers matter: the platform `cors` collection answers the preflight first, so setting only
`CORS_ORIGIN` is not enough.

During an origin change, list the old and the incoming host together in `frontendHostNames` and drop
the old one only once the old origin is gone.

The rule set is the only place the SPA fallback and the security headers exist — HSTS, CSP,
X-Content-Type-Options, X-Frame-Options, Referrer-Policy, Permissions-Policy. DEMI's CSP goes out as
`Content-Security-Policy-Report-Only` until the console is clean.

## Verify a deploy

CI runs the post-deploy check.

- The staging API workflow curls `https://<function default hostname>/health` after the function
  registers.
- The eagle-demi-admin deploy curls the site through Front Door. It uses the **Front Door**
  hostname, not `$web`. The security headers come from the AFD rule set, so the origin fails them.
- `/api/config` returning 200 proves nothing about a build — every build answers it.
  `/api/search/summary` tells builds apart: **404** before the summariser, **401** once it exists.

## Reach the data plane

Cosmos and AI Search are private-endpoint-only and keyless, so anything touching them has to run
inside the network, as the API's own identity. In test that route is the devbox VM
`demi-devbox-test`: `scripts/demi-devbox.sh run --env test -- '<command>'` starts the VM if needed,
waits for its VM agent, and runs `sudo -u demi /usr/local/bin/demi-run '<command>'` through
run-command. `demi-run` logs in as the UAMI, exports `COSMOS_ENDPOINT`/`SEARCH_ENDPOINT`/etc, and
execs the command as one process. The script needs `az` on your machine, and `jq` unless
`DEVBOX_RUNNER` is set. Deallocate the VM after.

Interactive sessions go through Bastion (`bastion-test`, Developer SKU — portal browser shell only,
no native client or `scp`). The full recipe, including where the output goes and the storage roles
it needs, is in the repo README's "Running anything against the database". This page only points
at it, so the two never drift apart.

Flex Consumption has no Kudu and no SSH, so none of Kudu's traps apply to it. Prod has the same
devbox route: `demi-devbox-prod` (Bastion `bastion-prod`, keypair in `demi-kv-prod`). Devbox VMs
run B2s — the prod landing zone installs Defender/AzureMonitor/ChangeTracking extensions, and on a
B1s the install storm wedges the VM agent so `run-command` dies. A killed `run-command` wedges the
agent the same way; `az vm redeploy` clears it.

Prefer an API endpoint over out-of-band database access where one exists. `GET /admin/index-progress`
issues no container query at all, so it answers when `/db/stats` counts are timing out.

After any deploy touching `azure/search/` or search code, run the index drift check:
`scripts/demi-devbox.sh drift --env <env>` runs `apply-search-definitions.js --check` on the devbox
under a temporary Search Service Contributor grant and exits 1 when a committed field is missing
from a live index — the failure class that is otherwise invisible until a query names the field
and 400s. The repo README documents the underlying command. `GET /health/search-schema` checks the
same thing over HTTP, unauthenticated, without touching the devbox: 200 means every live index can
answer what the app asks; 503 names the index and the missing field. Outage response, the fix
(`demi-devbox.sh apply`) and rollback: [[Runbook-Search-Outage]].

`drift` is one run command; `apply` is three or four, one per phase (dry run; index
and data source PUTs in one call; indexer reset, run and wait; plus one pre-create call only when
`--datasources` names a data source that does not exist yet), because each one is a 20-45 s ARM round trip
and the per-index writes loop inside one payload instead of one call each. The wait for the
indexer reset runs on the devbox itself (`src/scripts/reset-and-run-indexers.js`), not as a poll
per tick from the workstation — that script also waits out any execution that was already running
before asking for the reset, so a run started right after the reset does not report `items=0`.

A run command is one more VM agent goal state, so it queues behind any extension the agent is still
working through. Before its first remote call, and again after each `apply` prompt,
`demi-devbox.sh` reads the instance view and waits until the agent is `Ready` and no extension or
extension handler is in a transitioning, creating, updating or deleting state, up to 20 minutes
(`DEVBOX_READY_TIMEOUT`). Failed and `NotReady` ones are listed and not waited on: the prod
ChangeTracking-Linux handler sits at `NotReady/1011` (read 2026-10-01). On timeout it exits 1 and
names the agent status and the busy extensions.

**Run-command output is capped at 4 KB and a run at 90 minutes** in the default mode,
`az vm run-command invoke`. That is why `reset-and-run-indexers.js` logs one `DEMI_POLL` line every
4th tick rather than every tick. `DEVBOX_RUN_MODE=managed` writes output to append blobs in
container `devbox-run-output` on the `demifc*` storage account instead, through a user-delegation
SAS. That SAS carries only the blob roles of the operator's own `az` login, so each operator needs
Storage Blob Data Contributor on the container, and Storage Blob Delegator on the storage account
unless they already have Owner or Contributor over the account. Both grants are made by hand. With
Reader the VM gets `403 AuthorizationPermissionMismatch` (measured 2026-10-01). The container is
declared in `azure/modules/api-function-flex.bicep` and exists on test and prod.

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

## CI/CD

Every workflow, its trigger, identity and Azure roles is [[CI-Workflows]]. How a version is cut,
tagged and shipped to production is [[Release-Process]].

A merge to `main` redeploys test and restarts the Flex app container. Any detached job running
inside it dies with the restart; a devbox job does not, because it runs on a separate VM. Resume a
killed in-container job from its checkpoint; do not rerun from scratch.

Infrastructure has no CI path and is not meant to get one. `scripts/deploy-infra.sh` is hand-run —
see "Deploy infrastructure" above.

## Read audit, analytics and cost

`GET /admin/audit`, `GET /admin/analytics` and `GET /admin/cost` on `demi-api` answer under a
`sysadmin`, `staff` or `demi-admin` role — no Azure portal access needed. The DEMI admin panel's
Audit log, Site analytics and Azure spend screens call these. Each answers 503 while its app
setting is empty, and `/admin/cost` also answers 503 while Azure rate-limits the query and no
cached figure exists; see [[Environment-Reality-and-Operational-Gotchas]] for the settings and
[[ADR-008-Audit-and-Usage-Analytics-Store]] for what each table holds. `GET /admin/cost` caches one
hour per API instance, so a spend change can take up to an hour to show.

## Flip prod search between backends

Which backend eagle-public calls in prod is one field in eagle-api's Mongo `Config`, with its own
runbook: `docs/prod-flip-runbook.md` in the `eagle-demi` repo.

## See also

- [[Environment-Reality-and-Operational-Gotchas]] — what exists, network reality, app settings,
  indexer and runtime gotchas
- [[CI-Workflows]] — every workflow, its trigger, identity and roles
- [[Release-Process]] — how a version is cut, tagged and shipped
- [[Azure-Environments]] — subscriptions, estates, Bicep, cost
- [[BC-Gov-Azure-Landing-Zone]] — the platform rules behind most of the above
