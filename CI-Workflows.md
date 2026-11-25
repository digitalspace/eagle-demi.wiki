# CI Workflows

This page indexes every GitHub Actions workflow in `digitalspace/eagle-demi` and `digitalspace/eagle-demi-admin`. Deploy steps and identities are in [[CI-Deploy-Workflows]] and [[CI-Admin-Frontend-Workflows]]. Hand deploys are [[Operating-DEMI-in-Azure]]; versions and rollback are [[Release-Process]].

## Workflows

| Workflow | File | Trigger | Concurrency group |
|---|---|---|---|
| PR Validation | `pr.yaml` | `pull_request` → `main` | `pr-<PR number>`, cancels in progress |
| Dependabot auto-merge | `dependabot-automerge.yaml` | `pull_request` (job runs only when the PR author is `dependabot[bot]`) | `dependabot-automerge-<PR number>`, cancels in progress |
| Deploy DEMI API to Azure staging | `azure-deploy-staging-api.yaml` | push to `main` under API paths, or `workflow_dispatch` | `deploy-azure-staging-api`, queues |
| Deploy DEMI Frontend to Azure staging | `azure-deploy-staging-frontend.yaml` | push to `main` under `frontend/**`, or `workflow_dispatch` | `deploy-azure-staging-frontend`, queues |
| Deploy DEMI secret sync to Azure staging | `azure-deploy-staging-secret-sync.yaml` | push to `main` under `src/secret-sync/**` (plus the shared logger and config paths), or `workflow_dispatch` | `deploy-azure-staging-secret-sync`, queues |
| Deploy DEMI PDF title worker to Azure staging | `azure-deploy-staging-pdf-title.yaml` | push to `main` under `pdf-title/**` (not `pdf-title/test_*.py`), `scripts/package-pdf-title.sh` or the workflow file, or `workflow_dispatch` | `deploy-azure-staging-pdf-title`, queues |
| Deploy DEMI to Azure production | `azure-deploy-prod.yaml` | `workflow_dispatch` with a `vX.Y.Z` tag | `deploy-azure-prod`, queues |
| Probe production search data | `prod-health.yaml` | every 6 hours (`17 */6 * * *` UTC), or `workflow_dispatch` | `prod-health`, queues |
| Tag and draft release | `draft-release.yaml` | push to `main`, or `workflow_dispatch` | `draft-release`, queues |
| CodeQL Advanced | `codeql.yml` | `pull_request` → `main`, weekly (`25 1 * * 0` UTC) | `codeql-<ref>`, cancels in progress |
| PR checks (eagle-demi-admin) | `pr.yaml` | `pull_request` → `main` | `pr-<PR number>`, cancels in progress |
| Dependabot auto-merge (eagle-demi-admin) | `dependabot-automerge.yaml` | `pull_request` (job runs only when the PR author is `dependabot[bot]`) | `dependabot-automerge-<PR number>`, cancels in progress |
| Deploy to Azure test (eagle-demi-admin) | `deploy-test.yaml` | push to `main` under app source paths, or `workflow_dispatch` | `deploy-azure-test`, queues |
| Deploy to Azure production (eagle-demi-admin) | `deploy-prod.yaml` | `workflow_dispatch` with a `vX.Y.Z` tag | `deploy-azure-prod`, queues |

Each deploy declares its own concurrency group, so a React-only change under `frontend/**` never republishes the Flex app, and the reverse. `draft-release.yaml` cuts the version: see [[Release-Process]].

## PR Validation

PR Validation runs on every pull request against `main`. It has four jobs and sets `permissions: contents: read`, so a Dependabot or fork PR gets the same token scope as a maintainer's.

- **Test & Lint API**: `yarn lint`, `yarn test`, the extraction host check `python3 extraction-host/worker.py --selfcheck` (pins the `decide()` routing rule, touches no network, with `requests` pinned) and the `pdf-title` pytest suite. Node 24 matches the test Flex host runtime; Python is 3.11.
- **Test & Build Frontend**: `yarn --cwd frontend lint`, `test` and `build`, then a browser smoke test. Node 24, 15-minute timeout.
- **Search Schema Change**: acts only when the diff touches `azure/search/**` or the selected fields of a `*_SELECT` constant in `src/search/ai-search.js`. It probes the test API with the branch's index definitions (`scripts/search-schema-probe.sh`). The PR description must carry `Search-Schema: applied test`, which says the author ran `scripts/demi-devbox.sh apply --env test`.

`scripts/search-select-changed.sh` decides "touched" from the selected field values, not from diff lines. Each `*_SELECT` constant is a multi-line concatenation, so a widened field can sit on a continuation line with no `_SELECT` token. The probe runs with `SEARCH_SCHEMA_ALLOW_MISSING` unset, so a 404 from the test app's `/health/search-schema` fails the gate.
- **Validate Bicep Template**: `az bicep build` on `main.bicep`, then `az bicep build-params` on `main.test.bicepparam` and `main.prod.bicepparam`. The job has no Azure login, so it cannot deploy.

The smoke step serves the build with `vite preview` on `127.0.0.1:4173`, then runs `frontend/scripts/e2e-smoke.mjs`. The job installs a pinned Playwright and headless Chromium into `$RUNNER_TEMP` and passes its path in `PLAYWRIGHT_MODULE`, because the app does not depend on Playwright.

The script opens every screen and every legacy redirect with Keycloak off and every API answer served from `frontend/parity/fixtures/`. Each page must answer 200 with no console errors, each screen must show its heading, and each redirect must land on its target. Six screens must not scroll sideways at four widths: the project page, Short URLs, the Workplans Overview, one project's timeline (`/workplans/901?act=1996`), the pipeline and the lookahead.

Two more checks run with the clock fixed at 2026-11-17, using the Playwright clock API (Playwright 1.45 or newer):

- **Lookahead week jump:** at 1440 px wide, the section of the clicked week sits at the top of the agenda. At 390 by 500 px, the focused week heading is on screen.
- **Overview Acts:** `/workplans` draws one section per Act in the order 2018, 2002, 1996. The "Jump to" links come in the same order, and each Act timeline is visible. The 1996 lead-ins, the bars for a phase that has an end but no recorded start, are drawn as a fade with no left border.

The fixed date makes `frontend/parity/fixtures/workplans.json` a dependency. It must keep a milestone in the week of Dec 14. Its 1996 works must keep phases with an end but no recorded start.

The summary line reads `smoke: screens=.. redirects=.. fits=.. jump=1 acts=1 ok=.. fail=..`.

Every credential the app reads lives in `demi-kv-<env>` ([[Secret-Sync]]), so the Bicep has no parameter for any of them. The one environment parameter left, `DEVBOX_SSH_PUBLIC_KEY`, is a public key with no default. An unset export fails compilation with `BCP427` instead of resolving to an empty string, which would overwrite live values. CI supplies a placeholder key. Credentials reach the app as Key Vault references.

## Dependabot auto-merge

`dependabot-automerge.yaml` runs on every pull request, but its job starts only when the author is `dependabot[bot]`. It handles minor and patch updates; major updates wait for a person. A newer push to the PR cancels the older run.

For each minor or patch PR, the job does these steps with the Actions token (`GITHUB_TOKEN`):

1. Skip the PR when it changes a file under `.github/workflows/`. `GITHUB_TOKEN` has no workflows permission, so the monthly actions group stays a manual merge.
2. Wait for the four required PR Validation checks to pass.
3. Squash-merge the PR, but only if its head is still the commit the run started on.
4. Start the matching staging deploys and `draft-release.yaml` on `main` through `workflow_dispatch`.

Step 4 exists because a merge made with `GITHUB_TOKEN` starts no `push` workflows. The job picks a staging deploy when a changed file matches that deploy's `on.push.paths`. It never starts the prod deploy.

A PR merges only when every updated dependency is a patch, or a minor from version 1.0 or later. A minor from 0.x can break, so it waits for a person. The check covers each dependency in a group PR. `eagle-demi-admin` runs the same workflow with one required check and one deploy, described in [[CI-Admin-Frontend-Workflows]].

Dependabot waits 7 days after a release (`cooldown`). Yarn refuses packages newer than a week (`npmMinimalAgeGate` in `.yarnrc.yml`).

## CodeQL Advanced

CodeQL runs three language matrices (`actions`, `javascript-typescript`, `python`), each with `build-mode: none` and the `security-extended` query suite. It runs on every pull request to `main` and weekly, with no `push:` trigger. Findings go to the repository's Security tab, not to the PR.

## Infrastructure has no CI path

None of the four deploy identities holds a role at resource-group scope, so CI cannot run an ARM deployment. Bicep changes go through `scripts/deploy-infra.sh` by hand ([[Azure-Environments]], [[Deploying-DEMI-Infrastructure]]).

## Deploy timing

A staging API deploy takes about 3.5 minutes (measured 2026-09-05), of which about 190 seconds is the Azure-side zip deploy that zip size does not shorten. A frontend deploy takes under a minute.

## Guards and the failures behind them

- **Rewrite-then-assert in `scripts/point-env-js.sh`**: `sed` exits 0 on a no-op match, so each `env.js` rewrite is followed by a `grep` that fails the job. A staging bundle once shipped pointing at the dev Keycloak realm and looked healthy.
- **Template runs never blank a credential**: `what-if` masks `@secure()` values, and an unset secret parameter once overwrote live app keys with an empty string. The Bicep now carries no credential parameters, and `scripts/deploy-infra.sh` requires `CONFIRM_PROD=yes` before an apply.
- **One symlink hop in `scripts/package-api.py`**: `walk()` follows one symlink per path, because an unbounded walk once built a 202 MB zip that hung the deploy. Its docstring records two broader rules that lost content.
- **`scripts/wait-for-function.sh`**: after every `config-zip` it polls `az functionapp function list` every 20 seconds, up to 10 times. A Flex publish can succeed while the host registers no trigger, and every route then 404s or the queue never drains.
- **`/health` smoke test**: a registered route does not prove it serves, so the staging API deploy calls `/health` after the wait.

## GitHub repository settings

- A ruleset named `main` applies to the default branch. It blocks deletion and non-fast-forward pushes, requires a pull request (no approvals), and requires the checks `Test & Lint API`, `Test & Build Frontend`, `Validate Bicep Template` and `Search Schema Change`. Repository admins can bypass it.
- The default `GITHUB_TOKEN` permission is read-only.
- `eagle-demi-admin`: a ruleset named `main` applies to the default branch. It blocks deletion and non-fast-forward pushes, requires a pull request (no approvals) and requires the check `Lint, test, build`. Repository admins can bypass it, and Allow auto-merge is on.
- The `prod` environment allows only tags matching `v*`. It has no required reviewer.

## See also

- [[CI-Deploy-Workflows]]: eagle-demi staging and production deploys
- [[CI-Admin-Frontend-Workflows]]: eagle-demi-admin PR checks and deploys
- [[Operating-DEMI-in-Azure]]: deploy by hand, restart, verify
- [[Release-Process]]: how a version is cut, tagged and shipped
- [[Azure-Environments]]: subscriptions, Bicep, cost
