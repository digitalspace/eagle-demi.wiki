# CI Admin Frontend Workflows (eagle-demi-admin)

The `eagle-demi-admin` workflows run PR checks and deploy the test and production bundles. The workflow index and repository settings are in [[CI-Workflows]].

## PR checks

PR checks run on every pull request against `main` in `digitalspace/eagle-demi-admin`. The one job has `contents: read` only and runs `corepack enable`, `yarn install --immutable`, `yarn lint`, `yarn test`, then `yarn build` with `VITE_BUILD_ID=pr`, because a PR build is never published. Node 24.

## Dependabot auto-merge

`dependabot-automerge.yaml` merges Dependabot minor and patch PRs once the one required check, `Lint, test, build`, passes. A minor bump from a 0.x version waits for a person, and so does a PR that edits `.github/workflows/`. Steps and the 0.x rule are in [[CI-Workflows]].

After the merge, the job starts `deploy-test.yaml` through `workflow_dispatch` when a changed file matches that workflow's push paths. It never starts the production deploy.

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

## Deploy to Azure production

This workflow is `workflow_dispatch` only and takes a `tag` input shaped `vX.Y.Z`. It checks out `refs/tags/<tag>` first, so a branch of the same name cannot slip in, and stamps the tag into `VITE_BUILD_ID`.

1. Fail if `secrets.APPINSIGHTS_CONNECTION_STRING_PROD` is empty. Then `scripts/point-env-js.sh prod` rewrites `public/env.js` the same way, with the Keycloak host `loginproxy.gov.bc.ca` and `ENVIRONMENT` set to `'prod'`.
2. `NOTIFY_API_LOCATION` comes from a repository or environment variable. It is unset in production, so the eagle-notify screen reads "Not configured". `NOTIFY_SITE_URL` comes from `vars.NOTIFY_SITE_URL`; when it is unset, the script writes the staging Notify site.
3. `yarn test`, `yarn build`, then `./scripts/deploy-azure.sh` and the same Front Door smoke test as test.

Identity: UAMI `demi-admin-cicd-prod` in `rg-demi-prod` (subscription `c4b0a8-prod`), federated subject `repo:digitalspace/eagle-demi-admin:environment:prod`. It holds the same two Storage roles on the production storage account. The `eagle-demi-admin` repository's `azure/main.prod.bicepparam` grants them through `uploaderPrincipalId`; while that value is empty the assignments are skipped and the first publish fails with 403.

The `prod` GitHub environment has these secrets: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `APPINSIGHTS_CONNECTION_STRING_PROD`. Its variables are:

| Variable | Value |
|---|---|
| `AZURE_SUBSCRIPTION_ID` | `be5924ac-1083-4a1b-be92-7b444882cfd9` |
| `AZURE_FRONTEND_STORAGE_ACCOUNT` | `demiadmproduvtikwlcqtpga` |
| `AZURE_FRONTDOOR_ENDPOINT` | `demi-admin-prod-hfgebphjbucqd5bt.a01.azurefd.net` |
| `ANALYTICS_API_URL` | `https://demi-apim-prod.azure-api.net/analytics` |

The Front Door host comes from the app's `sites[]` entry in `digitalspace/eagle-edge` on profile `eagle-edge-prod`. `demi-api-fc-prod`'s `CORS_ORIGIN` holds that host, and the Keycloak prod client `eagle-admin-console` carries a redirect URI for it, added with `scripts/keycloak-add-redirect.sh` (`ENV=prod`).
