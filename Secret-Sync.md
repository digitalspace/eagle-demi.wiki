# Key Vault and secret sync

`demi-kv-<env>` is the source of truth for every EPIC secret. `demi-api-fc-<env>` and the other
Azure apps read it directly through a managed identity. OpenShift namespaces cannot reach it, so a
second Function app, `demi-secret-sync-<env>`, copies mapped secrets out and keeps the OpenShift
`Secret` objects in sync. Team-wide behaviour and rotation are on
[Secrets Management](https://github.com/bcgov/eagle-dev-guides/wiki/Secrets-Management) in the dev
guides wiki; this page covers the DEMI wiring.

## Scope

The sync Function runs in test only, covering namespaces `6cdc9e-dev` and `6cdc9e-test`. Prod
OpenShift secrets stay in OpenShift and are managed by hand. Prod `demi-kv-prod` serves only its
Azure-native consumers (`demi-api-fc-prod` Key Vault references, analytics headers).

The prod spoke `c4b0a8-prod-vwan-spoke` has no route table, and landing-zone policy blocks creating
one. Hub BGP routes swallow `142.34.0.0/16`, so nothing on that subnet can reach the OpenShift API
(hub BGP entry in [[Environment-Reality-and-Operational-Gotchas]]). Bicep parameter `deploySecretSync`
(default `true`, `false` for prod) skips the sync module in prod.

## Resources per environment

| Resource | `demi-kv-test` env | `demi-kv-prod` env |
|---|---|---|
| Vault | `demi-kv-test`, `c4b0a8-test-rg` | `demi-kv-prod`, `rg-demi-prod` |
| Private endpoint | `pe-demi-kv-test` | `pe-demi-kv-prod`, `c4b0a8-prod-cond-ext-pe-subnet` |
| Sync Function app | `demi-secret-sync-test` | none |
| Sync identity | `demi-identity-test` | n/a |
| Namespaces synced | `6cdc9e-dev`, `6cdc9e-test` | none |

There is no dev vault or dev Function app: `demi-kv-test` is the nonprod vault and serves
`6cdc9e-dev` as well as `6cdc9e-test`. Entries meant for `6cdc9e-dev` carry a `dev-` prefix in the
mapping file so one vault can hold both namespaces' values without a name clash.

The Function app runs Flex Consumption, scale to zero, on the same VNet integration subnet as
`demi-api-fc-test`, under `demi-identity-test`. The identity holds Key Vault Secrets User on the
vault; nothing else reads secret values.

The app has its own package and carries none of the API's routes, timers or queue workers. It has its own logger, because `src/utils/logger.js` loads `src/config.js`, which refuses to load without the API's app settings.

Reaching the OpenShift API from that subnet needs a route
table attach, not just `outboundVnetRouting`; see the hub BGP gotcha in
[[Environment-Reality-and-Operational-Gotchas]].

## Triggers

- An Event Grid subscription on the vault, `Microsoft.KeyVault.SecretNewVersionCreated`, filtered
  to the names in the mapping file.
- A daily timer at 06:00 UTC that reconciles the same mapping, to catch drift a missed event would
  leave behind.

Both triggers run the same reconcile: read each mapped vault secret, compare it against the live
OpenShift `Secret`, write and restart only what changed. Key Vault is the source and the OpenShift `Secret` the copy.

A run that finds nothing changed writes nothing and restarts nothing. A missing or empty vault secret keeps the last good copy and fails the run. An event for a name not in the mapping is ignored, because the vault also holds the API's app settings.

A write overwrites the mapped keys of a Secret and leaves every other key alone. A key set by hand or by a Helm release is neither deleted nor treated as drift.

## Mapping file

`eagle-demi/src/secret-sync/mapping.json` lists names only, never values. Each entry names a vault
secret, the target namespace, the OpenShift `Secret` name and key it fills, and the Deployments or
CronJobs to restart when that key changes. An OpenShift `Secret` with several keys —
`eagle-api-mongodb` has five in dev — is several entries writing the same object.

## Required secret names

The names `demi-kv-<env>` must hold for the API to start, from `requiredSecretNames` in
`azure/modules/key-vault.bicep`:

| Secret | What it is |
|---|---|
| `admin-api-key` | break-glass sysadmin credential |
| `track-client-secret` | Keycloak client secret of the Track service account |
| `role-sync-client-secret` | Keycloak client secret the team sync grants roles with |
| `docling-api-key` | required by the deploy (`requiredSecretNames`, and `scripts/infra-preflight.sh` exits 3 without it) and set as the API's `DOCLING_API_KEY`, but no code reads it or sends it anywhere. Never accepted inbound. The extraction job does not use it |
| `minio-access-key` | object-store access key for the NRS store the corpus lives in |
| `minio-secret-key` | object-store secret key paired with it |
| `analytics-shared-header` | header APIM stamps on every analytics call |
| `analytics-audit-header` | second credential APIM stamps on `POST /analytics-machine/audit` |

Optional per environment, named in that environment's `optionalSecretNames` parameter when set:

| Secret | What it is | Set where |
|---|---|---|
| `notify-api-key` | function key eagle-notify accepts on `POST /api/events` | where `notifyApiBase` is configured |
| `edge-secret` | value eagle-edge's Front Door rule set stamps as `X-Edge-Secret` | where Front Door fronts the app |
| `openshift-token-<env>` | ServiceAccount token the sync writes OpenShift Secrets with | every environment that syncs |
| `dev-openshift-token` | the same, for `6cdc9e-dev` | `demi-kv-test` only |
| `extraction-job-api-key` | registry key the Container Apps extraction job sends as `X-Api-Key`; principal `extraction-job`, `demi-service-write` | test, where the job runs. Absent, `scripts/infra-preflight.sh` skips the job and the workflow deploys the rest |

The secret sync does not map `apim-gateway-secret`, `edge-secret`, `analytics-shared-header` or
`analytics-audit-header`. `demi-secret-rotator-<env>` owns those four; see the eagle-demi README,
"Secret rotator", and [[API-Gateway]] "Rotation".

## OpenShift side

Each synced namespace carries a ServiceAccount `secret-sync` with a Role. The Role lets it read Secrets, `update` the named ones and patch the mapped workloads for the restart. It has no `create`, because `create` would let the ServiceAccount mint any Secret, including another account's token.

A mapped Secret must exist in the namespace before its mapping entry is added. The token is read
once after the Role is applied and stored in the vault as `openshift-token-<env>` (or
`dev-openshift-token` for `6cdc9e-dev`) — never in GitHub. Revoking it is deleting the token
`Secret`; OpenShift issues a fresh one on request, and the vault entry is updated to match.

## See also

- [[Azure-Environments]] — the estate this Function app and vault sit in
- [[Operating-DEMI-in-Azure]] — deploy and verify
