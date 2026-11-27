# ADR-008: Audit and Usage Analytics Store

## Status

Accepted 2026-08-12, merged as [#90](https://github.com/digitalspace/eagle-demi/pull/90).

Amended by the eagle-analytics repoint. `auditEvent()` writes to `EagleAudit_CL` in `analytics-logs-<env>`, the EPIC-wide audit table owned by eagle-analytics, with `SourceApp: eagle-demi` on every row.

`EagleAudit_CL` keeps rows 7 years and holds every EPIC app's rows, so readers filter on `SourceApp`. Usage events go to `DemiEvents_CL` in `demi-audit-<env>` through DEMI's own DCR (data collection rule), and the events endpoint falls back to the audit one. The Log Analytics query API keys on the workspace `customerId` GUID, not its resource id.

`AUDIT_STREAM_NAME` must match the DCR: analytics accepts only `Custom-EagleAudit_CL` and DEMI's takes only `Custom-DemiAudit_CL`. A mismatch drops rows silently at ingest.

Nothing has written `DemiAudit_CL` since early September 2026, because test and prod set `AUDIT_STREAM_NAME` to `Custom-EagleAudit_CL`. Its rows keep their 2556-day retention, and `GET /admin/audit` unions both tables until they age out. `DemiEvents_CL` and its hourly rollup are unchanged.

No rows were migrated, because the Logs Ingestion API overwrites a `TimeGenerated` older than two days with the time of ingest.

## Context

DEMI had no audit trail: no record of who published a document, deleted a project or was issued an
API key, and no usage data either. The requirement arrived as two things at once, and treating them
as one was the first mistake available:

| | Audit | Usage analytics |
|---|---|---|
| Volume | thousands/day | millions/month |
| Query | exact rows, "who touched X" | aggregates, trends |
| Retention | 7 years, compliance-driven | 13 months |
| Identity | must be recorded | must be minimised |
| Deletion | must not be possible | must be honoured on request |

The last two rows are irreconcilable in one table. Everything below follows from taking them
seriously.

## Decision

Azure Monitor Logs, two custom tables, written through a Direct data collection rule.

```
demi-api (UAMI demi-identity-<env>)
  │  auditEvent() / analyticsEvent() → in-memory buffer → flush 1s / 100 rows / 800KB
  ▼  POST, managed-identity bearer token, no secret anywhere
Direct DCR ── transform masks SourceIp to two octets
  ├─ DemiAudit_CL    Analytics plan,  730d queryable / 2556d total
  └─ DemiEvents_CL   Auxiliary plan,  400d
                          │ two summary rules, hourly
                          ├─▶ DemiEventsHourly_CL     Analytics plan, 730d  (events, users)
                          └─▶ DemiDownloadsHourly_CL  Analytics plan, 730d  (downloads, bytes per document)
```

### What gets a row

Audit records authenticated create, update and delete. That is the whole rule, and a handler added
later is checked against it rather than against memory.

| Action | Written by |
|---|---|
| `project.create` / `.update` / `.delete` / `.push` | `controllers/nosql/project.js` |
| `document.create` | `controllers/nosql/document.js` — twice: the JSON route, and the upload route with `detail.via = 'upload'` |
| `document.update`, `.publish` / `.unpublish`, `.delete`, `.push` | `controllers/nosql/document.js` |
| `document.ingest` | both chunk-ingest paths, `detail.streamed` distinguishing them. Also one `failure` row for each ingest the route took up and did not finish: `detail.errorClass` is `bad-request` (refused before any write), `bad-request-partial` (a stream refused for a bad line after at least one batch was written), `cap-exceeded`, `write-incomplete`, `index-delete-incomplete` or `internal`, with `detail.status` (the HTTP status the caller got) and `detail.streamed`. An `internal` row adds `detail.errorName`, capped at 60 characters. No error message is stored. A host-reported extraction error is a 200 row with `detail.recordedError` |
| `document.download` | only when the document is unpublished |
| `boundary.create` / `.update` / `.delete` | `controllers/nosql/boundary.js` |
| `apikey.create` / `.revoke` | `controllers/nosql/api-key.js` |
| `wildfire.sync` | `controllers/wildfire.js` |

Two shapes stay consistent when adding the next one:

- **One row per request, never per item.** `document.ingest` writes once for a document, not once
  per chunk; `wildfire.sync` writes once for a job that patches every project. The counts go in
  `detail`, and a test asserts `rows == requests`.
- **A second door onto the same action reuses the action name**, with a `detail` field separating
  them — `document.create` with `via: 'upload'`. Two names would make "who created documents" a
  query the reader has to remember to union.

Requests with an `x-synthetic-probe` header skip the usage counter. The availability web test sends about 1,440 searches a day (every 5 minutes from 5 locations). The header is spoofable, so it never affects audit rows or access checks.

Not recorded: reads, except a download, which is the moment content leaves; denied requests; and
unauthorised reads. Those return 404 by design, so a row would announce the existence of the thing
being hidden. Two failures are recorded, because both can change stored chunks or index rows before
they stop: a failed chunk ingest, and a document delete that kept its row (`document.delete` with
outcome `failure`).

### Why not a database

A Cosmos container was the obvious alternative. It lost on what it costs to *finish*, not on
storage price:

| Option | Year-7 steady state | Still to build |
|---|---|---|
| **Azure Monitor (this)** | ~$1.60/mo | nothing — query engine, RBAC, retention, rollups, REST API included |
| Cosmos serverless | ~$3.50/mo audit alone | schema, indexes, TTL job, query endpoint, paging, dashboards |
| Postgres Flexible B1ms | ~$13/mo floor | same, plus patching and HA |
| Blob and parquet | ~$0.30/mo | writer, compaction, and a query engine |

At DEMI's volume the storage price is noise; engineering time is not. Analytics-plan queries are
free however hard a UI hits them, while every Cosmos query burns RU.

### Why two tables and two plans

The audit table is small, identity-bearing and kept seven years. It takes the Analytics plan.

`DemiEvents_CL` is large and low-value per row. It takes the Auxiliary plan at roughly a twentieth
of the ingest rate. An hourly summary rule rolls it into a small Analytics table, so dashboards
never scan the cheap tier.

### Why its own workspace

`demi-logs-<env>` sets `workspaceCapping.dailyQuotaGb`, which stops collection for the rest of the
day once hit. A chatty error path would take the audit trail down with it, so a second, uncapped
workspace holds the audit tables.

### Diagnostic settings: the authenticated changes the app cannot see

Two authenticated, consequential changes never pass through the app's own trail:

| Signal | Resource | Destination | Answers |
|---|---|---|---|
| `AppServiceAuditLogs` | `demi-api-<env>` | `demi-audit-<env>` | who signed in to Kudu/SCM and deployed |
| `ControlPlaneRequests` | `demi-cosmos-<env>` | `demi-audit-<env>` | who changed containers, throughput, firewall or RBAC |

Both land in `demi-audit-<env>`: a record a daily cap can drop is not an audit record. Cosmos needs
`logAnalyticsDestinationType: 'Dedicated'`, or the rows disappear into the shared `AzureDiagnostics`
column soup and `CDBControlPlaneRequests` never appears as a table. Name the settings distinctly
from the landing zone's own `setByPolicy-*`; a colliding name has the two overwrite each other on
every deploy.

Deliberately off, all three of the "switch on for the length of an incident" kind:

- `AppServiceHTTPLogs`: `middleware/http-logger.js` already ships method, path, status, duration, IP
  and `principal` per request, and the platform version carries no principal.
- Cosmos `DataPlaneRequests`: one row per operation.
- APIM gateway request logs (`GatewayLogs` / `ApiManagementGatewayLogs`): not available on the
  Consumption tier. An Application Insights logger on the APIM instance is the supported path there.

Storage data-plane logs are also off: the `document.download` audit row names the *person*, which a
storage log cannot.

### Why anonymous identity expires instead of being deleted

For anonymous callers, `AnonId` and `SessionId` in `DemiEvents_CL` are HMACs under a salt that
rotates every 24 hours. No deletion path is needed for a table plan with no cheap targeted delete:
identity stops being linkable by construction.

`SearchTerm` is free text the caller typed, and it is the one field with real disclosure risk.

`SessionId` is hashed, not stored raw. It is caller-supplied and stable while the client reuses it,
so a raw value would re-link a person's searches across the salt rotation.

### Why signed-in activity is deliberately not anonymous

The rotation above protects the public. A signed-in caller is attributable: `DemiEvents_CL` and
`DemiAudit_CL` both carry `ActorId` (Keycloak `sub`, stable across a rename), `ActorName`
(`preferred_username`) and `ActorType`. Anonymous rows leave all three empty and keep only the
rotating hash.

*Which of our people searched for this* is the question this data will be asked. So
`DemiEvents_CL` holds staff identity for 400 days, a deliberate choice about accountability for
privileged access. It does not extend to the public, whose rows are unlinkable after 24 hours.

### The actor types

| Type | Credential | Recorded as |
|---|---|---|
| `user` | Keycloak bearer token with `sub` | the person, by `sub` and username |
| `service` | Keycloak service account (`client_credentials`) | the client, by `clientId` / `service-account-<clientId>` |
| `api-key` | registry key, own roles and expiry | the key id |
| `break-glass` | shared `ADMIN_API_KEY` | the credential, never a person |
| `unknown` | authenticated, with neither `sub` nor a username | nothing |
| `anonymous` | none | nothing |

A wrong actor type writes a *false* audit record, which is worse than a gap. Two rules prevent it:

- Service accounts are classified before the human branch, because they carry a `sub` like any
  token. Typing on `keyId || azp` is wrong: a person signing in through `eagle-admin-console` also
  carries `azp`.
- Break-glass detection requires `sub` to be absent, so an identified caller cannot be laundered
  into the shared bucket.

### Why masking lives in the DCR, not the app

The transform masks `SourceIp` to two octets at ingest, so whatever calls the ingestion endpoint
cannot bypass it. The one path around it is the failure path: when a batch fails three times, the rows go
to the application logger, which redacts by hand.

That logger lands in `demi-logs-<env>`, which grants read more widely and has no masking transform. Audit rows keep everything but `SourceIp`. Usage rows keep only `TimeGenerated`, `EventName`, `ProjectId` and `Env`.

### Why fire-and-forget rather than fail-closed

The writer never blocks or fails a request. On giving up it drops the payload into the error log and
a severity-1 alert fires on that: NIST SP 800-53 AU-5's "alert and continue", which is also what
CloudTrail and Azure Activity Log do.

Failing closed was rejected for two reasons:

- The audit call happens *after* the mutation, so a 500 would report an already-applied publish as
  failed and the caller would retry.
- A separate store can never be atomic with the entity write.

A hard regulatory gate would call for the outbox pattern: the audit row in the same container and
partition as the entity, in one transactional batch.

## Consequences

Accepted:

- Not legally tamper-proof. A workspace Contributor can purge rows or shorten retention. True
  immutability needs an export to an immutable-policy blob container.
- Ingest latency is 20 seconds to several minutes, so a UI cannot show an action "just now".
- Auxiliary tables have no alert rules, no data export rules, single-table KQL, and queries billed
  per GB scanned.
- Not a product-analytics tool: funnels are hand-written KQL, with no session stitching.
- The buffer is in memory, so a forced kill loses up to one flush interval. `app.hook.appTerminate`
  covers graceful recycles.

Traps:

- Total retention past two years takes only whole years from a fixed list — 2555 is rejected, 2556
  is correct.
- A summary rule creates its destination table at the *workspace* default retention if the table
  does not exist yet. Declare the table, and make the rule depend on it.
- A built-in table fed by a diagnostic setting also sits at the workspace default. Declare
  `AppServiceAuditLogs` and `CDBControlPlaneRequests` at 90/730 with no `plan` and no `schema`:
  Azure owns those, and only retention is ours. A `what-if` shows them as **Modify** rather than
  Create, because Azure pre-declares built-in table definitions in every workspace.
- `DemiEvents_CL` returns zero rows to a direct query long after ingestion, while the summary rule
  reads it. Trust the DCR metrics and the rollup, not a direct count.
- `host.json`'s `logging.applicationInsights` governs the Functions *host* process. Application logs
  ship from the *worker* via `useAzureMonitor()` at `samplingRatio` 1.0 and are unaffected by it.
  Excluding `Trace` there removes the only backpressure valve on the telemetry class that scales
  with traffic.

## References

- `azure/modules/audit-logs.bicep`, `src/utils/audit.js`
- [[Environment-Reality-and-Operational-Gotchas]] — deploy verification and the Power BI licensing gate
- [[Azure-Environments]] — spend and budgets
- [[Operating-DEMI-Data-Plane]] — `GET /admin/audit` and `GET /admin/analytics`, the read path off this store
