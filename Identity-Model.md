# Identity Model

This page is the authority on which id means what in DEMI. If another page disagrees, this one is
right.

## The rule

Track project ids are the master id for every project that has a Track record. Track
(`epictrack-api`) is a superset of Eagle: projects with a Track record are created there, and
business syncs them into Eagle by hand. Eagle's MongoDB is being retired.

A project made in DEMI with no Track id gets a UUID id (see Rows DEMI creates).

## Projects

| Field | Value | Why |
|---|---|---|
| `id` | Track project id, as a String; a UUID on a project made in DEMI with no Track id | It is also the Cosmos partition key |
| `trackProjectId` | the same value, as a Number; null on a UUID row | `merge/project.js` writes it this way |
| `eagleId` | the Eagle `_id`, an attribute | Keeps existing Eagle URLs resolvable |
| `sourceSystem` | `track` \| `eagle` \| `demi` | Provenance |

The search response emits `trackProjectId` as a String on both branches: the Cosmos branch coerces
the stored Number, and the index branch has no such field, so it reuses the `Edm.String` key. Both
legs sit in the `Project` dataset mapper in `src/controllers/search.js`.

`id` is the partition key, so it cannot change in place. `updateProject` drops `id` and
`trackProjectId` from the request body. Reassigning one is a delete-and-reinsert, and every document
under that project moves partition with it.

## Eagle projects with no Track counterpart

DEMI retains these projects and flags them; it never drops them. Track is meant to be a superset, but
test projects are created in Eagle only. Those rows carry the literal id `eagle-<24-hex-ObjectId>`,
written by `mergeEagleOnlyProject` in `src/merge/project.js`, and `sourceSystem: 'eagle'`.

`GET /api/projects` and project search list them beside the Track-sourced rows, because the row's
`read[]` ACL decides what a caller sees. Surfaces and the `unlinkedProjects` count: [[Sources-and-Status]].

## Documents

| Field | Value |
|---|---|
| `id` | the Eagle `_id` for mirrored documents; a UUID for DEMI-created ones |
| `projectId` | the DEMI project id (the Track id, not the Eagle project ObjectId) |

`projectId` is the Cosmos partition key (`src/repositories/documents.js`). Reusing the Eagle `_id` as
the document `id` makes eagle-api's download URL `/api/public/document/{_id}/download/document`
resolve.

## Chunks

`chunks` partitions on `/documentId`, not `/projectId` (`src/repositories/chunks.js`,
`azure/modules/cosmos-nosql.bicep`). `projectId` is a scope field only (`SCOPE_FIELD`).
`visibilityFor(access, field)` uses its argument as both partition key and project-scope predicate.
Passing `documentId` there would compare project ids to document ids and match nothing.

Re-identifying a project moves no chunks, because document ids are Eagle ObjectIds and do not change.
Chunk ids are deterministic, `${documentId}::p${pageNumber}::c${chunkIndex}`, so re-extracting a
document upserts its chunks in place.

## What crosses the wire

eagle-public receives the Eagle ObjectId as `_id`, on purpose. It routes `/p/<id>/project-details`
and re-fetches the project from eagle-api by that id, so a Track id there is a link that 404s. The
`Project` dataset mapper in `src/controllers/search.js` sets `_id` to `legacyEagleId`, falling back
to the DEMI id for a Track-only project.

The general rule is one field per id-space, never one derived from the other. A search result row
carries `id` (DEMI/Track), `trackProjectId`, `legacyEagleId` and `_id` (Eagle), each with one meaning.
`trackProjectId` is null, never the DEMI id, on a row whose id starts with `eagle-`.

## Machine callers

| Principal | Direction | Credential | Grants |
|---|---|---|---|
| `apim:eagle-api` | eagle-api → DEMI | APIM subscription `eagle-api` | `demi-service-write`, no project scope; the Eagle mirror |
| `apim:engage` | ENGAGE → DEMI | APIM subscription `engage` | `demi-service-write`, no project scope; the ENGAGE ingest only |
| `apim:track` | Track → DEMI | APIM subscription `track` | `demi-service-write`, no project scope; the Track push only ([[Sync-Architecture]] under "Track push") |
| `demi-sync-out` | DEMI → eagle-api | Keycloak client in realm `eao-epic`, client credentials | Realm role `staff` in eagle-api; secret in Key Vault as `eagle-sync-out-client-secret` |

Each DEMI route family admits only its own principal. Registry rows and the ingest contract:
[[Connecting-an-Application-to-DEMI]]. Why DEMI writes to eagle-api: [[ADR-014-Sync-Out]].

## The gap

`trackProjectId` is empty in Eagle. The field exists on Eagle's `Project` model as
`unique, sparse, index` (`eagle-api/api/helpers/models/project.js`), and eagle-api ships middleware
that 301-redirects an ObjectId path segment to it (`eagle-api/api/middleware/projectRedirect.js`).
It was populated on 0 of 200 sampled projects in test and prod (measured 2026-08-23).

The Eagle-to-Track mapping therefore lives only in DEMI (via `track.epic_guid`) and in Track. By
decision, DEMI keeps that mapping and writes nothing into Eagle Mongo. Sync-out sends rows to
eagle-api's HTTP API with no `trackProjectId` ([[ADR-014-Sync-Out]]), so the redirect middleware
stays dormant.

## Rows DEMI creates

A project made in DEMI is native: it has no `sources.track`. Its row id is the `trackProjectId`
the create named, or a UUID when the create named none.
Sync-out mints its Eagle id and stores it as `eagleId` and as `syncOut.eagle.mintedId`
([[ADR-014-Sync-Out]]).

The eagle-admin builds that create this way are listed in the eagle-dev-guides wiki page
[Architecture Overview](https://github.com/bcgov/eagle-dev-guides/wiki/Architecture-Overview).

`mintedId` equal to `eagleId` marks a native row whose Eagle id sync-out minted. A native project
linked to an existing Eagle project by staff is still native, but sync-out does not send it. A document
linked by staff is updated with PUT and never created.

Eagle's echo of the create lands on the row by `eagleId`, so the row stays single. A second row made
under that Eagle id is a twin, `eagle-<eagleId>` for a project; [[ADR-014-Sync-Out]] describes the
check that finds it.

A read by Eagle id, such as `GET /projects/<eagleId>`, answers the Track row when a Track row and its
twin both carry that id. The twin answers only when it is the one row (`pickByEagleId` in
`src/repositories/projects.js`).

A re-seed keeps native rows whole ([[Architecture]]).

## Where the master id comes from

Track sends each project change to DEMI, and DEMI polls Track's `GET /api/v1/projects` every five minutes,
with a nightly run as backstop ([[Sync-Architecture]] § The Track side). A project Track does not list is kept and counted as
`orphaned`, never deleted. The seed reads its offline fallback, `src/data/track_projects_enriched.json`
(382 records), only when no Track reader client is configured.

## See also

- [[Sync-Architecture]]: how records get into DEMI, and what happens on delete
- [[Architecture]]: the containers, the merge, the ACL model
