# CI Workflows

Reference for every GitHub Actions workflow that touches `digitalspace/eagle-demi` and
`digitalspace/eagle-demi-admin`. How to deploy by hand, verify a deploy, and what each script does
at the Azure end is [[Operating-DEMI-in-Azure]]. How a version number gets cut and shipped is
[[Release-Process]].

## Workflows

| Workflow | File | Trigger | Concurrency group |
|---|---|---|---|
| PR Validation | `pr.yaml` | `pull_request` → `main` | `pr-<PR number>`, cancels in progress |
| Deploy DEMI API to Azure staging | `azure-deploy-staging-api.yaml` | push to `main` under API paths, or `workflow_dispatch` | `deploy-azure-staging-api`, queues |
| Deploy DEMI Frontend to Azure staging | `azure-deploy-staging-frontend.yaml` | push to `main` under `frontend/**`, or `workflow_dispatch` | `deploy-azure-staging-frontend`, queues |
| Deploy DEMI secret sync to Azure staging | `azure-deploy-staging-secret-sync.yaml` | push to `main` under `src/secret-sync/**` (plus the shared logger/config paths), or `workflow_dispatch` | `deploy-azure-staging-secret-sync`, queues |
| Deploy DEMI PDF title worker to Azure staging | `azure-deploy-staging-pdf-title.yaml` | push to `main` under `pdf-title/**` (not `pdf-title/test_*.py`), `scripts/package-pdf-title.sh` or the workflow file, or `workflow_dispatch` | `deploy-azure-staging-pdf-title`, queues |
| Deploy DEMI to Azure production | `azure-deploy-prod.yaml` | `workflow_dispatch` with a `vX.Y.Z` tag | `deploy-azure-prod`, queues |
| Tag and draft release | `draft-release.yaml` | push to `main`, or `workflow_dispatch` | `draft-release`, queues |
| CodeQL Advanced | `codeql.yml` | `pull_request` → `main`, weekly (`25 1 * * 0` UTC) | `codeql-<ref>`, cancels in progress |
| PR checks (eagle-demi-admin) | `pr.yaml` | `pull_request` → `main` | `pr-<PR number>`, cancels in progress |
| Deploy to Azure test (eagle-demi-admin) | `deploy-test.yaml` | push to `main` under app source paths, or `workflow_dispatch` | `deploy-azure-test`, queues |
| Deploy to Azure production (eagle-demi-admin) | `deploy-prod.yaml` | `workflow_dispatch` with a `vX.Y.Z` tag | `deploy-azure-prod`, queues |

The two staging deploys and CodeQL share a repository but not a workflow: a React-only change
under `frontend/**` never touches the Flex app, and an API change never re-publishes the bundle.
Each declares its own concurrency group so the two cannot block each other.

## PR Validation

Runs on every pull request against `main`. Four jobs, all read-only (`permissions: contents:
read` at the workflow level, so a PR from Dependabot or a fork keeps the same token scope as one
from a maintainer):

- **Test & Lint API** — `yarn lint`, `yarn test`, then the extractor's own Python suite
  (`extractor/test_extract.py`), which checks `decide()` against `extraction-host/worker.py` over
  3,000 generated inputs. Node 22 (the Flex host's runtime), Python 3.11, `requests==2.34.2` pinned
  for the extractor test dependency.
- **Test & Build Frontend** — `yarn --cwd frontend lint`, `test`, `build`, then a browser smoke
  test of the build. Node 24, job timeout 15 minutes. Playwright is not a frontend dependency: the
  job installs a pinned version and headless Chromium into `$RUNNER_TEMP`, and passes its path to
  the smoke script in `PLAYWRIGHT_MODULE`. The smoke step serves the build with `vite preview` on
  `127.0.0.1:4173`, waits for it to answer, then runs `frontend/scripts/e2e-smoke.mjs`. The script
  opens 12 screens and 8 legacy redirects with Keycloak off and every API answer served from
  `frontend/parity/fixtures/`. Each page must answer 200 with no console errors, each screen must
  show its heading, and each redirect must land on its target; any miss fails the job.
- **search-schema-change** — fires only when the diff touches `azure/search/**` or a `*_SELECT`
  line in `src/search/ai-search.js`. Probes the test API (`scripts/search-schema-probe.sh`) with
  the branch's index definitions, and requires the PR description to carry the line
  `Search-Schema: applied test` — the author's statement that they already ran
  `scripts/demi-devbox.sh apply --env test`. Production is still widened by hand at release time;
  this gate exists so forgetting it on test is visible before the PR merges.
- **Validate Bicep Template** — `az bicep build` on `main.bicep` and `modules/extractor.bicep`
  (no Azure login: compiles locally, and login is deliberately absent so this job cannot deploy
  anything even by mistake), then `az bicep build-params` on both `main.test.bicepparam` and
  `main.prod.bicepparam` with one placeholder, `DEVBOX_SSH_PUBLIC_KEY`. Every credential the app
  reads (`admin-api-key`, `docling-api-key`, `minio-access-key`, `minio-secret-key`,
  `track-client-secret`, `role-sync-client-secret` and the rest) lives in `demi-kv-<env>` — see
  [[Secret-Sync]] — and the Bicep carries no parameter for any of them, so there is nothing left to
  placeholder for those. `DEVBOX_SSH_PUBLIC_KEY` is not a credential; it still calls
  `readEnvironmentVariable` with no default, so an unset export fails compilation (`BCP427`) rather
  than silently resolving to an empty string. CI supplies an obviously-fake value only to prove the
  rest of the param file still resolves; this job has no Azure login and reaches nothing.

## Deploy DEMI API to Azure staging

Deploys `src/**`, `api/**`, `index.js`, `host.json`, `package.json`, `yarn.lock` and
`frontend/public/assets/geojson/**` (the boundary seeder reads the GeoJSON at runtime, so that one
path under `frontend/` belongs to the API package and fires this workflow too) to the Flex
Consumption app `demi-api-fc-test`. Node 22.

1. Checkout at `fetch-depth: 0` — `BUILD_ID` comes from `git describe --tags`, which needs full
   tag ancestry.
2. `yarn install --immutable`.
3. `azure/login@v3` as `demi-cicd-test`.
4. `yarn workspaces focus --production` — drops dev dependencies from the package before it is
   built; the Flex extract phase is paid per file, and nothing after this step needs them.
5. `python3 scripts/package-api.py . /tmp/api-flex.zip`, then
   `az functionapp deployment source config-zip`.
6. `scripts/wait-for-function.sh <resource group> demi-api-fc-test api` — polls
   `az functionapp function list` for the `api` route, up to 10 times at 20-second intervals, and
   exits 1 on timeout.
7. Smoke test: `curl -fsS --retry 3 --retry-delay 5` against `https://<default hostname>/health`.
   `/health` needs no auth and sits outside `/api` (`host.json` sets `routePrefix: ""`); registered
   is not the same fact as serving.
8. `scripts/search-smoke.sh` against the same host: three real queries (Document, Project, Document
   filtered by a project). The two unfiltered ones must answer 200 with `searchResultsTotal > 0`;
   the filtered one only needs 200. No rollback here — staging is where a bad build is supposed to
   stop. [[Runbook-Search-Outage]] covers what to do when this or the live index disagree.

Identity: UAMI `demi-cicd-test`, federated subject `repo:digitalspace/eagle-demi:environment:test`
(the GitHub `environment: test` block is what produces that subject — renaming the environment
without a matching federated credential fails Azure Login with `AADSTS700213`). Holds **Website
Contributor** on `demi-api-fc-test` only, nothing at resource-group scope.

## Deploy DEMI Frontend to Azure staging

Deploys `frontend/**` — the whole trigger, since `yarn --cwd frontend build` ships only
`frontend/dist`. Node 24.

1. Checkout at `fetch-depth: 0`, kept identical to the API workflow's checkout so the two files
   cannot drift, though this path stamps no `BUILD_ID` itself.
2. `scripts/point-env-js.sh test`, run against `frontend/public/env.js` in the source, before the
   build. Rewrites `ENVIRONMENT`, `KEYCLOAK_URL`, `NOTIFY_API_LOCATION`, `configEndpoint` (forced
   `true`) and `APPINSIGHTS_CONNECTION_STRING` (from `vars.APPINSIGHTS_CONNECTION_STRING_TEST`),
   matching each line by key name rather than by its committed value. Each rewrite is followed by a
   `grep` that fails the job if it did not take — `sed` exits 0 on a no-op match, so an unasserted
   rewrite would ship the DEV config while reporting success. `prod` has no default Notify host and
   fails the script if `NOTIFY_API_LOCATION` is unset.
3. `yarn --cwd frontend install --immutable`.
4. `azure/login@v3` as `demi-cicd-test`.
5. `./scripts/deploy-azure.sh frontend <resource-group>`, with `FRONTEND_STORAGE_ACCOUNT` from a
   repository variable (the account name carries a `uniqueString` suffix, so it cannot be a
   literal). Builds the bundle, then uploads to `$web` in three passes so `Cache-Control` can be
   set per blob — `$web` has no way to add a response header.

Identity: same UAMI, `demi-cicd-test`. Holds Website Contributor on `demi-api-fc-test`, plus
**Storage Blob Data Contributor** (publish the bundle) and **Storage Account Contributor** (turn
on static website hosting, a service-properties write Blob Data Contributor does not carry) on the
`$web` storage account, and nothing wider.

## Deploy DEMI secret sync to Azure staging

Deploys `src/secret-sync/**` (plus `src/utils/**` and `src/config.js`, which the sync packages
alongside its own code for the shared logger and its config) to the Flex Consumption app
`demi-secret-sync-test`. What that app does with the secrets it copies is [[Secret-Sync]]; this
workflow only ships its code.

1. `azure/login@v3` as `demi-cicd-test`.
2. `scripts/package-secret-sync.sh . /tmp/secret-sync.zip`, then
   `az functionapp deployment source config-zip`.
3. `scripts/wait-for-function.sh` for both triggers by name: `secretSyncVaultEvent` (the Event Grid
   subscription that fires on `SecretNewVersionCreated`) and `secretSyncDaily`. The Event Grid
   subscription points at this function by name, so a deploy that registers neither trigger leaves
   rotations silently undelivered with no other signal.

Identity: same UAMI, `demi-cicd-test`.

## Deploy DEMI PDF title worker to Azure staging

Deploys `pdf-title/` to the Flex Consumption app `demi-pdf-title-test`. What the app does is
[[PDF-Titles]]; where it is defined is [[Operating-DEMI-in-Azure]]. This workflow only ships its code.

1. `azure/login@v3` as `demi-cicd-test`, in the `test` environment.
2. Probe the app with `az functionapp show`. If the app does not exist, or CI lacks Website
   Contributor on it, the workflow prints a notice and skips the later steps. Any other error fails
   the run.
3. `scripts/package-pdf-title.sh . /tmp/pdf-title.zip`, then
   `az functionapp deployment source config-zip`.
4. `scripts/wait-for-function.sh` for the timer `pdf_title_run`. A host that registers no function
   loads without error, so the wait is the only signal.

Identity: same UAMI, `demi-cicd-test`. Its Website Contributor role on `demi-pdf-title-test` is
granted by hand, per app.

## Deploy DEMI to Azure production

`workflow_dispatch` only, taking a `version` input shaped `vX.Y.Z`. No `push:` trigger, and there
must never be one — a prod deploy is dispatched deliberately, not a side effect of a merge.

Six jobs. **deploy-secret-sync** carries no `needs:` and runs independently of the rest — it writes
secrets into `6cdc9e-prod` and reads nothing the API serves, so it neither blocks nor is blocked by
the API deploy. The other five run in order:

1. **verify-search-schema** — checks out the tag being deployed, builds a probe body from that
   tag's `azure/search/indexes/*.json`, and POSTs it to `/health/search-schema` on the API
   serving production at dispatch time (`scripts/search-schema-probe.sh`), which runs each select and
   orderby against the live index with `top: 0`. A 503 — the live index is narrower than the tag
   about to ship — stops the release before `deploy-api` runs. A 404 (the running app predates the
   endpoint) also stops the release, unless the `allow_missing_schema_probe` dispatch input is
   ticked — that input is for exactly this case, the rollout that first adds the endpoint. A 500
   from either `/health/search-schema` or `/health/search-data` is a third case: the probe endpoint
   itself is broken, not the schema. The `skip_schema_probe` dispatch input (default `false`) is
   break-glass for that: it skips both the schema and the data probe, logs a warning naming the
   dispatcher and the tag, records the skip in the release notes, and lets the rest of the deploy
   run normally. This is the pre-deploy half of the guard added after the 2026-09-08 outage;
   [[Runbook-Search-Outage]] covers the response when it fires, when drift reaches production
   anyway, and when to use `skip_schema_probe`.
2. **deploy-extractor** — checks out `refs/tags/<version>`, probes whether
   `eagle-extractor-prod` exists (measured 2026-09-05: it does not, so the job is a no-op that
   skips its own steps rather than failing), packages `extractor/` and `config-zip`s it, then
   `scripts/wait-for-function.sh` for the `extract_document` trigger.

   Alongside it, **deploy-secret-sync** checks out the same tag, packages `src/secret-sync/**` with
   `scripts/package-secret-sync.sh`, `config-zip`s it to `demi-secret-sync-prod`, and waits for both
   `secretSyncVaultEvent` and `secretSyncDaily` to register. See [[Secret-Sync]] for what the app
   does once deployed.
3. **deploy-api** (`needs: [verify-search-schema, deploy-extractor]`) — same tag checkout, `yarn
   workspaces focus --production`, `config-zip`s `demi-api-fc-prod`, then
   `scripts/wait-for-function.sh` for the `api` route, then `scripts/search-smoke.sh` (three real
   queries: Document, Project, Document filtered by a project). Ordered behind the extractor
   deliberately: both jobs sit behind the same `prod` approval, so without `needs:` they would
   start together, and the API would be serving traffic while the extractor feeding it is still
   coming up.
4. **rollback** (`needs: deploy-api`, runs when `deploy-api` fails after the app was published (smoke failed or the app never came up); pre-publish failures leave the old release in place and skip rollback) —
   redeploys the newest published release that is not the one just deployed, through the same
   composite action the forward deploy uses (`.github/actions/deploy-api-flex`), re-runs the smoke
   test, and leaves the workflow run red with the new release left unpublished.
5. **publish-release** (`needs: deploy-api`, skipped if `rollback` ran) — flips the tag's draft
   release to published and marks it `--latest`, only once `deploy-api`'s smoke test is green. See
   [[Release-Process]] for why publishing is the last step, not the first.

Identity: UAMI `demi-cicd-prod`, federated subject
`repo:digitalspace/eagle-demi:environment:prod`, used by every job above including
`deploy-secret-sync`. Holds **Website Contributor** on `demi-api-fc-prod` only (the extractor and
the secret sync app get the same grant once each is stood up); `deploy-secret-sync` probes whether
`demi-secret-sync-prod` exists first and skips its own steps rather than failing when it does not,
the same pattern `deploy-extractor` uses. Kept off any
runtime identity on purpose: eagle-demi is a public repository, and a federated credential hung off
the runtime UAMI would let any workflow in it mint a token with Cosmos and AI Search data access.

GitHub `prod` environment settings, read from the live repository (2026-09-05): a custom
deployment branch/tag policy allows only the tag pattern `v*` — a dispatch naming a branch, or a
tag that does not match, is refused before the runner starts. There is no required reviewer
configured; the environment relies on the tag-pattern gate alone, and an admin can bypass
even that.

## Tag and draft release

See [[Release-Process]] — this workflow is what cuts the version.

## CodeQL Advanced

Static analysis across three language matrices (`actions`, `javascript-typescript`, `python`),
each `build-mode: none`, with the `security-extended` query suite. Runs on every pull request to
`main` and on a weekly schedule (`25 1 * * 0` UTC — Sunday 01:25); no `push:` trigger. Findings
post to the repository's Security tab, not to the PR itself. `permissions: security-events: write`
plus `packages: read` and `actions: read` for private CodeQL packs.

## PR checks (eagle-demi-admin)

Runs on every pull request against `main` in `digitalspace/eagle-demi-admin`. One job, `contents:
read` only: `corepack enable`, `yarn install --immutable`, `yarn lint`, `yarn test`, then `yarn
build` with `VITE_BUILD_ID=pr` (a PR build is never published, so the build id is a placeholder
rather than a sha). Node 24.

## Deploy to Azure test (eagle-demi-admin)

`digitalspace/eagle-demi-admin`'s equivalent of the DEMI frontend deploy: pushes the Vite bundle to
`$web` on the `demi-admin-cicd-test`-managed storage account in `c4b0a8-test-rg`, behind the same
`eagle-edge` Front Door pattern. Triggers on push to `main` under `src/**`, `public/**`,
`index.html`, `package.json`, `yarn.lock`, `vite.config.*`, `tsconfig*.json` and
`scripts/deploy-azure.sh`, or `workflow_dispatch`.

1. Rewrite `public/env.js` before the build, via `scripts/point-env-js.sh test` — the same script
   the production workflow calls, not inline `sed`. It matches each line by key name rather than by
   its committed value, sets Keycloak host to `test.loginproxy.gov.bc.ca`, `ENVIRONMENT` to
   `'test'`, `APPINSIGHTS_CONNECTION_STRING` from `secrets.APPINSIGHTS_CONNECTION_STRING_TEST` (an
   environment secret on the `test` GitHub environment, not a repository variable),
   `ANALYTICS_API_URL` from the repository variable of the same name, and `configEndpoint` (forced
   `true`). Each rewrite is followed by a `grep` that fails the job if it did not take — the script
   errors first if `APPINSIGHTS_CONNECTION_STRING` is empty, before even calling `point-env-js.sh`.
2. `yarn test` before `yarn build` — a broken classifier stops the deploy instead of shipping and
   being found later on the Uptime screen.
3. `VITE_BUILD_ID` set to the first 8 characters of `GITHUB_SHA`, read at build time by Vite.
4. `./scripts/deploy-azure.sh` (no target argument — this repo publishes only one bundle).
5. A Front Door smoke test (`GET /` expects 200) that no-ops with a notice if
   `AZURE_FRONTDOOR_ENDPOINT` is not yet set as a repository variable.

Identity: UAMI `demi-admin-cicd-test`, federated subject
`repo:digitalspace/eagle-demi-admin:environment:test`. Holds Storage Blob Data Contributor and
Storage Account Contributor on that one storage account, nothing wider.

## Deploy to Azure production (eagle-demi-admin)

`workflow_dispatch` only, taking a `tag` input shaped `vX.Y.Z`. The job checks out `refs/tags/<tag>`
before anything else runs, so a branch of the same name cannot slip in, and stamps the tag itself
into `VITE_BUILD_ID` — the build carries the release it came from, not a sha.

1. Rewrite `public/env.js` at the checked-out tag with `scripts/point-env-js.sh prod` — the same
   script the test workflow calls. Sets Keycloak host to `loginproxy.gov.bc.ca`, `ENVIRONMENT` to
   `'prod'`, `APPINSIGHTS_CONNECTION_STRING` from `secrets.APPINSIGHTS_CONNECTION_STRING_PROD`,
   `ANALYTICS_API_URL` from the repository variable, and `configEndpoint` (forced `true`). There is
   no `notify-api-prod` yet, so `NOTIFY_API_LOCATION` stays unset and the eagle-notify screen in
   production reads "Not configured".
2. `yarn test` before `yarn build`, same reasoning as test.
3. `./scripts/deploy-azure.sh`, then the same Front Door smoke test as the test workflow.

Identity: UAMI `demi-admin-cicd-prod` in `rg-demi-prod` (subscription `c4b0a8-prod`), federated
subject `repo:digitalspace/eagle-demi-admin:environment:prod`. Holds Storage Blob Data Contributor
and Storage Account Contributor on the production storage account, granted by
`azure/main.prod.bicepparam` via `uploaderPrincipalId` — the two role assignments are skipped while
that value is empty, and the first publish then fails with 403.

Secrets on the `prod` GitHub environment: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`,
`APPINSIGHTS_CONNECTION_STRING_PROD`. Variables: `AZURE_SUBSCRIPTION_ID`,
`AZURE_FRONTEND_STORAGE_ACCOUNT` (`demiadmproduvtikwlcqtpga`), `AZURE_FRONTDOOR_ENDPOINT`
(`demi-admin-prod-hfgebphjbucqd5bt.a01.azurefd.net`), `ANALYTICS_API_URL`. The
`AZURE_FRONTDOOR_ENDPOINT` host comes from the `sites[]` entry this app gets added as in
`digitalspace/eagle-edge` (PR #27, param `demiAdminFrontendWebHostName` plus
`demiApimDeployed = true`, routes `default` and `api`).

The production estate is live: storage account `demiadmproduvtikwlcqtpga` in `rg-demi-prod`
(subscription `be5924ac-1083-4a1b-be92-7b444882cfd9`), Front Door endpoint above on profile
`eagle-edge-prod`. `demi-api-fc-prod`'s `CORS_ORIGIN` holds that Front Door host (eagle-demi PR
#344, `frontendHostNames`), and Keycloak prod client `eagle-admin-console` has a redirect URI for
it, added with `scripts/keycloak-add-redirect.sh` (`ENV=prod`). First live tag `v1.0.1`.
`deploy-infra.sh prod` needs `APIM_SHARED_HEADER_VALUE` and `AUDIT_SHARED_HEADER_VALUE` exported by
hand before a rerun; both are readable from app settings on `analytics-api-fc-prod`
(`rg-eagle-public-prod`).

## Why infrastructure has no CI path

None of the six identities above hold anything at resource-group scope. `demi-cicd-test` and
`demi-cicd-prod` each hold Website Contributor on one Function App; the two admin/frontend
identities hold two Storage roles on one storage account. That is what makes "CI cannot run an ARM
deployment" a fact about the credential rather than a convention about the workflow file. Bicep
changes go through `scripts/deploy-infra.sh` by hand — see [[Azure-Environments]] and
[[Operating-DEMI-in-Azure]].

## Measured timings

Measured 2026-09-05, staging runs:

- API deploy: about 213 s end to end. `az functionapp deployment source config-zip` against Flex
  Consumption accounts for 190–193 s of that — Azure-side OneDeploy (upload, validate, extract,
  restart); the call is not passed `--no-wait`. `yarn install --immutable` takes about 8 s.
  Measured 2026-09-05 after pruning: the deploy step took 188 s (run 33955143467), against 190 to
  193 s before. Zip size does not move the Flex deploy time; the floor is Azure-side provisioning.
  The zip `package-api.py` produces, measured 2026-09-05:
  12,728 files / 21.7 MB, pruned from 23,368 files / 33.4 MB before `yarn workspaces focus
  --production` and the extra exclusions (`.yarn`, `*.d.ts`, `LICENSE*`, `CHANGELOG*`,
  `local.settings.json`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `.npmrc`).
- Frontend deploy: 45–58 s end to end, dominated by the React build and the three-pass blob
  upload.

## What each guard defends against

The `sed`-then-`grep` pairs in both frontend workflows, and the 10×20s registration polls in both
API/extractor deploy jobs, exist because each failure mode was seen live, not designed against on
paper:

- **2026-08-11** — a staging frontend build shipped with `env.js` still pointing at the dev
  Keycloak realm and the dev API. The bundle looked healthy; every sign-in went through the wrong
  realm. The rewrite-then-assert pattern in both frontend workflows is the guard.
- **2026-08-13** — an infra `what-if` run with an unset secret param resolved to an empty string
  and overwrote `ADMIN_API_KEY` and `DOCLING_API_KEY` on the live app; `what-if` masks
  `@secure()` values as `*******` in both the before and after, so nothing in the output showed
  it. Only MinIO's credential survived, because OpenShift held an authoritative copy elsewhere. The
  Bicep no longer carries a parameter for any of those values — every credential the app reads
  comes from `demi-kv-<env>` by reference instead, so a template run cannot blank one this way
  again. See [[Secret-Sync]]. `pr.yaml`'s Bicep validation job still fails the build (`BCP427`)
  rather than a quoted empty string on the one parameter that remains, `DEVBOX_SSH_PUBLIC_KEY`, and
  `scripts/deploy-infra.sh` still requires `CONFIRM_PROD=yes` before an apply.
- **Kudu status stuck at 1 for 30+ minutes against a healthy 30 s** — an oversized deploy package
  (a reconvergent symlink walk enumerating the same directory through every path to it, or a
  `.claude/worktrees/*` checkout caught by a naive `dist` prune) produced a 202 MB zip that hung
  the deploy. `scripts/package-api.py`'s `walk()` bounds the traversal to one symlink hop per path
  for this reason — see its docstring for the two broader rules that were tried and both lost
  content.
- `scripts/wait-for-function.sh`'s 10×20s poll after every `config-zip` exists because a Flex
  publish reporting success is not the same fact as the HTTP or queue trigger being registered —
  the host can load an app that registers nothing, and every route then 404s (or, for the
  extractor, the queue never drains) with no other signal.
- The staging API deploy's `/health` smoke test exists for the fact one layer up: a route
  registering is not the same fact as it serving. It runs after the wait-for-function poll, not
  instead of it.

## GitHub repository settings

Read from the live repository, 2026-09-05:

- `main` carries no branch protection and no ruleset. PR Validation runs on every pull request but
  nothing blocks a merge on it failing.
- The default `GITHUB_TOKEN` permission at the repository level is **write**. `pr.yaml` narrows its
  own token to `contents: read` at the workflow level — every job in it only reads the checkout, so
  the narrower scope costs nothing and keeps Dependabot's PRs running with the same token shape as
  a maintainer's.
- `prod` environment: see the production deploy section above.

**Planned, not yet applied**: the default `GITHUB_TOKEN` permission moving to read-only at the
repository level, and a ruleset on `main` requiring the PR checks to pass before merge.

## See also

- [[Operating-DEMI-in-Azure]] — deploy by hand, restart, verify, probe
- [[Release-Process]] — how a version is cut, tagged and shipped
- [[Azure-Environments]] — subscriptions, Bicep, cost
