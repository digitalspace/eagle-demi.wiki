# CI Deploy Workflows (eagle-demi)

The `eagle-demi` deploy workflows ship to Azure staging (API, frontend, secret sync, PDF title worker) and production. The workflow index, PR validation and repository settings are in [[CI-Workflows]]. Hand deploys are in [[Operating-DEMI-in-Azure]]. The infrastructure workflow, with its own identities, is [[Deploying-DEMI-Infrastructure]].

## Identities

| Identity | Federated subject | Roles |
|---|---|---|
| UAMI `demi-cicd-test` | `repo:digitalspace/eagle-demi:environment:test` | Website Contributor on each staging Function App it deploys, granted by hand per app. **Storage Blob Data Contributor** (publish the bundle) and **Storage Account Contributor** (turn on static website hosting, which Blob Data Contributor does not carry) on the `$web` storage account. |
| UAMI `demi-cicd-prod` | `repo:digitalspace/eagle-demi:environment:prod` | Website Contributor on `demi-api-fc-prod` and on each other prod Function App it deploys, granted by hand per app. |

Neither identity holds a role at resource-group scope.

The GitHub `environment:` block produces the subject, so renaming an environment without a matching federated credential fails Azure Login with `AADSTS700213`. The prod identity is separate from every runtime identity. The repository is public, and a federated credential on a runtime UAMI would let any workflow mint a token with Cosmos and AI Search data access.

## Deploy DEMI API to Azure staging

This workflow deploys `src/**`, `api/**`, `index.js`, `host.json`, `package.json`, `yarn.lock` and `frontend/public/assets/geojson/**` to the Flex Consumption app `demi-api-fc-test` on Node 24. The boundary seeder reads the GeoJSON at runtime, so that one path under `frontend/` belongs to the API package.

1. Check out at `fetch-depth: 0`, because `BUILD_ID` comes from `git describe --tags`.
2. `yarn install --immutable`, then `azure/login@v3` as `demi-cicd-test`.
3. `yarn workspaces focus --production`, because the Flex extract phase is paid per file.
4. `python3 scripts/package-api.py . /tmp/api-flex.zip`, then `az functionapp deployment source config-zip`.
5. `scripts/wait-for-function.sh <resource group> demi-api-fc-test api`: polls up to 10 times at 20-second intervals and exits 1 on timeout.
6. Smoke test: `curl -fsS --retry 3 --retry-delay 5` against `https://<default hostname>/health`. `/health` needs no auth and sits outside `/api` because `host.json` sets `routePrefix: ""`.
7. `scripts/search-smoke.sh` against `https://test.projects.eao.gov.bc.ca/demi-search`: three real queries (Document, Project, Document filtered by a project). The two unfiltered ones must answer 200 with `searchResultsTotal > 0`; the filtered one only needs 200.

Nothing rolls back on staging, because staging is where a bad build is meant to stop. [Runbook-Search-Outage](https://github.com/digitalspace/eagle-demi/blob/main/docs/runbook-search-outage.md) covers a smoke failure or a live index that disagrees.

## Deploy DEMI Frontend to Azure staging

This workflow deploys `frontend/**` on Node 24, because `yarn --cwd frontend build` ships only `frontend/dist`.

1. `scripts/point-env-js.sh test` rewrites `frontend/public/env.js` before the build: `ENVIRONMENT`, `KEYCLOAK_URL`, `NOTIFY_API_LOCATION`, `EAGLE_ADMIN_URL` (the eagle-admin base for [[Workplans-Screen]] document links: the test URL on test, '' on dev and prod), `configEndpoint` (forced `true`) and `APPINSIGHTS_CONNECTION_STRING` (from `vars.APPINSIGHTS_CONNECTION_STRING_TEST`). It matches each line by key name, not committed value. A `grep` after each rewrite fails the job if the rewrite did not take. `prod` has no default Notify host and fails if `NOTIFY_API_LOCATION` is unset.
2. `yarn --cwd frontend install --immutable`, then `azure/login@v3` as `demi-cicd-test`.
3. `./scripts/deploy-azure.sh frontend <resource-group>`, with `FRONTEND_STORAGE_ACCOUNT` from a repository variable, because the account name carries a `uniqueString` suffix. It builds the bundle and uploads to `$web` in three passes so `Cache-Control` can be set per blob.

## Deploy DEMI secret sync to Azure staging

This workflow deploys `src/secret-sync/**`, plus `src/utils/**` and `src/config.js` (packaged for the shared logger and config), to `demi-secret-sync-test`. What the app does with secrets is [[Secret-Sync]].

1. `azure/login@v3`, then `scripts/package-secret-sync.sh . /tmp/secret-sync.zip` and `config-zip`.
2. `scripts/wait-for-function.sh` for `secretSyncVaultEvent` (the Event Grid subscription for `SecretNewVersionCreated`) and for `secretSyncDaily`. The subscription points at the function by name, so a deploy that registers neither leaves rotations undelivered with no other signal.

## Deploy DEMI PDF title worker to Azure staging

This workflow deploys `pdf-title/` to `demi-pdf-title-test`. What the worker does is [[PDF-Titles]].

1. `azure/login@v3` in the `test` environment.
2. Probe with `az functionapp show`. If the app does not exist, or CI lacks Website Contributor on it, the workflow prints a notice and skips the later steps. Any other error fails the run.
3. `scripts/package-pdf-title.sh . /tmp/pdf-title.zip`, then `config-zip`.
4. `scripts/wait-for-function.sh` for the timer `pdf_title_run`, because a host that registers no function loads without error.

## Deploy DEMI to Azure production

This workflow is `workflow_dispatch` only. It takes a `version` input shaped `vX.Y.Z`, plus the break-glass inputs below, and it must never gain a `push:` trigger. The deploy jobs validate the version shape, then check out `refs/tags/<version>` into a subdirectory while scripts come from the ref the workflow runs.

1. **verify-search-schema** builds a probe body from the tag's definitions, checked out under `release/azure/search/indexes/*.json`, and POSTs it to `/health/search-schema` on the app serving production. The probe script (`scripts/search-schema-probe.sh`) comes from the workflow ref, not the tag. It probes only the indexes the deployed app reports, so a release that adds an index is gated on the next run. The endpoint runs each select and orderby against the live index with `top: 0`. It then runs `scripts/search-data-probe.sh`, which checks that live rows carry the values the site reads.
2. **deploy-api** (needs verify-search-schema) deploys through `.github/actions/deploy-api-flex`: install, `yarn workspaces focus --production`, package, `config-zip`, wait for the `api` route. It then warms the app with `/health` and runs `scripts/search-smoke.sh` through the Front Door route `https://projects.eao.gov.bc.ca/demi-search`.
3. **deploy-pdf-title** (needs deploy-api, because the worker calls it) uses the staging probe-and-skip pattern, then waits for `pdf_title_run`. The rollback job redeploys the API only, so a worker failure leaves the new API serving and the release unpublished.
4. **rollback** and **publish-release** are described in [[Release-Process]].

The ordering exists because all deploy jobs sit behind the same `prod` environment and would otherwise start together. The API must not ship selects the live indexes cannot answer.

### Schema probe outcomes

| Probe answer | Result |
|---|---|
| 503 | The live index is narrower than the tag. The release stops before any deploy. Widen the indexes with `scripts/demi-devbox.sh apply --env prod` and rerun. |
| 404 | The running app has no probe route. The release stops unless `allow_missing_schema_probe` is ticked, which is for the rollout that first adds the endpoint. |
| 500 from `/health/search-schema` or `/health/search-data` | The probe endpoint is broken, not the schema. `skip_schema_probe` (default `false`) skips both probes, logs a warning naming the dispatcher and the tag, and records the skip in the release notes. |

A failed data probe means live rows lack values the site reads. Do not widen an index. [Runbook-Search-Outage](https://github.com/digitalspace/eagle-demi/blob/main/docs/runbook-search-outage.md) covers this case and `skip_schema_probe`. `prod-health.yaml` runs the data probe every 6 hours, because a deploy gate cannot catch live data going wrong under a release that already shipped.

### GitHub `prod` environment

The `prod` environment allows only the tag pattern `v*`, so a dispatch naming a branch or a non-matching tag is refused before the runner starts. It has no required reviewer, and admins can bypass the tag rule.
