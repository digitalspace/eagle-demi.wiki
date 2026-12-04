# API gateway

`demi-apim-<env>` is the Azure API Management (APIM) Consumption instance in front of the Flex app `demi-api-fc-<env>`, in test and prod. Its Bicep module is `azure/modules/apim.bicep`, gated by `deployApim` (`true` in `main.test.bicepparam` and `main.prod.bicepparam`). The estate around it is in [[Environment-Reality-and-Operational-Gotchas]].

The gateway buys metering and a rate limit, not a security boundary. Consumption has no VNet, so `demi-api-fc-<env>.azurewebsites.net` stays publicly reachable and `demi-api` authenticates every caller itself.

## APIs and subscriptions

Two APIs share the one backend, in both environments. They are separate because the APIM subscriptions documentation contradicts itself on whether a key sent to a keyless API resolves `context.Subscription`.

| API | Path | Caller | Requires |
|---|---|---|---|
| `demi-api` | `/api` | the browser | nothing at the gateway |
| `demi-machine` | `/machine` | server-to-server | `Ocp-Apim-Subscription-Key`, product `machine`, 300 calls per 60 s per subscription |

Product `machine` holds the subscriptions `eagle-api`, `engage` and `track` in both environments. Their keys are read from APIM's control plane, never from this repo.

## Header policy

The global policy deletes any client-supplied `X-Gateway-Secret`, `X-APIM-Subscription` and `X-Client-Ip`, then sets its own before forwarding:

| Header | Value |
|---|---|
| `X-Gateway-Secret` | the named value `gateway-secret`, from Key Vault secret `apim-gateway-secret` in `demi-kv-<env>` |
| `X-APIM-Subscription` | the resolved subscription name |
| `X-Client-Ip` | the address APIM saw the request arrive from |

`demi-api` trusts these headers only when the secret matches the latest `apim-gateway-secret` or `apim-gateway-secret-standby` in the vault (setting `APIM_GATEWAY_SECRET_URI`). The rotator changes the value; see "Rotation" below. The caller's identity then resolves through an `apikeys` row `apim:<subscription-name>` with no key material, minted with `POST /api/admin/api-keys` and `id: "apim:<name>"`.

The first value of `apim-gateway-secret` is set through the ARM control plane, which the vault firewall and the contentType and expiry guardrail policies do not cover. The data plane (`az keyvault secret set`) is Forbidden on the private-endpoint-only vault. Run `az rest --method PUT` against `https://management.azure.com/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.KeyVault/vaults/<vault>/secrets/apim-gateway-secret?api-version=2023-07-01` with body `{"properties":{"value":"<random>"}}`.

## What reaches the gateway

- The test DEMI frontend reaches it same-origin: its Front Door endpoint routes `/api` and `/api/*` to the gateway (`eagle-edge`, gated by `demiApimDeployed`), so `/api/config` reports `API_LOCATION` empty. Prod has no DEMI frontend.
- eagle-public's `/demi-search` path reaches the gateway through the `eagle-edge` Front Door route `demi`, origin group `og-demi`, in both environments.
- eagle-api's push into DEMI (`api/helpers/demiPush.js`) calls `demi-machine` with the `eagle-api` subscription key in `Ocp-Apim-Subscription-Key` (env `DEMI_APIM_KEY`). `DEMI_API_BASE` is `https://demi-apim-<env>.azure-api.net/machine` (eagle-api `helm/eagle-api/values-*.yaml`), so the 300 calls per 60 s limit covers every push.
- The extraction job and the off-platform extraction host do not use the gateway. Each posts chunks straight to the Function App host, the job with its registry key (`extraction-job-api-key`) and the host with a copy of the break-glass `ADMIN_API_KEY` in its `DEMI_ADMIN_KEY` setting, because APIM Consumption caps a request at 30 s and NDJSON ingest can run longer.

## CORS on `/eao-analytics`

Other EPIC apps post usage events from the browser to `POST /api/eao-analytics` on `demi-api`. The `centreIngestOrigins` parameter in `azure/modules/apim.bicep` lists the origins allowed to do so.

- A non-empty list adds two explicit operations on `/eao-analytics`, `OPTIONS` and `POST`, each with a CORS policy. The policy allows the listed origins, the methods `POST` and `OPTIONS`, and the headers `Authorization` and `Content-Type`. It sends no credentials.
- Every other `demi-api` path keeps no CORS policy.
- Test lists `https://test.submit.eao.gov.bc.ca`, `https://eao-test.apps.gold.devops.gov.bc.ca`, `https://epictrack-web-c8b80a-test.apps.gold.devops.gov.bc.ca`, `https://epic-engage-web-test.apps.gold.devops.gov.bc.ca` and `https://test.engage.eao.gov.bc.ca`.
- Prod sets an empty list, so prod has neither operation nor CORS on that path.
- A preflight from a listed origin gets that origin back in `Access-Control-Allow-Origin`. A preflight from any other origin gets status 200 without that header, and the browser blocks the call.

## Analytics routes

`demi-apim-<env>` also fronts eagle-analytics, with the same keyless and keyed split as DEMI.

| Path | Caller | Routes |
|---|---|---|
| `/analytics/...` | browser | ingest, health and the read routes, which carry a Keycloak bearer |
| `/analytics-machine/audit` | server | `/audit`, with `Ocp-Apim-Subscription-Key` |

- The analytics app strips one leading `/analytics`, so it sees the same route from either path.
- `X-Analytics-Audit` is deleted on the anonymous API and stamped only on the machine API, so `/audit` needs both the key and that header.
- The six bearer operations (`query`, `query-schema`, dashboards list, read, save and delete) carry a CORS policy in `azure/modules/apim.bicep`. It allows the origins in the `analyticsBrowserOrigins` parameter, and the headers `Authorization` and `Content-Type`. An empty list creates no policy.
- Test lists the eagle-centre test Front Door origin and `http://localhost:4200`. Prod sets no list, so prod has no CORS policy on these routes and no browser origin reaches them. A preflight from a listed origin gets that origin back in `Access-Control-Allow-Origin`; one from any other origin gets no such header.
- `POST /events` keeps its own policy, which allows any origin.
- Requests forwarded to the analytics backend have DEMI's `X-Gateway-Secret` removed. The secret proves nothing there and would land in its request logs.

## Front Door edge secret

Front Door (`eagle-edge`, profile `eagle-edge-<env>`) terminates every connection one hop outside APIM. Without a check, the address APIM asserts is Front Door's own egress address, shared by every visitor.

- Rule sets `rulesdemi` (the `/demi-search/*`, `/demi-projects/*` and `/demi/api/*` routes), `rulesdemidocs` (document downloads) and `rulesapi` (the DEMI frontends' own `/api/*` routes) each carry a rule `stampedgesecret`. It overwrites the request header `X-Edge-Secret` with a shared value and drops whatever a client sent.
- `demi-api` trusts the header only when it matches the latest `edge-secret` or `edge-secret-standby` in the vault (setting `EDGE_SECRET_URI`), with a constant-time compare (same helper as the gateway secret). A match lets it read `X-Azure-SocketIP`, the peer Front Door accepted the connection from, as the caller's address.
- `X-Azure-ClientIP` is never read: Front Door derives it from the caller's own `X-Forwarded-For`, so any browser can pick it.
- With no vault URI and no `EDGE_SECRET` value, the check is off: `demi-api` ignores the header and keys the anonymous bulk quota on the address APIM asserts.

The value is one shared secret per environment.

| Side | Where it lives |
|---|---|
| DEMI | Key Vault secret `edge-secret` in `demi-kv-<env>`, with `edge-secret-standby` beside it. `demi-api-fc-<env>` reads both from the vault every 5 minutes. Both param files name `edge-secret` in `optionalSecretNames`. |
| eagle-edge | The `stampedgesecret` rule in each of the three rule sets. eagle-edge no longer reads `EDGE_SECRET` from the environment or from OpenShift; its deploys leave the rules as they are. |

## Rotation

`demi-secret-rotator-<env>` rotates `edge-secret` and `apim-gateway-secret`, and the two analytics headers, hourly and without a restart. Nothing is stopped or started. The full steps, timings, alerts and kill switch are in the eagle-demi README, "Secret rotator". For the two secrets on this page:

- **`apim-gateway-secret`**: the rotator writes the new value to the vault. APIM re-reads the named value within 4 hours; the rotator waits 6 hours before it retires the old value.
- **`edge-secret`**: the rotator patches the `stampedgesecret` rule in `rulesdemi`, `rulesapi` and `rulesdemidocs` through the Front Door API. Its identity, `demi-rotator-identity-<env>`, holds CDN Profile Contributor on those three rule sets. It retires the old value after every rule reads back the new one, 45 minutes after the last patch, and `GET /demi/api/health/trust` answers `edge: true`.
- During a rotation the checkers accept both the old and the new value. If a step fails, the rotator logs `FAILED` and the alert `demi-secret-rotator-failed-<env>` mails `demi-alerts-<env>`.
- The kill switch is an empty `rotatorTargets` and `rotatorRenew = false` in the param file.

An eagle-edge deploy with an empty value leaves an existing `stampedgesecret` rule as it is, because the deploy is Incremental. Removing the header takes an explicit `az afd rule delete`. A deploy that carried a value would overwrite the one the rotator wrote; only `EDGE_SECRET_BOOTSTRAP=1`, for a profile with no such rule yet, does that. A Front Door `409` during a rotator write is retried on the next run. The GitHub environment secret `EDGE_SECRET` in eagle-edge is no longer read; its deletion is pending.

## Caller IP reads from the right

`src/utils/caller-ip.js` feeds the bulk-download quota key, the request log and the audit trail. The path is Azure Front Door (`eagle-edge`), then APIM, then the function app. The helper picks the address by which hop it can prove:

1. A valid `X-Edge-Secret` means Front Door forwarded the request, and the address is `X-Azure-SocketIP`.
2. Otherwise a valid `X-Gateway-Secret` means APIM forwarded it, and the address is `X-Client-Ip`.
3. With neither secret, the address is the last `X-Forwarded-For` entry, or the socket address when that header is empty.

When the address from step 1 or 2 is in `TRUSTED_PROXY_IPS`, the helper walks `X-Forwarded-For` from the right and returns the first hop not in that list. It never takes the first entry, because a caller can prepend any value to that header.

The walk, and how to set `TRUSTED_PROXY_IPS`: [[Bulk-Download]] "Access rules" and [[Bulk-Download-Operations]].
