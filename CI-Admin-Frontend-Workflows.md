# CI Admin Frontend Workflows (eagle-demi-admin)

The `eagle-demi-admin` workflows run PR checks and deploy the test bundle. The app has no production deployment. The workflow index and repository settings are in [[CI-Workflows]].

## PR checks

PR checks run on every pull request against `main` in `digitalspace/eagle-demi-admin`. The one job has `contents: read` only and runs `corepack enable`, `yarn install --immutable`, `yarn lint`, `yarn test`, then `yarn build` with `VITE_BUILD_ID=pr`, because a PR build is never published. Node 24.

## Dependabot auto-merge

`dependabot-automerge.yaml` merges Dependabot minor and patch PRs once the one required check, `Lint, test, build`, passes. A minor bump from a 0.x version waits for a person, and so does a PR that edits `.github/workflows/`. Steps and the 0.x rule are in [[CI-Workflows]].

After the merge, the job starts `deploy-test.yaml` through `workflow_dispatch` when a changed file matches that workflow's push paths.

## Deploy to Azure test

This workflow pushes the Vite bundle to `$web` on the test storage account in `c4b0a8-test-rg`, behind the same `eagle-edge` Front Door pattern as the DEMI frontend. It triggers on `workflow_dispatch` or on a push to `main` under `src/**`, `public/**`, `index.html`, `package.json`, `yarn.lock`, `vite.config.*`, `tsconfig*.json`, `scripts/deploy-azure.sh` and `scripts/point-env-js.sh`.

1. Fail when `secrets.APPINSIGHTS_CONNECTION_STRING_TEST` is empty.
2. `scripts/point-env-js.sh test` rewrites `public/env.js` before the build, matching each line by key name. It sets the Keycloak host to `test.loginproxy.gov.bc.ca`, `ENVIRONMENT` to `'test'`, the Application Insights string from that secret, `ANALYTICS_API_URL` from the variable of the same name, and `configEndpoint` (forced `true`). It also sets `NOTIFY_SITE_URL`, which the Open eagle-notify button opens, to the staging Notify site.
3. A `grep` after each rewrite fails the job if the rewrite did not take.
4. `yarn test` before `yarn build`, so a broken classifier stops the deploy instead of surfacing on the Uptime screen.
5. `VITE_BUILD_ID` is the first 8 characters of `GITHUB_SHA`.
6. `./scripts/deploy-azure.sh` (no target argument, because this repo publishes one bundle).
7. A Front Door smoke test (`GET /` expects 200) that exits with a notice when `AZURE_FRONTDOOR_ENDPOINT` is unset.

Identity: UAMI `demi-admin-cicd-test`, federated subject `repo:digitalspace/eagle-demi-admin:environment:test`. It holds Storage Blob Data Contributor and Storage Account Contributor on that one storage account.
