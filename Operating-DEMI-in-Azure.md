# Operating DEMI in Azure

How to deploy, verify and probe DEMI's Azure estate. What is deployed and why it is shaped that way
is [[Environment-Reality-and-Operational-Gotchas]]; subscriptions, Bicep and cost are
[[Azure-Environments]].

## Deploy the API

`scripts/deploy-azure.sh api <resource-group>` runs the whole path: it stamps a `BUILD_ID`, packages
with `scripts/package-api.py`, uploads with `POST /api/zipdeploy?isAsync=true` under an AAD bearer,
polls `/api/deployments/latest` to a terminal state, then polls `/api/config` from outside until the
`BUILD_ID` it stamped is the one answering.

1. Check that no CI deploy is in flight. Two deploys landing close together means the second
   container is never created.
2. Run it. Test: `API_APP_NAME=demi-api-test scripts/deploy-azure.sh api c4b0a8-test-rg`. Prod:
   `API_APP_NAME=demi-api-prod scripts/deploy-azure.sh api rg-demi-prod`.
3. Read the outcome off the deployment record — **4 = SUCCESS, 3 = FAILED** — and off the `BUILD_ID`
   check. A healthy deploy takes about thirty seconds; the upload returns `202` in under two.
4. Verify from outside with `scripts/validate-deploy.sh`, below.

Upload response codes: `202` accepted; `504` means the gateway gave up while the server kept working
and the poll decides; `409` means another deployment holds
`/home/site/locks/deployment/info.lock`, which carries a roughly 40-minute TTL and self-expires.
`az functionapp stop/start` does not clear it, because an app restart does not recycle the SCM site.

Traps:

- **The CLI's exit code is not the deployment's outcome.** `az … deployment source config-zip`
  returns success on upload. If the client dies mid-poll the record stays at `status: 1` while the
  files have already extracted, so Azure lists an older deployment as active while `wwwroot` holds
  the newer code, and the app reverts on the next container recycle. Poll the record.
- **`az webapp deploy` 502s** on a package of about 27 MB. The async zipdeploy accepts the same
  package in about 1.6 s.
- **Never `POST /api/publish` (OneDeploy).** It forces an Oryx remote build that runs `yarn install`
  on the server, and the VNet has no route to `registry.yarnpkg.com` — `ESOCKETTIMEDOUT` on
  `@azure/cosmos`. It ignores both `SCM_DO_BUILD_DURING_DEPLOYMENT=false` and
  `ENABLE_ORYX_BUILD=false`, and its `clean=true` is silently dropped (`CleanOutputPath False`).
  Build the package from a checkout that already has `node_modules`.
- **App Service swaps containers blue/green.** The deployment record reaches status 4 within seconds
  while the old container serves all traffic for roughly another 2m15s. `BUILD_ID` in `/api/config`
  is the only honest signal — never the deployment record, never audit rows.
- **Read the SCM basic-auth policy, do not assume it.** Check
  `basicPublishingCredentialsPolicies/scm`. Where `properties.allow` is true, Kudu accepts
  publishing credentials (`az webapp deployment list-publishing-credentials -n <app> -g <rg>`);
  where it is false, an AAD bearer is the only option. The script always uses a bearer, so it works
  either way and stores no credential.
- **Do not prune `dist` by name at every depth.** That also strips `node_modules/**/dist`, for
  example `@mongodb-js/saslprep`, shipping an app that 500s on every request. Prune at the repo root
  only.
- **`src/scripts/` is runtime** — `src/controllers/db.js` and `wildfire.js` require it. Root
  `scripts/` is deploy tooling and is excluded. `test/scripts/package-api.test.js` pins both halves;
  conflating them breaks the admin sync endpoints with an ENOENT only visible in Azure.
- **Never ship `.env`** in the package.

## Restart the API

1. `az functionapp restart` does not recycle the Node worker. Use `stop`, then `start`.
2. Never `stop` or `restart` while `State: Starting`. It cancels the incoming container and hands
   traffic back to the previous one.
3. A warm worker can serve the old build for minutes past the roughly 50-second cold start. Poll a
   discriminator until it flips rather than trusting the restart.

## Deploy the frontend

Test only; there is no prod frontend. `scripts/deploy-azure.sh frontend` uploads the Angular bundle
with `az storage blob upload-batch` into `$web` — no zip, no Kudu, no deployment record to poll, and
a blob PUT is live when it returns. `FRONTEND_STORAGE_ACCOUNT` has no default, because the account
name carries a `uniqueString` suffix, and the script aborts without it.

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
so. `scripts/validate-deploy.sh` is what catches it.

## Point Front Door at the frontend, and open CORS

1. Deploy the Front Door profile from `eagle-edge` (its `Deploy edge` workflow runs on push to
   `main`; `demiFrontendWebHostName` in `azure/main.test.bicepparam` there is the DEMI origin). The
   endpoint hostname is
   `<name>-<hash>.<zone>.azurefd.net` and Azure assigns both the hash and the zone, so read it from
   the profile's `edgeEndpointHostNames` output; it cannot be composed.
2. Put that hostname in `frontendHostName` in `azure/main.test.bicepparam` and redeploy. It feeds
   both the API's `CORS_ORIGIN` app setting and the App Service platform `cors.allowedOrigins`. It
   is committed empty on purpose: empty fails **closed** — `src/app.js` falls back to an allowlist
   holding only `http://localhost:4200`, so the frontend breaks in one visible request rather than
   the API reflecting every origin.
3. Wait about three minutes. App Service CORS and Front Door rule sets keep returning a hard error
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

`scripts/validate-deploy.sh` is read-only.

- `FRONTEND_URL=https://<afd-endpoint>` is required and must be the **Front Door** hostname, not
  `$web`. The headers it checks are added by the AFD rule set, so pointing it at the origin fails
  every one of them, which is exactly the difference it exists to catch.
- Give it `FRONTEND_STORAGE_ACCOUNT` too and it also proves static website hosting was switched on.
- Its API discriminator is `/api/search/summary`: **404** on any build predating the summariser,
  **401** once it exists. `/api/config` returning 200 proves nothing — every build answers it.

## Reach the data plane

Cosmos and AI Search are private-endpoint-only and keyless, so anything touching them has to run
inside the network. The App Service SSH tunnel is the only route that works; the repo README carries
the recipe.

Kudu's `/api/command` is not a substitute, and not for the obvious reason. Measured 2026-07-31: the
SCM container does have the VNet data path. What it lacks is a managed identity (`IDENTITY_ENDPOINT`
unset), and with local auth disabled there is no key to fall back on. For the same reason app
settings cannot be read back from the SCM container. Kudu stays correct for deploying and for
reading `wwwroot` through the VFS API, and for anything else where the token is minted outside and
only the network comes from inside.

Prefer an API endpoint over out-of-band database access where one exists. `GET /admin/index-progress`
issues no container query at all, so it answers when `/db/stats` counts are timing out.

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

## Write code against the Functions adapter

`api/index.js` bridges Express to the Functions host. Two of its limits never show under
`yarn start`, because real Express does not have them:

- The adapter cannot serve 304s, streamed responses or `compression()` output. Strip conditional
  headers, buffer static files, and leave compression to the platform.
- The host collapses repeated query keys to the last value, which breaks multi-select facets and
  sorting. `queryFrom` rebuilds them as arrays.

## CI/CD

Three deploy workflows in `digitalspace/eagle-demi`, all authenticating to Azure with OIDC.

| Workflow | Trigger | Deploys |
|---|---|---|
| `azure-deploy-staging-api.yaml` | push to `main` under the API paths, or `workflow_dispatch` | `demi-api-test` |
| `azure-deploy-staging-frontend.yaml` | push to `main` under `frontend/**`, or `workflow_dispatch` | the bundle into `$web` |
| `azure-deploy-prod.yaml` | `workflow_dispatch` taking a tag, behind the `prod` approval | `eagle-extractor-prod`, then `demi-api-prod` |

`azure-deploy-prod.yaml` runs its extractor job first and gates `deploy-api` on it with `needs:`. No
`eagle-extractor-prod` Function App exists in `rg-demi-prod`, so a dispatch stops there — deploy
`demi-api-prod` by hand until it does. On a green run the workflow publishes the tag's draft release
last, which makes a published release mean the version is in production rather than that somebody
intended to ship it.

A merge to `main` redeploys test and restarts the API container. Any detached job running inside it
— a Cosmos copy, an SSH tunnel — dies with it. Resume from its checkpoint; do not rerun from
scratch.

Infrastructure has no CI path and is not meant to get one. `scripts/deploy-infra.sh` is hand-run —
see [[Azure-Environments]].

## Flip prod search between backends

Which backend eagle-public calls in prod is one field in eagle-api's Mongo `Config`, with its own
runbook: `docs/prod-flip-runbook.md` in the `eagle-demi` repo.

## See also

- [[Environment-Reality-and-Operational-Gotchas]] — what exists, network reality, app settings,
  indexer and runtime gotchas
- [[Azure-Environments]] — subscriptions, estates, Bicep, cost
- [[BC-Gov-Azure-Landing-Zone]] — the platform rules behind most of the above
