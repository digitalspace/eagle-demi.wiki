# Track feed — what DEMI needs, and from whom

**Status: an ASK, not a build.** Nothing in this page has been implemented, and nothing should be
until the credential question below is answered. Written 2026-08-24.

## The problem in one paragraph

Track (`epictrack-api`) owns the master project registry, and as of 2026-08-23 the Track project id
**is** the master project id across EPIC. DEMI already stores it that way: a DEMI project's `id` is
its `trackProjectId` verbatim (`GET /api/projects` returns `id: "1", trackProjectId: 1`), and
`createProject` refuses a project without one (`src/controllers/nosql/project.js:69-73`). What DEMI
does **not** have is any live connection to Track. Its entire Track dataset is a checked-in file —
`src/data/track_projects_enriched.json`, 382 records, committed 2026-07-29, read off disk at
`src/seed/sources.js` and never updated since.

So every project created, renamed, re-phased or withdrawn in Track since 2026-07-29 is invisible to
DEMI, and DEMI is what eagle-public's search reads. Because the rule is fail-closed — a Track
project with no Eagle counterpart is not public — the visible symptom is absence, not error: new
projects simply never appear, and nothing logs that they are missing.

## What we are asking for

Either direction closes it. **Option B is cheaper for Track and is the one we recommend.**

### Option A — DEMI pulls from Track

DEMI calls `GET /api/v1/projects` on epictrack-api on a schedule (nightly is sufficient; the data
changes at human speed) and reconciles.

What we need from Track:

1. **The base URL** of epictrack-api in each environment. We could not determine this ourselves —
   see "What we could not settle" below.
2. **A service credential**: a Keycloak client in the `eao-epic` realm with the `view` role and
   audience `epictrack-web`, issued to DEMI as a service account, not a person's token. This is the
   whole critical path — everything else here is a morning's work.
3. **Confirmation of the response contract**: we believe the endpoint is unpaginated and serves
   `epic_guid` per project. If it is paginated, or if the id field differs, say so.
4. **Whether deletes are observable.** If a project can disappear from Track, we need either a
   tombstone or an is-deleted flag; otherwise reconciliation is the only detector and it can only
   infer a delete from absence.

### Option B — Track pushes to DEMI

Track calls DEMI when a project changes. **This needs nothing built on our side and no credential
from yours** — the endpoint exists today:

```
PUT https://demi-api-test.azurewebsites.net/api/projects/<trackProjectId>
X-Api-Key: <key DEMI issues to Track>
Content-Type: application/json
```

The path id is the Track project id, because that is DEMI's own project id. The route is
authenticated and write-gated (`src/routes/api.js`, `authMiddleware` + `requireWrite`), and DEMI can
mint a scoped, revocable, expiring key for Track in minutes — see
[[Connecting-an-Application-to-DEMI]]. A key can be scoped to specific projects and carries only the
roles it is granted.

What we need from Track: a call on create, on update, and on whatever Track considers a withdrawal
or delete.

## What we are not asking for

- **No write access to Track.** Nothing in DEMI writes upstream, by design.
- **No database access.** An HTTP contract in either direction is enough.
- **No real-time guarantee.** Minutes or hours of lag is fine; months is not.

## What we could not settle ourselves

The namespace holding epictrack-api is recorded as `c8b80a` in one place and `c72cba` in another,
and **DNS cannot settle it**: `*.apps.silver.devops.gov.bc.ca` is a wildcard, so every candidate
hostname resolves to the router (142.34.194.118) whether or not a route exists behind it. Probed
2026-08-24 — `eagle-track-test`, `epictrack-api-test` and `track-test` on that domain all resolve
and all answer `503` from the router, which is what an unrouted host looks like. `track.eao.gov.bc.ca`
and `epictrack.eao.gov.bc.ca` do not resolve at all, so there is no public hostname to try.

This is not a question we can answer by probing harder. It needs someone who knows where Track runs.

## Why it is worth doing now rather than later

- Track ids are already the master ids, so a stale Track snapshot is not a stale side table — it is
  a stale primary key space.
- eagle-public's **test** search is already served by DEMI, so the gap is user-facing today, not at
  some future cutover.
- The reconciliation job that would catch a lost delete (planned, not built) is only meaningful once
  a live feed exists to reconcile against.

## See also

- [[Sync-Architecture]] — the current state of every sync path, including this gap
- [[Identity-Model]] — which id means what, and the unlinked-project rule
- [[Connecting-an-Application-to-DEMI]] — how DEMI issues a service key
