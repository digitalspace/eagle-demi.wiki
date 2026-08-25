# Sync Architecture

Decided 2026-08-23. This page is the authority on **how records get into DEMI**. Several older pages
describe alternatives that were considered and rejected — if one contradicts this page, this page is
right.

## The decision

**eagle-api pushes to DEMI on write, authenticated.**

It is explicitly **not** a MongoDB change-stream worker and **not** a poller. Both were considered.

```
Track  ──(live feed — TO BUILD)──────▶ DEMI Cosmos ──(indexers, PT5M)──▶ Azure AI Search
Eagle  ──(push on write — TO BUILD)──▶      ▲
                                            └── nightly reconcile + drift alarm (TO BUILD)
```

Nothing writes back into Eagle Mongo. Eagle's MongoDB is being retired; until then its projects and
document metadata are mirrored into DEMI Cosmos, and indexing continues to run against Cosmos as it
already does. Once the write contract is good enough, eagle-admin CRUDs into DEMI directly and the
mirror stops.

**Status: decided, not built.** The CRUD front door it will sit on already exists —
`src/routes/api.js:62-66` and `:73-94` expose create, read, update and delete for projects and
documents, behind `authMiddleware` + `requireWrite`, audited on every mutation. The push endpoint is
a thin idempotent front door onto controllers that already work, not a new subsystem.

## Why not a change-stream worker

eagle-search runs one (`eagle-search/worker/`), and it works: Mongo change streams, a resume token,
freeze-on-error, and `operationType: 'delete'`. It would have to be re-homed, given Mongo
credentials, and deployed into OpenShift — investment in a database we intend to delete.

More importantly, **most of what that worker does, DEMI does not need.** See below.

## Why not a poller

`src/seed/sources.js` already reads eagle-api over HTTPS rather than Mongo, and `GET /api/search`
(auth `project-system-admin`) returns the unpublished records `/api/public/search` hides — so a
poller was cheap to build. It fails on deletes: see the next section.

## What the push must carry

Both the **id and the label** for every `List` reference — `typeId` + `type`, `milestoneId` +
`milestone`, and so on — and the proponent as `proponentId` + `proponent`.

That is what makes a separate mirror of the `List` and `Organization` collections unnecessary, and it
is what closes the `proponent` facet DEMI cannot express today (Cosmos keeps `proponentName` and no
org id, so `and[proponent]=<ObjectId>` currently has no column to compare against).

## Deletes are the hard part

**eagle-api hard-deletes.** `findOneAndDelete`, no tombstone — prod carries **zero** `isDeleted`
documents. A deleted record leaves nothing behind: no row to poll, no flag to notice.

A push-only mirror therefore diverges silently the first time a push is lost — a network blip, a
restart mid-request — and a deleted document stays searchable indefinitely.

**So the push needs a reconciliation safety net**, modelled on `eagle-search/worker/full-sync.js:120-164`:
a nightly job that reads eagle-api's authenticated `GET /api/search`, compares id sets against
Cosmos, and **exits non-zero on drift** so the platform's job-failure alert fires. That job is the
only thing that will ever catch a lost delete.

A reconcile that cannot go red proves nothing. Test it by deleting a document directly in Mongo
without a push and asserting the job reports drift.

## What DEMI does NOT need to cascade

This is the biggest difference from eagle-search, and it is worth stating precisely because copying
that design in would be a large, security-sensitive mistake.

| Change | eagle-search | DEMI |
|---|---|---|
| Project `read[]` changes | re-transform every child document **and every chunk** | re-write child document `read[]` only |
| Project renamed | re-stamp `projectName` on every document and chunk | **nothing** — names resolved live |
| Document `read[]` changes | re-stamp every chunk of that document | **nothing** |

**Chunk visibility in DEMI is derived from the parent DOCUMENT at query time**
(`src/controllers/search.js:757-766`). A caller who cannot see the document cannot see its text, and
the chunk's own `read[]` is treated as a snapshot that may lag. That means a stale chunk ACL cannot
leak text on its own — which is exactly the property eagle-search buys with `resync.js`, `stamp.js`,
`awaitParents` and the `narrows` gate.

**Do not port that machinery into DEMI.** It has no counterpart here.

Project names are resolved live by `labelWithProjectNames` under the caller's own access, so a rename
cascades nothing either.

## What DEMI does cascade

Documents **are** gated on their own stamped `read[]` in the index, so a project's ACL change must
reach them. `src/controllers/nosql/project.js:~220` does this. It had two defects, **both closed by
#139**:

1. **It fired only on unpublish.** It now runs on *either* transition, so a re-publish restores the
   documents a previous unpublish narrowed.
2. **It overwrote `read[]` rather than intersecting it.** `constrainToProject`
   (`src/repositories/documents.js:~205-211`) is now the formula — the intersecting version of
   eagle-search's `worker/transform.js:90-97`, with the same three fail-closed branches. A document's
   own narrowing survives, and the cascade cannot widen an ACL. `ownRead` is captured lazily on the
   first cascade so every later one re-derives from the seeded value rather than a narrowed one.

The seed enforces the same invariant before it writes: `transformDocument` narrows each document
against its project's `read[]` (notification-parented rows have no project row and stay verbatim),
and `verifyItems` fails the run — dry run included — on any document that is public under a
non-public project.

## The Track side

**There is no live Track feed.** DEMI's Track data is `src/data/track_projects_enriched.json` — 382
records, committed `b5f386e` on 2026-07-29, read off disk at `src/seed/sources.js:120-127`, never
updated.

**Verified 2026-08-24: that contract already exists and has simply never been called.** DEMI's
project `id` IS the Track project id — `GET /api/projects` returns `id: "1", trackProjectId: 1` —
so `PUT /api/projects/<trackProjectId>` is the existing update route (`src/routes/api.js`,
`authMiddleware` + `requireWrite`), not something to build. `createProject` refuses a project with
no `trackProjectId` (`src/controllers/nosql/project.js:69-73`). Track needs only a key, which DEMI
can issue.

Since Track ids are now the master id ([[Identity-Model]]), a month-old snapshot is the largest open
risk in the whole design.

What it would take to close this, and who has to answer it, is written up as
[[Track-Feed-Request]] — including the finding that the namespace question cannot be settled by DNS,
because the OpenShift domain is a wildcard.

## The seed, for context

`src/scripts/seed-nosql.js` is the only Mongo→Cosmos path that exists today: full-corpus, dry-run by
default, run by hand over the App Service SSH tunnel, invoked by no workflow, keeping no cursor. It
reads eagle-api's **public** HTTP API, not Mongo.

The proof it is frozen: DEMI's document total is **60,578** — the exact number in that script's own
header comment — against prod's 61,582.

It remains the disaster-recovery path for `projects` and `documents`, both of which are fully
regenerable from public endpoints plus two checked-in files. `chunks` is not — see
[[Azure-Environments]] for the backup posture.

## See also

- [[Identity-Model]] — which id means what, and the `unlinked` anomaly rule
- [[Architecture]] — containers, the merge, the ACL model
- `ADR-002-Async-Processing-MongoDB-Queue` — why there is no queue
