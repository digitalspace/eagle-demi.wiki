# Deploying DEMI infrastructure

This page covers deploying DEMI's Bicep (`azure/main.bicep`) with the `Infrastructure` workflow, `.github/workflows/infra.yaml`. Deploying the API, the frontend and the PDF title worker is [[Operating-DEMI-in-Azure]]. The workflow list is [[CI-Workflows]].

## What triggers a run

| Trigger | Target | GitHub environment | What runs |
|---|---|---|---|
| Pull request that touches `azure/**` (not `azure/search/**`), the infra scripts or the workflow | test | `test-infra-plan` | What-if, written to the job summary. The identity cannot apply |
| Push to `main` with the same paths | test | `test-infra` | What-if and app settings check, then apply when the `test-infra` variable `INFRA_APPLY` is `true` |
| Manual run on `main` | test | `test-infra` | What-if and app settings check, then apply |
| Manual run on a `v*` tag | prod | `prod-infra` | What-if and app settings check, then apply |

A manual run on any other ref fails before it reads a secret. Fork and Dependabot pull requests are skipped, because they get no Azure token. A new run of a pull request cancels the one in progress; push and manual runs for one target queue.

| Manual-run input | Default | Effect |
|---|---|---|
| `what-if-only` | `false` | Stops after the what-if |
| `foundation` | `false` | Deploys the foundation layer too |

## Layers

Two layers deploy from one template, `azure/main.bicep`.

- **Foundation**: `identity`, `key-vault`, `cosmos-nosql`, `cosmos-alerts`, `observability`, `audit-logs`, `foundry`, `ai-search`, `search-existing`, `apim`, `static-site`, `document-storage`, `document-intake`, `cost-budget`.
- **Application**: `api-function-flex`, `secret-sync`, `pdf-title-worker`, `extraction-job`, `secret-rotator`, `availability`, `devbox` and the Cost Management Reader role assignment for the identity on the resource group.

A run deploys the foundation when the `foundation` input is on, when the resource group holds no successful `infra-fnd-*` deployment, or when a foundation file changed since the newest one. Foundation files are the modules above, `azure/main.bicep` and the `azure/main.*.bicepparam` files. The preflight compares the commit in that deployment's name with `HEAD`.

An application-only what-if lists the foundation's resources as ignored, not as deletions. Each run names its ARM deployment `infra-fnd-<sha>-<hhmmss>` or `infra-app-<sha>-<hhmmss>`, with the short commit and the UTC start time.

A foundation deployment takes about 4 to 6 minutes and an application deployment about 26 seconds to 1 minute (measured 2026-11-12, last 15 runs of each on test and prod). The slowest foundation run of those on test took about 21 minutes. The job stops at 60 minutes.

A failed Foundry module blocks `deploy-api-function-flex`, because the module's endpoint output never resolves. Once the Foundry private endpoint is Approved, set `deployFoundryPrivateEndpoint=false` to skip re-creating it.

## Deploy to test

1. Open a pull request that changes `azure/**`. Read the what-if in the job summary of the `What-if test` job.
2. Merge it. The push to `main` runs the what-if again and applies when `INFRA_APPLY` is `true` on `test-infra`.
3. When `INFRA_APPLY` is not `true`, run the workflow by hand on `main`: `gh workflow run infra.yaml --ref main`. Add `-f what-if-only=true` to stop after the what-if.
4. Add `-f foundation=true` to deploy the foundation layer regardless of what changed.

## Deploy to prod

The prod identity and the `prod-infra` environment come from "Set up an environment" below. An environment's first apply needs the document backup module deployed first; see "Run by hand" below.

1. Tag the release ([[Release-Process]]) and confirm the same change applied on test.
2. Run the what-if: `gh workflow run infra.yaml --ref <tag> -f what-if-only=true`. Read the job summary.
3. Run the apply: `gh workflow run infra.yaml --ref <tag>`. The guard job accepts only `v*` tags for prod; the set-up gives `prod-infra` the same tag policy.

## What the preflight checks

`scripts/infra-preflight.sh <test|prod>` runs before the what-if. It needs no devbox and no `oc`. It exits 3 and refuses the deploy when a check fails.

| Check | Source | Result when it fails |
|---|---|---|
| Every secret name the app resolves is in `demi-kv-<env>` | Names from `requiredSecretNames` in `key-vault.bicep` and `optionalSecretNames` in the param file, listed through ARM | Refuses. Set the value with `az keyvault secret set` from the devbox, then rerun |
| `extraction-job-api-key` is in the vault | Same list | The extraction job module is skipped; every other module deploys |
| The `DEVBOX_SSH_PUBLIC_KEY` variable is an OpenSSH public key and equals the key of `demi-devbox-<env>` | Variable on the GitHub environment; live key from `az vm show` | Refuses, because ARM cannot change the key of an existing VM |

When `deployDevbox` is on, the preflight also outputs `devbox_exists`, which says whether `demi-devbox-<env>` exists. It is an output, not a check, so it never refuses the deploy. The what-if and apply steps receive it as `DEVBOX_EXISTS`, and the param files read it as `devboxExists`.

When the VM exists, the template deploys it without its OS disk type; the type is set only when the VM is created. Azure reports the type as null while a VM start or stop is in flight, and refuses a write that carries it as a disk type change.

After the apply, `scripts/infra-postdeploy.sh <test|prod>` checks `demi-api-fc-<env>`. `EAGLE_API_BASE` must be set, six credential settings must be Key Vault references, and the platform must report each reference as resolved. It also queries Application Insights for the boot log line `[config] Key Vault reference did not resolve` written since the apply started.

A reference that is not `Resolved`, or that boot log line, stops and starts the app once and exits 4. A lost setting (`EAGLE_API_BASE` missing, or a credential setting that is not a Key Vault reference) exits 4 with no restart.

The check runs after a failed apply too, because a partial apply can reach the app settings.

Then `scripts/check-api-functions.sh <env>` checks that each function an app setting turns on is registered. A function the deploy added registers only on the next API code deploy, so the check warns and names the workflow to rerun ([[CI-Deploy-Workflows]]). For test that is `azure-deploy-staging-api.yaml` on `main`. For prod it is `gh workflow run azure-deploy-prod.yaml --ref <tag> -f version=<tag>`, with `<tag>` the live tag, because the prod environment accepts only `v*` tag refs. After the rerun, check again with `scripts/check-api-functions.sh <env>`.

The what-if summary lists resource paths and change types only. Property values can hold a setting, so none is printed. What-if does not show app settings. It does not evaluate a resource whose name or condition depends on another resource in the same deployment; the summary lists that resource as Unsupported, with its id and the reason.

## What the app settings check does

An apply writes each function app's app settings as a whole collection, so it deletes any setting the Bicep module does not name. What-if never shows app settings, so a setting added by hand would go without a trace.

On a push to `main` and on a manual run, a step after the what-if compares the setting names that are live on `demi-api-fc-<env>`, `demi-pdf-title-<env>`, `demi-secret-rotator-<env>` and `demi-secret-sync-<env>` with the names their modules declare. The step is `scripts/infra-appsettings-check.sh <env>`. It prints names only, never values. When a live name is missing from the modules, the run fails before the apply.

To clear a failure, add the setting to the module's `appSettings` block, or remove it from the app.

The check does not run on pull requests, because the identity that runs the what-if cannot list app settings.

## Set up an environment

`scripts/bootstrap-infra.sh [--dry-run] --env <test|prod> <resource-group>` creates the identities, custom roles and federated credentials the workflow signs in with. It runs once per environment, by hand, as someone who can create roles and role assignments there. Rerunning updates the roles in place.

| Environment | Identities | GitHub environments |
|---|---|---|
| test | `eagle-demi-infra-plan-test` (what-if only), `eagle-demi-infra-test` | `test-infra-plan`, `test-infra` |
| prod | `eagle-demi-infra-prod` | `prod-infra` |

Each GitHub environment holds the secrets `AZURE_CLIENT_ID` and `AZURE_TENANT_ID`, and the variables `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP` and `DEVBOX_SSH_PUBLIC_KEY`. The script prints the command that reads each value. `test-infra` also holds `INFRA_APPLY`. A run against an environment without this set-up fails at `Check az version and target`, because `AZURE_RESOURCE_GROUP` is empty. A new environment needs a foundation run first; the preflight selects it when no `infra-fnd-*` deployment exists.

## Add a private endpoint subnet

The landing zone's endpoint subnet can run out of addresses, and its VNet cannot be extended. A param then points one account's endpoint at a subnet of its own: `intakePrivateEndpointSubnetId` for the intake account, `documentPrivateEndpointSubnetId` for the documents account. Empty means the endpoint uses `privateEndpointSubnetId`. Test sets both. Prod sets neither, so its endpoints use the shared subnet.

On test the documents endpoint is `demi-docs-pe-test`, in `snet-demi-pe-test`: 10.46.52.0/28 in `c4b0a8-test-vwan-spoke`, the last free block in that VNet. It has the network security group `snet-demi-pe-test-nsg`, private endpoint network policies `Disabled`, no route table and no delegation.

The pipeline does not create the subnet or its NSG. The identity `eagle-demi-infra-<env>` cannot write subnets, and policy requires the NSG to be set when the subnet is created ([[BC-Gov-Azure-Landing-Zone]]). To add one:

1. Someone with rights on the networking group creates the subnet with its NSG in one call.
2. Put the subnet id in the param file.
3. From a checkout that has the param, the same person runs `scripts/bootstrap-infra.sh --env <env> <resource group>`. `--dry-run` prints what it would write. The script reads every `*SubnetId` param in `azure/main.<env>.bicepparam` and grants `eagle-demi-infra-<env>` the custom role `eagle-demi-subnet-join-<env>` on each of those subnets. The role holds `Microsoft.Network/virtualNetworks/subnets/join/action`, which an endpoint needs to join a subnet.

The endpoint's DNS zone group is not in the Bicep. A landing-zone policy adds it after the endpoint exists.

## Name the optional secrets

`optionalSecretNames` in a param file lists the vault secrets the environment holds. The template cannot see the vault, so a name states that the secret exists. The preflight reads the list as literal strings, so a name cannot contain `${environmentName}`.

| Secret left unnamed | Effect |
|---|---|
| `notify-api-key` | No eagle-notify push |
| `access-gate-password` | `POST /api/gate` answers 404 while the `public` config document has `ACCESS_GATE` false, as in prod, and 503 when it is true. The flag is set apart from the secret on purpose |
| `openshift-token-<env>`, plus `dev-openshift-token` on the nonprod vault, which also serves 6cdc9e-dev | No secret-sync app deploys (`syncNamespaces`) |
| `extraction-job-api-key` | No extraction job module and no extraction budget |

## Repoint audit rows

`analyticsDcrEndpoint` and `analyticsDcrImmutableId` send privileged-action audit rows to `EagleAudit_CL` in `analytics-logs-<env>`; usage counters stay on DEMI's own rule. Existing `DemiAudit_CL` rows cannot move, because the Logs Ingestion API overwrites a `TimeGenerated` older than two days. They age out, and `analyticsWorkspaceCustomerId` lets `GET /admin/audit` read both.

## Run by hand

These deploys are not in the workflow.

| What | How |
|---|---|
| Document backup | `azure/modules/document-backup.bicep` with `azure/document-backup.<env>.bicepparam`; it writes a delete lock ([[Document-Backup]]) |
| `demi-search-prod` | `azure/ai-search.prod.bicepparam` ([[Azure-Environments]]) |
| One Cosmos indexing policy | `scripts/apply-cosmos-index.sh`, below |
| Search indexes, indexers, datasources | `scripts/demi-devbox.sh apply` ([[Operating-DEMI-Data-Plane]]) |

Deploy the document backup module before the first infrastructure apply on an environment. When the param file sets `backupSweepSchedule`, `azure/main.bicep` reads the identity `eagle-backup-sweep-<env>` as an existing resource, and the module creates that identity. Without it the apply fails.

A setting set by hand on a function app is deleted by the next apply. A push or manual run fails first, as in [What the app settings check does](#what-the-app-settings-check-does).

### Apply a Cosmos indexing policy alone

`scripts/apply-cosmos-index.sh <test|prod> <container> [--live]` compares the indexing policy declared for the container in `azure/modules/cosmos-nosql.bicep` with the live one on `demi-cosmos-<env>`. It prints the diff and applies nothing unless `--live` is given. Prod `--live` also needs `CONFIRM_PROD=yes`, a fetch of `origin/main`, and `cosmos-nosql.bicep` identical to `origin/main`. Use it for an index-only change instead of a foundation run.

Cosmos rebuilds the index in the background, so queries on an added path may scan until it finishes.
