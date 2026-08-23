# Architecture

DEMI is the EAO's central store for Projects and Documents. It holds a merged model across
`epic.track` (authoritative for projects), `eagle` (richer EA-process data), NRPTI (external
compliance data), and eventually `epic.submit`.

**Test (`c4b0a8-test-rg`) is the live environment**; dev was torn down 2026-08-11. Verified
2026-08-23. Identity rules live in [[Identity-Model]]; how records arrive lives in
[[Sync-Architecture]].

> **CORRECTION 2026-08-23 (audit, measured).** Parts of this page below describe subsystems that were
> **deleted** and must not be designed against:
> - **NRPTI** ingest, the `records` container, the `project_fragments` container, and the entire
>   **fragment-ACL mechanism** (`fragments.put()`, "independently ACL'd slices", "fragment-level
>   control") were removed in `952f5de`. `src/repositories/fragments.js` does not exist; there is no
>   fragment-level access control in DEMI.
> - The live Cosmos containers are the nine in the corrected table below (control plane + Bicep
>   agree). `boundaries` holds **281** rows (28+160+93), not 244, and it **is** ACL-gated by the
>   standard `readClause` unset-arm — it is not "no ACL predicate".
> Authority for identity and sync is [[Identity-Model]] and [[Sync-Architecture]]. The NRPTI /
> fragment prose (the "Sources", memory-streaming and "Fragment-level control" paragraphs) is pending
> deletion — tracked in `TODO.md`.

## Stack

| Layer | What runs |
|---|---|
| API | `demi-api-test`, Node 22 on Azure App Service. Registered as `kind: functionapp,linux` but hosted on the B1 Basic plan `demi-plan-test` — manage it with `az webapp`, not `az functionapp` |
| Database | `demi-cosmos-test`, Cosmos DB for NoSQL, serverless. Keyless (`disableLocalAuth: true`), private endpoint only |
| Search | `demi-search-test`, Azure AI Search Basic. Lexical BM25. See [[Search-and-Retrieval]] |
| Object store | `nrs.objectstore.gov.bc.ca`, bucket `asnpnn`. S3 API via the MinIO client |
| Identity | Keycloak for users; Entra managed identity for app→Azure |
| Frontend | Angular, served from its own B1 plan |

The Cosmos DB for MongoDB API account was deleted 2026-08-04 and the `mongodb` driver removed from
the repo. Typesense was deleted 2026-07-31, code and infrastructure. Any document describing either
is describing a system that no longer exists.

## Sources and the merged registry

| Source | Content |
|---|---|
| Track (`src/data/track_projects_enriched.json`, checked in) | 382 projects. `track_project_id` is authoritative identity. 354 carry `epic_guid`, the Eagle project `_id` |
| Eagle (`/api/public/search`) | 359 projects with 60+ fields Track lacks. 60,661 documents. Carries no Track id, so the join is one-directional |
| NRPTI | 99,430 records across 5 datasets. `_epicProjectId` links to an Eagle project when present, which it usually is not |
| epic.submit | No integration yet |

348 of 354 Track `epic_guid` values match an Eagle project. 28 are Track-only, 6 dangle, ~10 are
Eagle-only, giving roughly 392 real projects. `buildRegistry` asserts these counts against the
checked-in Track dataset, so upstream drift fails a test rather than silently reshaping the registry.

Track carries coordinate defects that the Phase 3 tests found and inspection did not: 7 of 382
records have a positive longitude, a dropped minus sign. BC longitude is always negative, so
`validCoordinates` negates and re-validates against a BC bounding box, recovering 6. The seventh,
`Sparwood Wells #04` (lat 45.861, lng 53.354), has both values wrong and gets no centroid rather than
an invented one. Without the sign repair, Zincton plots in Uzbekistan.

## Containers

| Container | Partition key | Why |
|---|---|---|
| `projects` | `/id` (Track id) | Point reads or full lists; no grouping dimension exists |
| `documents` | `/projectId` | `?project=X` is the dominant list, so single-partition |
| `chunks` | `/documentId` | Delete-then-reinsert stays single-partition |
| `boundaries` | `/type` | The only filter that exists; 281 items (28+160+93) |
| `logs` | `/id` | 14 day TTL. EMPTY (0 rows, 2026-08-23) |
| `wildfires` | `/id` | Spatial index, 7 day TTL. EMPTY (0 rows) |
| `leases` | `/id` | Change-feed leases. Unwritten by anything today, and kept deliberately: its original reason died with Typesense, but a change-feed trigger stays the only route to automatic delete propagation. EMPTY |
| `apikeys` | `/id` | Registry service-credential store (ADR-007). EMPTY until first key minted |
| `config` | `/id` | Runtime config docs. EMPTY |

Nine containers, matching `azure/modules/cosmos-nosql.bicep` and the live account (2026-08-23).
`project_fragments`, `records` and `syncState` do **not** exist — removed 2026-08-04/`952f5de`.

`syncState` was deleted from the live account on 2026-08-04 — empty, referenced by nothing, and
already removed from the template.

Indexing excludes `/*` and includes only filtered paths. Two are load-bearing: `/read/[]/?` must be
indexed or every ACL read is a full scan, and `/name` must be indexed or `ORDER BY` fails outright.

Cosmos NoSQL caps an item at 2 MB. The 16 MB allowance belongs to the MongoDB API, which is what had
been masking this. Boundaries reach 1.58 MB (Peace River RD; 9 exceed 1 MB); everything else is
under 6 KB.

## Identity and merge

`src/merge/project.js`. Pure functions, no I/O, because merge bugs are silent — every rule is data
and is tested as data.

`id` is `String(track_project_id)`. Every project carries `trackProjectId`, `eagleId` and
`sourceSystem`. Track wins and Eagle fills gaps, via `TRACK_PRECEDENCE`, an explicit
`[target, trackField, eagleField]` map. It is a map rather than `{...eagle, ...track}` because a
spread overwrites with `undefined` and would erase real data: 12 Track records have no
`abbreviation`, and one each is missing `description`, `address` and `project_state_name`.

`buildProjectIndex(projects).resolve(ref)` returning null is load-bearing. An unresolvable NRPTI
record is dropped, never given a fabricated parent. That is what replaces fuzzy name matching.

Raw payloads are retained unindexed under `sources.track` and `sources.eagle`, so a re-merge never
re-fetches upstream and any field is traceable to its origin. The API never reads them.

Do not create projects from NRPTI. Only ingest records whose `_epicProjectId` resolves to a project
already in the registry. The old database had 3,382 NRPTI-seeded projects and all of them were junk:
none had Track or Eagle provenance, all carried synthetic ids at or above 8,000,000 from
`8000000 + hash % 1e6`, and 851 shared a duplicate name. The names were cities and watercourses, not
EA projects. They were not re-seeded.

One consequence worth stating plainly: the registry is ~392 real projects, all published, so in
practice there are no hidden projects. The ACL stays because it still governs documents and future
Track drafts.

## The seed

`src/seed/sources.js` (all I/O), `src/seed/transform.js` (pure), `src/scripts/seed-nosql.js`
(orchestrator).

```
node src/scripts/seed-nosql.js [--live] [--only projects,documents,records,boundaries]
                               [--limit-documents N]
```

Dry run by default; `--live` is required to write. The gates run in both modes, so a dry run is a
real pre-flight check and works from outside the private endpoint.

Order is forced. Projects go first because every other container partitions by a canonical project
id that only the merged registry can supply. `--only` still builds the registry even when projects
are not written, since a stale index would misfile documents into the wrong partition.

Live dry run against real sources, 2026-07-30:

```
projects    382 Track + 359 Eagle → 348 matched · 28 no epic_guid · 6 dangling · 11 Eagle-only = 393
documents   60,661 fetched → 60,578 built across 357 projects · 83 dropped · 0 without an object key
boundaries  281: Regional District 28 · Municipality 160 · Electoral District 93
```

The 60,661 fetched matches the upstream `searchResultsTotal` exactly, which is what the truncation
guard checks.

### Source facts that shaped the transform

Measured on a 2,961-document sample.

| Finding | Consequence |
|---|---|
| `s3Key` is null on 100% of Eagle documents; `internalURL` holds the key | Reading `s3Key` would seed 60,661 records with no downloadable file |
| `isPublished` is true on only 66% of documents that are unambiguously public by `read[]` | `isPublished` is derived from `read[]`, never copied. Copying it would hide a third of the corpus |
| `internalSize` is a number or a numeric string (261 of 2,961 were strings) | Coerced via `toNumber` |
| `contentExtracted` is true on 99% upstream, but DEMI has no chunk data | Reset to false |
| ~0.1% of documents reference a project absent from the public 359 | Dropped and counted; a silent drop looks like a complete corpus |
| `pageSize` caps at 100 regardless of what is requested | Asking for 1000 silently reads a tenth of the data while appearing to work |
| Eagle `type`/`milestone`/`projectPhase` are ObjectId refs into a 213-item `List` | Resolved to labels at seed time; an unresolvable ref keeps its raw value rather than becoming null |
| NRPTI uses a different role vocabulary (`admin:nrced`, `admin:lng`, `admin:bcmi`) | `read[]` preserved verbatim — these are still role types |

### Streaming

The first implementation held all 60,661 raw payloads plus their transformed forms and peaked at
252 MB RSS by document 45,000, still climbing. Documents and records now stream:
`fetchAllPages({accumulate: false})` never builds the array, and the orchestrator buffers per project
and flushes at `FLUSH_THRESHOLD = 100`, the Cosmos bulk limit, so a full buffer is exactly one
request. Measured peak afterwards: 123 MB, flat, with identical output.

The NRPTI aggregate is folded incrementally (`emptySummary` + `accumulateRecord`) because it needs
every record but the records are no longer retained. A test asserts incremental equals whole-list.
The page handler is awaited — without that the flush-per-page backpressure disappears and memory
grows unbounded anyway, which is also asserted by test.

Progress reports per page, not per dataset. Inspection alone is 673 pages, and a per-dataset callback
emitted nothing for about twenty minutes, which is indistinguishable from a hung process.

### Safety properties

- `fetchAllPages` throws on a short count. A mid-run upstream hiccup returning a partial page would
  otherwise read as end-of-data and quietly seed 40k fewer documents, and the result would look
  complete.
- An unexpected response envelope throws rather than reading as zero results and seeding an empty
  database.
- Gates exit non-zero on: synthetic `trackProjectId >= 8,000,000`, more than 20 duplicate names,
  duplicate ids, any item with no `read[]`, any item with no partition key, and any item whose
  `isPublished` has drifted from `read[]`.
- `items.bulk` is chunked at 100 inside `cosmos-nosql.js` rather than at the call sites. Cosmos
  rejects more, and a caller that forgot would fail only on the large projects — in production, not
  in a test.
- The NRPTI aggregate is written to `project_fragments` as its own item. That is simultaneously the
  2 MB fix and the fragment-ACL mechanism.

NRPTI records are not in the default seed. `DEFAULT_STAGES` is projects, documents, boundaries. Only
2,238 of 99,430 records (2.25%) resolve to a project in the registry, because NRPTI covers all BC
natural-resource compliance rather than only projects that went through an EA, and the stage costs
about 40 minutes of upstream fetching per seed. Their `documents: [...]` references are unreachable
through NRPTI's public API — `dataset=Document` does not respond, `RecordDocument` returns empty, and
`/api/public/document/<id>` returns 404.

## Authorization

Two orthogonal dimensions. This is the scaling decision, and [[ADR-004-Read-ACL-Authorization-Model]]
has the full rationale.

`read[]` holds role types only (`public`, `sysadmin`, `staff`, `project-team`…). Bounded, and
indexed. Putting project identity here would mean a user in 50 projects carrying 150 roles and every
read becoming a cross-partition ACL scan.

Project scope rides the partition key instead. It is already the partition boundary, so it costs
nothing extra.

```
project:207        -> scoped to project 207 (a canonical project id = the partition key)
staff, compliance  -> role TYPES, matched against read[]
```

`rolesFor()` strips `project:*` from the role list so a project id can never land in the `read[]`
`IN` clause. No project role at all means not scoped (public tier), which is distinct from an
explicit `projectScope: []` meaning scoped to nothing (`scopeClause` → `false`). Privileged roles
ignore scope entirely. Scope values are ids rather than names, which keeps `resolveAccess`
synchronous and lookup-free on every request.

`readClause(roles)` is the only place a visibility predicate is built:

```sql
(EXISTS(SELECT VALUE r FROM r IN c.read WHERE r IN (@role0, @role1))
 OR ((NOT IS_DEFINED(c.read) OR ARRAY_LENGTH(c.read) = 0) AND c.isPublished = true))
```

`EXISTS`-with-subquery, not `ARRAY_CONTAINS_ANY` — the latter does not use the index.

`systemAccess()` is the one context that reads every item regardless of ACL. It is built from the
normal privileged tier and resolves to `true` through `readClause` rather than being a bypass flag,
because a "skip the predicate" path is exactly what disabled access control here before and would
not be covered by the SQL-asserting tests. It takes no arguments, so it can never be derived from a
request.

Fragment-level control means making the fragment its own item, so the same `readClause` applies
unchanged and an unreadable fragment is never fetched.

Database-level ACLs driven by Keycloak were rejected. Cosmos NoSQL data-plane RBAC is Entra-only and
its finest scope is a container — no item, partition or predicate scoping, and no row-level security.
Resource tokens can scope to a partition key but are key-derived (incompatible with
`disableLocalAuth`), expire in 1–5 hours, and cannot express role types or fragments. The browser
never touches Cosmos, so the API is already the trust boundary. Keycloak stays for user identity;
Entra managed identity is only for app→Cosmos.

## Data access

There is no Mongo→SQL translator. One that handles 90% of operators fails open on the rest, and the
operators where the two disagree (`$ne`, `$exists`, `$size`) are exactly what `readFilter` was built
from. This repo has shipped that bug once already. There are only about 12 distinct query shapes in
the whole application.

`query(name, spec, opts)` throws unless the spec is `{query: string, parameters: array}`. Parameters
only, never interpolation.

- No generic `find(filter)`. Each method owns its SQL and cannot emit an unfiltered read.
- `countWhere` shares `selectWhere`, so a count can never drift from its list predicate. A count
  built from a different filter leaks the size of a set the caller cannot read.
- `boundaries` composes the standard `readClause` like every other container (`repositories/boundaries.js:51`).
  Public reference data carries no `read[]`, so the unset-arm (`access-sql.js:219-222`) matches it for
  everyone; a boundary given an explicit `read[]` **is** gated. The blank-map risk was solved by the
  unset-arm, not by dropping the ACL. (CORRECTED 2026-08-23 — the old "no ACL predicate" claim was false.)
- Paging uses continuation tokens, not skip/take. Cosmos has no efficient offset.
- `patch()` is capped at 10 ops by Cosmos and guarded. Use it for partial updates; `upsert()`
  replaces the whole item and will erase fields written by another path.
- Point reads bypass the query predicate, so `canRead()` is mandatory after `readItem()`.

In the controllers: a hidden project returns 404 rather than 403, since a 403 would confirm the id
exists. Update paths refuse to reassign a partition key (`id` on projects, `projectId` on documents,
`type` on boundaries) because in Cosmos that is a delete-and-reinsert, not an update. And
`resolveDocumentAcl()` is used by both document write paths — the Mongo version had it in
`createDocument` only, so an intake upload could be published under a private project.

## Deletion semantics

| Action | What it does |
|---|---|
| Unpublish (`PUT /documents/:id/published`) | Hides from public and proponents: `isPublished: false`, and `read[]` loses `public`. This is the hide mechanism |
| Hard delete (`DELETE /documents/:id`) | Permanently removes the Cosmos item and the search-index entry |
| The stored blob | Never deleted by any request path. Orphans are reclaimed by a separate audited job |

The index entry is removed explicitly rather than via the change feed, which emits no deletes in
latest-version mode. Doing it directly is what makes a soft-delete marker unnecessary at all.

Index removal is best-effort. The record is already gone from Cosmos, so an index failure must not
turn a successful delete into a 500; the response reports the outcome explicitly.

Publishing a document under an unpublished project returns 409. A document may never out-rank its
parent.

## Object storage

`src/storage/` is the single entry point, with four operations because that is all the application
does with stored files:

```
getBuffer(key)                  -> Buffer            (extraction)
getDownloadUrl(key, opts)       -> short-lived URL   (download endpoint)
putFile(key, filePath, ctype)   -> stored key        (upload)
describe()                      -> non-secret info   (logs, health)
```

No bucket, container or client escapes the module. The backend is chosen by an explicit
`STORAGE_BACKEND` (`minio` | `azure`) and an unknown value throws at load. It is not inferred from
whichever credentials happen to be present — that is how `COSMOS_ENDPOINT` once silently activated
the wrong data layer on deploy.

This fixed a real bug. `extract.js` read `doc.s3Key` raw with no environment key prefix, so every
extraction in dev fetched a key that 404s, while both HTTP controllers were importing the batch
extraction script purely to borrow its MinIO client. One cause: no single owner of the storage path.
The prefix now lives inside the MinIO backend where no caller can forget it.

Azure Blob is written and Bicep'd but not deployed and nothing has been copied (Phase 3b).

| | MinIO | Azure Blob |
|---|---|---|
| Auth | access key + secret | Entra managed identity, no keys (`allowSharedKeyAccess: false`) |
| Environment isolation | one bucket, nested `ozwdez/` prefix | one container per environment |
| Download URL | presigned GET | user delegation SAS, `sp=r`, https-only |
| Container creation | on demand | never — comes from Bicep |

Per-environment containers are the real safety win. Dev's `MINIO_HOST` is one env-var edit away from
prod storage today; a container reachable only by that environment's identity makes the mistake
impossible rather than discouraged.

Three Azure Blob gotchas worth not rediscovering:

- `Storage Blob Delegator` is required and is not implied by `Storage Blob Data Contributor`. Without
  it `getUserDelegationKey` fails, and with shared-key access disabled a user delegation SAS is the
  only way to sign a download link, so every download breaks.
- The delegation key's `signedStartsOn`/`signedExpiresOn` must be `Date` objects. The generated mapper
  types them as `String`, but `generateBlobSASQueryParameters` calls `toISOString()` on them.
- The delegation key is cached for 30 minutes (it is valid up to 7 days). Uncached, every download
  adds a round trip; cached too long, it silently produces SAS URLs that fail authentication.

`src/scripts/copy-blobs-to-azure.js` is dry run by default and needs `--live`. It is resumable: a
destination blob of matching size is skipped, a truncated one is recopied, and a short write throws
rather than reporting success. The MinIO write operation is not imported at all, and a test greps the
source to keep it that way.

## Document storage in dev

Dev has more documents than test, contrary to the original assumption, and 99% of prod.

| Environment | Document records | Bucket |
|---|---|---|
| eagle dev | 60,661 | `asnpnn` |
| eagle test | 55,845 | `zdspnb` |
| eagle prod | 61,428 | `ozwdez` |

The dev bucket holds 92,809 objects / 242.6 GB, of which 92,472 sit under a prefix named `ozwdez` —
a full prod copy, which is what `minioKeyPrefix` exists for. A blob-coverage check on 100 dev
documents found 100% present. So DEMI can be tested against the full corpus today with no copy, and
Phase 3b is an architecture choice rather than a prerequisite.

## Map boundary layers

Boundary polygons are pre-generated static assets, not live WFS calls. Loading 160 municipalities, 28
regional districts and 93 electoral districts from BC OpenMaps WFS cost 3–8 s per layer and hit rate
limits.

Simplifying each polygon independently is the trap: neighbouring polygons store shared edges in
reverse vertex order, so downsampling them separately breaks shared boundaries and leaves overlaps
and slivers. Mapshaper's Visvalingam-Whyatt implementation converts the features into a shared
topological arc graph (`-clean -simplify visvalingam keep-shapes`) and simplifies each shared border
once, which keeps borders coincident.

`scripts/export-topological-boundaries.js` generates the assets into
`frontend/public/assets/geojson/`. Load time drops from ~5,000 ms to under 30 ms. Sizes:
municipalities 552 KB, regional districts 1.1 MB, electoral districts 1.3 MB. Because the shapes are
canvas-rendered static topology they render smoothly at every zoom, so the old zoom gating that hid
municipalities at zoom ≤ 6 was removed.

The seeder also reads these files, which is why `scripts/package-api.py` re-includes that one path
out of the otherwise-excluded `frontend/` tree. Without it the seed fails with ENOENT on
`regional_districts.geojson` in Azure only, never locally.

## See also

- [[Environment-Reality-and-Operational-Gotchas]] — what exists in Azure, and the traps
- [[Search-and-Retrieval]] — AI Search configuration and the retrieval measurements
- [[Extraction-Pipeline]] — how documents become chunks
- [[ADR-004-Read-ACL-Authorization-Model]] — the authorization decision and the incident behind it
- [[Cosmos-Migration-Record]] — how this was built, and what broke on the way
