# Sync Architecture

This page is the authority on **how records get into DEMI**. If another page contradicts it, this
page is right.

## The decision

**eagle-api pushes to DEMI on write, authenticated.** It is not a MongoDB change-stream worker and
not a poller; both were considered and rejected below.

```
Track  ──(static file, no live feed)──▶ DEMI Cosmos ──(indexers, PT5M)──▶ Azure AI Search
Eagle  ──(push on write)─────────────▶      ▲
                                            └── seed / --reconcile, run by hand
```

Nothing writes back into Eagle Mongo. Eagle's MongoDB is being retired; until then its projects and
document metadata are mirrored into DEMI Cosmos, and indexing runs against Cosmos.

## The push

`PUT /api/eagle/projects/{eagleId}` and `PUT /api/eagle/documents/{eagleId}` take it, both behind
`authMiddleware` + `requireWrite` and audited on every call. The wire contract — bodies, responses
and error codes — is in [[Connecting-an-Application-to-DEMI]].

The body carries the **raw Eagle record**, so DEMI holds the merge and transform rules and a push
and a re-seed produce the same row. DEMI, not the push, decides identity, visibility and extraction
state, and any enrichment block already on the row survives.

On the eagle-api side the caller is `api/helpers/demiPush.js`, called from the project and document
controllers on every write, publish and unpublish. It is **fire and forget**: nothing awaits it, so
a DEMI outage never fails an Eagle write. It retries once on a network error or a 5xx, gives up on
any 4xx, and logs the failure. It makes no call at all unless both `DEMI_API_BASE` and
`DEMI_APIM_KEY` are set, which is how the push stays off in an environment that has no DEMI.

Document pushes also carry `labels`: the resolved `List` names for the record's `type`,
`milestone`, `projectPhase` and `documentAuthorType` ObjectId references, so DEMI stores each label
beside its id and needs no mirror of the `List` collection. The proponent has no equivalent —
Cosmos keeps `proponentName` and no organisation id, so `and[proponent]=<ObjectId>` has no column
to compare against and that facet cannot be expressed.

## Why not a change-stream worker

eagle-search runs one (`eagle-search/worker/`), and it works: Mongo change streams, a resume token,
freeze-on-error, and `operationType: 'delete'`. It would have to be re-homed, given Mongo
credentials, and deployed into OpenShift — investment in a database intended for deletion. More
importantly, most of what that worker does, DEMI does not need. See below.

## Why not a poller

`src/seed/sources.js` already reads eagle-api over HTTPS rather than Mongo, and eagle-api's
authenticated `GET /api/search` returns the unpublished records `/api/public/search` hides, so a
poller was cheap to build. It fails on deletes.

## Deletes

**eagle-api hard-deletes.** `findOneAndDelete`, no tombstone. A deleted record leaves nothing
behind: no row to poll, no flag to notice, and no push to send. A deleted document therefore stays
in DEMI and stays searchable.

The only thing that can catch that is an id-set reconciliation between eagle-api and Cosmos. A
Functions timer (`reconcileEagle`, prod only) runs one nightly; the seed's `--reconcile` mode does
the same thing by hand.

## What DEMI does NOT cascade

This is the biggest difference from eagle-search, and it is worth stating precisely because copying
that design in would be a large, security-sensitive mistake.

| Change | eagle-search | DEMI |
|---|---|---|
| Project `read[]` changes | re-transform every child document **and every chunk** | re-write child document `read[]` only |
| Project renamed | re-stamp `projectName` on every document and chunk | **nothing** — names resolved live |
| Document `read[]` changes | re-stamp every chunk of that document | **nothing** |

**Chunk visibility in DEMI is derived from the parent DOCUMENT at query time.** Both chunk paths in
`src/controllers/search.js` fetch the parent documents under the caller's own access and drop any
chunk whose parent is not among them, logging the withheld count. A caller who cannot see the
document cannot see its text, and the chunk's own `read[]` is treated as an ingest-time snapshot
that may lag. A stale chunk ACL therefore cannot leak text on its own — which is the property
eagle-search buys with `resync.js`, `stamp.js`, `awaitParents` and the `narrows` gate.

**Do not port that machinery into DEMI.** It has no counterpart here.

Project names are resolved live by `labelWithProjectNames` under the caller's own access, so a
rename cascades nothing either.

## What DEMI does cascade

Documents **are** gated on their own stamped `read[]` in the index, so a project's ACL change must
reach them. `cascadeProjectVisibility` in `src/controllers/nosql/project.js` does this, on either
publish transition, so a re-publish restores the documents a previous unpublish narrowed. It runs
on `updateProject` and on a project push whose `isPublished` changed.

The formula is `constrainToProject` (`src/repositories/documents.js`) — the intersecting version of
eagle-search's `worker/transform.js`, with the same fail-closed branches. A document's own narrowing
survives and the cascade cannot widen an ACL. `ownRead` is captured lazily on the first cascade, so
every later one re-derives from the seeded value rather than from an already-narrowed one. The
derived ACLs are written to Cosmos and to the documents index in the same pass, because no document
list is a live read.

The seed enforces the same invariant before it writes: `transformDocument` narrows each document
against its project's `read[]` (notification-parented rows have no project row and stay verbatim),
and `verifyItems` fails the run — dry run included — on any document that is public under a
non-public project.

## The Track side

**There is no live Track feed.** DEMI's Track data is `src/data/track_projects_enriched.json` — 382
records, snapshot 2026-07-29, read off disk by `src/seed/sources.js`.

The route Track would call already exists. DEMI's project `id` **is** the Track project id — `GET
/api/projects` returns `id: "1", trackProjectId: 1` — so `PUT /api/projects/<trackProjectId>` is
the existing update route, behind `authMiddleware` + `requireWrite`, and `createProject` rejects a
project with no `trackProjectId`. Track needs only a key, which DEMI can issue.

What closing this would take, and who has to answer it, is [[ADR-009-Track-Feed]] — including the
finding that the namespace question cannot be settled by DNS, because the OpenShift domain is a
wildcard.

## The seed, for context

`src/scripts/seed-nosql.js` is the only bulk Eagle→Cosmos path: full-corpus, dry-run by default,
run by hand on the devbox VM ([[Operating-DEMI-in-Azure]] § Reach the data plane), invoked by no
workflow, keeping no cursor. It reads
eagle-api's **public** HTTP API at `EAGLE_API_BASE`, not Mongo, and `--reconcile` deletes DEMI rows
whose upstream is gone, under a ceiling. It preserves extraction state, so re-running it does not
orphan chunks.

It is the disaster-recovery path for `projects` and `documents`, both of which are fully
regenerable from public endpoints plus two checked-in files. `chunks` is not — see
[[Azure-Environments]] for the backup posture.

## See also

- [[Identity-Model]] — which id means what, and the Eagle-only project rule
- [[Sources-and-Status]] — every source and surface, each in one state
- [[Architecture]] — containers, the merge, the ACL model
- [[ADR-002-Async-Processing-MongoDB-Queue]] — why there is no queue
