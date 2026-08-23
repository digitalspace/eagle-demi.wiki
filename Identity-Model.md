# Identity Model

Decided 2026-08-23. This page is the authority on **which id means what** in DEMI. If another page
disagrees, this one is right.

## The rule

**Track project ids are the master id for projects in DEMI.**

Track (`epictrack-api`) is a superset of Eagle. Projects are created in Track, and business does a
manual sync into Eagle. Track will eventually do CRUD directly. Eagle's MongoDB is being retired.

## Projects

| Field | Value | Why |
|---|---|---|
| `id` | Track project id, as a **String** | It is also the Cosmos partition key |
| `trackProjectId` | the same value, as a **Number** | `merge/project.js:170` writes it this way |
| `eagleId` | the Eagle `_id`, an attribute | Keeps existing Eagle URLs resolvable |
| `sourceSystem` | `track` \| `eagle` \| `demi` | Provenance |
| `unlinked` | `true` on an Eagle project with no Track row | The anomaly flag — see below |

`id` is a String and `trackProjectId` is a Number. That asymmetry is real and load-bearing: the
search response coerces on the Cosmos branch and not on the index branch, because the index has no
`trackProjectId` field and falls back to its `Edm.String` key. See
`src/controllers/search.js:461-467`.

**`id` is the partition key, so it cannot be changed in place.** `updateProject` refuses to move
either `id` or `trackProjectId` (`src/controllers/nosql/project.js:121-131`); reassigning one is a
delete-and-reinsert, and every document under that project moves partition with it.

## Eagle projects with no Track counterpart

**Retain them, and flag them. Never drop them.**

This should not happen — Track is meant to be a superset. It *does* happen in test, because test
projects are created in Eagle exclusively. Today those rows carry the literal id
`eagle-<24-hex-ObjectId>` (`src/merge/project.js:234`) and are the reason `dataset=Project` answers
382 rows unfiltered and 393 with any filter or sort.

The three worst examples are visible right now: the top three anonymous hits for
`?dataset=Project&keywords=test` are `test`, `ABC test project` and `testtesttest`, all carrying
`eagle-` ids.

An `unlinked` flag plus a count is what turns this from an invisible arithmetic residue into
something an operator can act on.

## Documents

| Field | Value |
|---|---|
| `id` | the Eagle `_id` for mirrored documents; a UUID for DEMI-created ones |
| `projectId` | the **DEMI project id** — the Track id, not the Eagle project ObjectId |

`projectId` is the Cosmos partition key (`src/repositories/documents.js:15-16`). Reusing the Eagle
`_id` as the document `id` is what makes eagle-api's download URL
`/api/public/document/{_id}/download/document` resolve.

## Chunks

`chunks` partitions on **`/documentId`**, not `/projectId` (`src/repositories/chunks.js:34`,
`azure/modules/cosmos-nosql.bicep:250-253`). `projectId` rides along as a scope field only
(`SCOPE_FIELD`), because `visibilityFor(access, field)` uses its argument for both the partition key
and the project-scope predicate, and passing `documentId` there would compare project ids against
document ids and silently match nothing.

The practical consequence: **re-identifying a project moves no chunks.** Document ids are Eagle
ObjectIds and do not change.

Chunk ids are deterministic — `${documentId}::p${pageNumber}::c${chunkIndex}` — so re-extracting a
document upserts its chunks in place rather than duplicating them.

## What crosses the wire

**eagle-public still receives the Eagle ObjectId as `_id`, and that is deliberate.** It routes
`/p/<id>/project-details` and then re-fetches the project from eagle-api by that id, so a Track id
there is a link that 404s. See the comment at `src/controllers/search.js:306-313`.

The rule stated generally, from `src/controllers/search.js:781-784`: **one field per id-space, never
one derived from the other.** A row carries `id` (DEMI/Track), `trackProjectId`, `legacyEagleId` and
`_id` (Eagle), and each has exactly one meaning.

Moving eagle-public onto master ids — with a redirect so a legacy id still resolves — is a later,
separate change. It is not blocked by anything here.

## The gap

**`trackProjectId` is empty in Eagle.** The field exists on Eagle's `Project` model as
`unique, sparse, index` (`eagle-api/api/helpers/models/project.js:105`), and eagle-api already ships
middleware that 301-redirects an ObjectId path segment to it
(`eagle-api/api/middleware/projectRedirect.js:16-24`). Measured 2026-08-23: it is populated on
**0 of 200 sampled projects, in both test and prod.**

So the Eagle↔Track mapping exists only inside DEMI (via `track.epic_guid`) and inside Track itself.
**By decision, DEMI keeps that mapping and nothing writes back into Eagle Mongo** — which leaves
eagle-api's redirect middleware dormant. That is the intended state, not an oversight.

## The other gap

**DEMI's Track data is a static file.** `src/data/track_projects_enriched.json` — 382 records,
committed `b5f386e` on 2026-07-29, read off disk at `src/seed/sources.js:120-127`, never updated.
There is no live Track feed. Declaring Track the master registry while its ids come from a
four-week-old snapshot is the largest open risk in this model.

## See also

- [[Sync-Architecture]] — how records get into DEMI, and what happens on delete
- [[Architecture]] — the containers, the merge, the ACL model
