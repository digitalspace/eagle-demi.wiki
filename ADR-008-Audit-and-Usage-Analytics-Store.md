# ADR-008: Audit and Usage Analytics Store

## Status

**Accepted** — merged as [#90](https://github.com/digitalspace/eagle-demi/pull/90), deployed to
staging (`c4b0a8-test-rg`). Not deployed to prod: `main.bicep` has never been applied there, so the
writer is inert in prod until it is.

## Context

DEMI had no audit trail. There was no record of who published a document, who deleted a project, or
who was issued an API key — and no usage data either, so questions like "what do people search for"
had no answer. The requirement arrived as two things at once, and the first design mistake available
was to treat them as one:

| | Audit | Usage analytics |
|---|---|---|
| Volume | thousands/day | millions/month |
| Query | exact rows, "who touched X" | aggregates, trends |
| Retention | 7 years, compliance-driven | 13 months |
| Identity | must be recorded | must be minimised |
| Deletion | must **not** be possible | must be honoured on request |

The last two rows are irreconcilable in one table. Everything below follows from taking them
seriously.

An earlier attempt at this exists in the repo's history: a Cosmos container writer
(`src/repositories/audit.js`) and an `AppTraces`-based query layer with KQL saved searches, a
workbook and a Power BI model. Neither ran — both depended on a `logger.event()` that was never
committed — and both were deleted in #90.

## Decision

**Azure Monitor Logs, two custom tables, written through a Direct data collection rule.**

```
demi-api (UAMI demi-identity-<env>)
  │  auditEvent() / analyticsEvent() → in-memory buffer → flush 1s / 100 rows / 800KB
  ▼  POST, managed-identity bearer token, no secret anywhere
Direct DCR ── transform masks SourceIp to two octets
  ├─ DemiAudit_CL    Analytics plan,  730d queryable / 2556d total
  └─ DemiEvents_CL   Auxiliary plan,  400d
                          │ summary rule, hourly
                          ▼
                 DemiEventsHourly_CL   Analytics plan, 730d
```

### What gets a row

**Audit records authenticated create, update and delete.** That is the whole rule, and it is written
down because the way this trail acquired holes was not a broken audit call — it was handlers added
later that nobody thought to check against anything.

Applied as a checklist against every route carrying `authMiddleware + requireWrite`, it found seven
missing at once, including all three boundary mutations, which no amount of reading the code for
"interesting gaps" had surfaced. Check the next handler against the rule rather than against memory.

| Action | Written by |
|---|---|
| `project.create` / `.update` / `.delete` | `controllers/nosql/project.js` |
| `document.create` | `controllers/nosql/document.js` — twice: the JSON route, and the upload route with `detail.via = 'upload'` |
| `document.update`, `document.publish` / `.unpublish`, `document.delete` | `controllers/nosql/document.js` |
| `document.ingest` | both chunk-ingest paths, `detail.streamed` distinguishing them |
| `document.download` | only when the document is unpublished |
| `boundary.create` / `.update` / `.delete` | `controllers/nosql/boundary.js` |
| `apikey.create` / `.revoke` | `controllers/nosql/api-key.js` |
| `wildfire.sync` | `controllers/wildfire.js` |

Two shapes worth keeping consistent when adding the next one:

- **One row per request, never per item.** `document.ingest` writes once for a document, not once
  per chunk (~1.13M of those); `wildfire.sync` writes once for a job that patches every project. The
  counts go in `detail`. A test asserts `rows == requests` for exactly this reason.
- **A second door onto the same action reuses the action name**, with a `detail` field separating
  them — `document.create` with `via: 'upload'`. Two names would make "who created documents" a
  query a reader has to remember to union.

Deliberately **not** recorded: reads (a download is the moment content leaves, and that one is
audited); denied and failed requests; unauthorised reads, which return 404 by design, so a row would
announce the existence of the thing being hidden.

### Why not a database

The obvious alternative was a Cosmos container, which is what the earlier attempt built. Rejected on
what it costs to *finish*, not on storage price:

| Option | Year-7 steady state | Still to build |
|---|---|---|
| **Azure Monitor (this)** | ~$1.60/mo | nothing — query engine, RBAC, retention, rollups, REST API included |
| Cosmos serverless | ~$3.50/mo audit alone | schema, indexes, TTL job, query endpoint, paging, dashboards |
| Postgres Flexible B1ms | ~$13/mo floor | same, plus patching and HA |
| Blob + parquet | ~$0.30/mo | writer, compaction, and a query engine |

At DEMI's volume the storage price is decision noise; engineering time is not. Second-order: every
Cosmos query burns RU forever, while Analytics-plan queries cost nothing however hard a future UI
hits them.

### Why two tables and two plans

`DemiAudit_CL` is small, identity-bearing and kept seven years. The Analytics plan makes interactive
queries free, which is what lets a UI read it without a per-query bill.

`DemiEvents_CL` is large and low-value per row. The Auxiliary plan ingests at roughly a twentieth of
the Analytics rate, and an hourly summary rule rolls it into a small Analytics table so dashboards
never scan the cheap tier. This is the mechanism that makes one workspace serve both workloads.

### Why its own workspace

`demi-logs-<env>` sets `workspaceCapping.dailyQuotaGb`, which **stops collection for the rest of the
day** once hit. That is the right backstop for application logs and unacceptable for a compliance
record — a chatty error path would take the audit trail down with it. Removing the cap to make room
trades one safety for the other; a second, uncapped workspace keeps both.

### Diagnostic settings: the authenticated changes the app cannot see

The same rule one layer down. Two changes are authenticated, consequential, and invisible to the
app's own trail because they never pass through it:

| Signal | Resource | Answers |
|---|---|---|
| `AppServiceAuditLogs` | `demi-api-<env>` | who signed in to Kudu/SCM and deployed |
| `ControlPlaneRequests` | `demi-cosmos-<env>` | who changed containers, throughput, firewall or RBAC |

Both land in `demi-audit-<env>`, for the reason in the section above: a record a daily cap can drop
is not an audit record. Cosmos needs `logAnalyticsDestinationType: 'Dedicated'`, or the rows
disappear into the shared `AzureDiagnostics` column soup and `CDBControlPlaneRequests` never appears
as a table at all. Name the settings distinctly from the landing zone's own `setByPolicy-*` — a
colliding name has the two overwrite each other on every deploy.

Deliberately off, all three the "switch on for the length of an incident" kind:
`AppServiceHTTPLogs` (`middleware/http-logger.js` already ships method, path, status, duration, IP
and `principal` per request, and the platform version carries no principal — more cost, less
information), Cosmos `DataPlaneRequests` (one row per operation), and storage data-plane logs (the
`document.download` audit row names the *person*, which a storage log cannot).

### Why anonymous identity expires instead of being deleted

For **anonymous** callers, `AnonId` and `SessionId` in `DemiEvents_CL` are HMACs under a salt that
rotates every 24 hours. No deletion path is therefore needed for a table plan that has no cheap
targeted delete — identity stops being linkable by construction rather than by anyone remembering
to act.

`SessionId` was originally stored raw. It is caller-supplied and stable for as long as the client
reuses it, so joining on it re-linked a person's searches straight across the salt rotation, which
defeated the entire argument. Caught in review.

### Why signed-in activity is deliberately NOT anonymous

The rotation above is a privacy property for the public, not a blanket policy, and applying it to
everyone was a mistake in the first version.

A signed-in caller is attributable. `DemiEvents_CL` and `DemiAudit_CL` both carry `ActorId`
(Keycloak `sub`, stable across a rename), `ActorName` (`preferred_username`, readable without a
Keycloak lookup) and `ActorType`. Anonymous rows leave all three empty and keep only the rotating
hash. The reason is simple: *which of our people searched for this* is exactly the question this
data will be asked, and a table that cannot answer it is not worth keeping.

**Stated plainly, because it is a real trade:** `DemiEvents_CL` now holds staff identity for 400
days. That is a deliberate choice about accountability for privileged access, not an oversight, and
it does not extend to the public — whose rows remain unlinkable after 24 hours.

### The four actor types, and why the distinction is not cosmetic

| Type | Credential | Recorded as |
|---|---|---|
| `user` | Keycloak bearer token with `sub` | the person, by `sub` and username |
| `service` | Keycloak service account (`client_credentials`) | the client, by `clientId` / `service-account-<clientId>` |
| `api-key` | registry key, own roles and expiry | the key id |
| `break-glass` | shared `ADMIN_API_KEY` | the credential, never a person |
| `anonymous` | none | nothing |

Two defects here were found only by looking at real rows, and both wrote a *false* audit record
rather than a missing one — which is worse, because a gap is visible and a wrong name is not:

- The first version typed on `keyId || azp`. A real person signing in through `eagle-admin-console`
  carries `azp`, so they were filed as a service; the break-glass key carries neither, so a shared
  credential was filed as a person.
- Keycloak **service accounts** carry a `sub` like any token, so testing `sub` first recorded a
  shared client secret as a human being — on the Track/ENGAGE service-to-service path, in a table
  kept for seven years. Service accounts are now classified before the human branch, and
  break-glass detection requires `sub` to be absent so an identified caller cannot be laundered
  into the shared bucket.

### Why masking lives in the DCR, not the app

The transform masks `SourceIp` to two octets at ingest, so it cannot be bypassed by whatever calls
the ingestion endpoint. The one path that goes around it is the failure path — when a flush is
abandoned, the rows go to the application logger instead — so that path redacts by hand: audit rows
keep everything but the IP, analytics rows keep only their shape.

### Why fire-and-forget rather than fail-closed

The writer never blocks or fails a request. On giving up it drops the payload into the error log and
a severity-1 alert fires on that — NIST SP 800-53 **AU-5**'s "alert and continue", which is also what
CloudTrail and Azure Activity Log do.

Failing closed was considered and rejected on two grounds. The audit call happens *after* the
mutation, so a 500 would report an already-applied publish as failed, and the caller would retry.
And a separate Cosmos container can never be atomic with the entity write anyway, so awaiting it
buys a probability, not a guarantee. If a hard regulatory gate ever appears, the correct answer is
the outbox pattern — audit row in the same container and partition as the entity, one transactional
batch — not awaiting a remote API.

## Consequences

**Accepted:**

- Not legally tamper-proof. A workspace Contributor can Purge or shorten retention. True
  immutability needs an export to an immutable-policy blob container.
- Ingest latency is 20s to several minutes, so a UI cannot show an action "just now".
- Auxiliary tables have no alert rules, no data export rules, single-table KQL, and queries billed
  per GB scanned.
- Not a product-analytics tool: funnels are hand-written KQL, with no session stitching.
- The buffer is in memory, so a forced kill loses up to one flush interval. `app.hook.appTerminate`
  covers graceful recycles, which is every recycle observed.

**Traps worth writing down, each one paid for once:**

- Total retention past two years takes only whole years from a fixed list — 2555 is rejected, 2556
  is correct.
- A summary rule creates its destination table at the *workspace* default retention if the table
  does not exist yet. Declare it, and make the rule depend on it.
- **Same failure, second form:** a built-in table fed by a diagnostic setting also sits at the
  workspace default. `AppServiceAuditLogs` and `CDBControlPlaneRequests` were both at 30/30 in
  `demi-audit-test` — measured, not assumed — so both are declared at 90/730. They take no `plan`
  and no `schema`: Azure owns those, and only retention is ours. A `what-if` shows them as **Modify**
  rather than Create, because Azure pre-declares built-in table definitions in every workspace —
  which is also why the retention PUT works on the first deploy rather than needing the data to
  land first.
- `DemiEvents_CL` returns **zero rows to a direct query** long after ingestion, while the summary
  rule reads it happily. Trust the DCR metrics and the rollup, not a direct count. This looks
  exactly like a broken pipeline and is not.
- `host.json`'s `logging.applicationInsights` governs the Functions **host** process. Application
  logs ship from the **worker** via `useAzureMonitor()` at `samplingRatio` 1.0 and are unaffected by
  it. Sampling settings there cannot protect audit lines, and excluding `Trace` removes the only
  backpressure valve on the telemetry class that scales with traffic.
- **A deploy is not live when the deployment record says so.** App Service does a blue/green
  container swap: the Kudu record reaches status 4 within seconds of the upload, while the OLD
  container serves 100% of traffic for roughly another 2m15s. Verify from outside with the
  `BUILD_ID` stamped into the package and echoed by `/api/config` — never from the deployment
  record, and never from audit rows, whose ingestion lag makes them describe the previous container.
- **Never issue stop or restart while `State: Starting`.** It cancels the incoming container and
  hands traffic back to the previous one. Doing this during an investigation restored the old build
  for six minutes and made a good deploy look broken.
- **Do not run a manual deploy against an app CI also deploys.** Two landing close together means
  the second container is never created; `push to main` already deploys staging.

## Cost controls

**Run rate: ~450 CAD/month on `c4b0a8-test-rg`, measured 2026-08-23 and rising.**

The earlier figure here — 18.71 CAD over "12 days", a run rate near 47 CAD/month — was wrong by
roughly 9x, and wrong for a knowable reason: the resource group did not exist before 2026-08-10, so
that average spread about two days of real billing across twelve. Cost Management ActualCost, daily
granularity, Aug 16-22 inclusive: 105.18 CAD over 7 full days, mean 15.03 CAD/day, i.e. ~451
CAD/month. The trend is up, not flat — 12.53 on Aug 16 to 16.14 on Aug 22.

Where it goes, same query grouped by `ServiceName`: Azure AI Search 41.2% (two Basic services, kept
separate until DEMI reaches production), Defender for Cloud 27.7%, Virtual Network 10.2% (private
endpoints), Front Door 9.6%, App Service 6.8%. Application compute and data are noise — Cosmos is
0.4% and Foundry Models round to zero. This is a standing-charge estate; tuning the application
cannot move it.

**Reconciled against the code, and the budget is now under the run rate.**
`azure/modules/cost-budget.bicep` sets `budgetAmount = 400` against a comment measuring ~350
CAD/month on 2026-08-17. That measurement was right when taken; six days later the run rate passed
the budget. The guard therefore now fires on normal spend, which is the failure the comment itself
warns about. Raising it is a decision, not a correction — the shared resource group also bills
eagle-search and eagle-notify, and Azure Database for PostgreSQL (~12 CAD/month) appeared in the
group after this ADR was written.

Two budgets, because "keep costs down" and "never exceed the ceiling" are different controls: a
monthly anomaly guard (`budgetAmount`) and the absolute annual ceiling at 50,000 CAD. Both carry a
forecast notification, which is the only one that can arrive while the money is still unspent. Both
are resource-group scoped, so they are an honest lower bound on account spend, not a total.

## References

- [PR #90](https://github.com/digitalspace/eagle-demi/pull/90) — implementation and review thread
- `azure/modules/audit-logs.bicep`, `src/utils/audit.js`
- [[Environment-Reality-and-Operational-Gotchas]] — Power BI and Fabric licensing gate
