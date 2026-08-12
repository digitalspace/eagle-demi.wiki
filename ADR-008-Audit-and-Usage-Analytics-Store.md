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

### Why identity expires instead of being deleted

`AnonId` and `SessionId` in `DemiEvents_CL` are HMACs under a salt that rotates every 24 hours. No
deletion path is therefore needed for a table plan that has no cheap targeted delete — identity
stops being linkable by construction rather than by anyone remembering to act.

`SessionId` was originally stored raw. It is caller-supplied and stable for as long as the client
reuses it, so joining on it re-linked a person's searches straight across the salt rotation, which
defeated the entire argument. Caught in review.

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
- `DemiEvents_CL` returns **zero rows to a direct query** long after ingestion, while the summary
  rule reads it happily. Trust the DCR metrics and the rollup, not a direct count. This looks
  exactly like a broken pipeline and is not.
- `host.json`'s `logging.applicationInsights` governs the Functions **host** process. Application
  logs ship from the **worker** via `useAzureMonitor()` at `samplingRatio` 1.0 and are unaffected by
  it. Sampling settings there cannot protect audit lines, and excluding `Trace` removes the only
  backpressure valve on the telemetry class that scales with traffic.

## Cost controls

Measured 2026-08-12: 18.71 CAD over 12 days on `c4b0a8-test-rg`, a run rate near 47 CAD/month.

Two budgets, because "keep costs down" and "never exceed the ceiling" are different controls: a
monthly anomaly guard at 150 CAD, and the absolute annual ceiling at 50,000 CAD. Both carry a
forecast notification, which is the only one that can arrive while the money is still unspent. Both
are resource-group scoped, so they are an honest lower bound on account spend, not a total.

## References

- [PR #90](https://github.com/digitalspace/eagle-demi/pull/90) — implementation and review thread
- `azure/modules/audit-logs.bicep`, `src/utils/audit.js`
- [[Environment-Reality-and-Operational-Gotchas]] — Power BI and Fabric licensing gate
