# Deploying DEMI infrastructure

This page covers deploying DEMI's Bicep by hand with `scripts/deploy-infra.sh`. Deploying the API, the frontend and the PDF title worker is [[Operating-DEMI-in-Azure]].

## Deploy infrastructure

`scripts/deploy-infra.sh <env>` runs a what-if of the application layer. Flags go after `<env>`, in
any order:

- `--live` deploys instead of what-if.
- `--foundation` (with or without `--live`) includes the foundation layer too.
- Prod additionally needs `CONFIRM_PROD=yes` exported before `--live` is honoured.

Two layers, two module lists:

- **Foundation** — deployed only with `--foundation`: `identity`, `key-vault`, `cosmos-nosql`,
  `observability`, `audit-logs`, `foundry`, `ai-search`, `search-existing`, `apim`, `static-site`,
  `document-storage`, `document-intake`, `cost-budget`.
- **Application** — deployed on every run: `api-function-flex`, `devbox`, `secret-sync`,
  `availability`, `pdf-title-worker`, and the cost-reader role assignment.

**A change to any foundation module needs a `--foundation` run.** The script compares the commit of
the newest successful `infra-fnd-*` deployment against the working tree. If a foundation module
changed since then, or no such deployment exists, it refuses a `--live` application run and warns
on a what-if.

A change to `azure/main.bicep` or a `.bicepparam` file only warns.

An application-mode what-if lists the foundation's resources under "ignore", not as deletions,
because the application template does not manage them. A missing foundation resource fails the
application run with `ResourceNotFound` on its `existing` lookup.

**A new environment needs `--foundation --live` first**, then application runs after.

Each run names its ARM deployment `infra-fnd-<sha>-<hhmmss>` with `--foundation` and `infra-app-<sha>-<hhmmss>` without. `<sha>` is the short HEAD commit, or `manual` when git cannot read it, and `<hhmmss>` is the UTC start time.

A foundation deployment takes about 4 to 6 minutes and an application deployment about 26 seconds to 1 minute (measured 2026-11-12, last 15 runs of each on test and prod). Some foundation runs take longer: the slowest of those 15 on test took about 21 minutes.

A failed Foundry module blocks `deploy-api-function-flex`, because the module's endpoint output never
resolves. Once the Foundry private endpoint is Approved, set `deployFoundryPrivateEndpoint=false` to
skip re-creating it.

### Name the optional secrets

`optionalSecretNames` in a param file lists the vault secrets the environment holds. The template
cannot see the vault, so a name states that the secret exists. `deploy-infra.sh` reads the list as
literal strings, so a name cannot contain `${environmentName}`.

| Secret left unnamed | Effect |
|---|---|
| `notify-api-key` | No eagle-notify push |
| `access-gate-password` | `POST /api/gate` answers 404 while the `public` config document has `ACCESS_GATE` false, as in prod, and 503 when it is true. The flag is set apart from the secret on purpose |
| `openshift-token-<env>`, plus `dev-openshift-token` on the nonprod vault, which also serves 6cdc9e-dev | No secret-sync app deploys (`syncNamespaces`) |

### Repoint audit rows

`analyticsDcrEndpoint` and `analyticsDcrImmutableId` send privileged-action audit rows to
`EagleAudit_CL` in `analytics-logs-<env>`; usage counters stay on DEMI's own rule. Existing
`DemiAudit_CL` rows cannot move, because the Logs Ingestion API overwrites a `TimeGenerated` older
than two days. They age out, and `analyticsWorkspaceCustomerId` lets `GET /admin/audit` read both.

### Apply a Cosmos indexing policy alone

`scripts/apply-cosmos-index.sh <test|prod> <container> [--live]` compares the indexing policy
declared for the container in `azure/modules/cosmos-nosql.bicep` with the live one on
`demi-cosmos-<env>`, and prints the diff. It is a dry run unless `--live` is given; prod `--live`
also needs `CONFIRM_PROD=yes`. Use it for an index-only change instead of a `--foundation --live`
run.

Cosmos rebuilds the index in the background, so queries on an added path may scan until it finishes.
