# Architecture

DEMI is EPIC's central data store for projects and documents. It holds a merged model over
`epic.track`, the master project registry, and `eagle`, which carries richer EA-process fields.
`demi-api` serves that model from Cosmos DB for NoSQL, with Azure AI Search over the same data.

Which id means what is [[Identity-Model]]. How records arrive, and what a visibility change
cascades, is [[Sync-Architecture]]. Which resources exist in which subscription is
[[Azure-Environments]].

## Stack

| Layer | What runs |
|---|---|
| API | `demi-api-fc-test` and `demi-api-fc-prod`, both Node 24. Azure Functions Flex Consumption, behind API Management (`demi-apim-<env>`). See [[Environment-Reality-and-Operational-Gotchas]] and [[API-Gateway]] |
| Database | `demi-cosmos-test`, `demi-cosmos-prod`. Cosmos DB for NoSQL, serverless. Keyless (`disableLocalAuth: true`), reachable only through a private endpoint |
| Search | `demi-search-test`, `demi-search-prod`. Azure AI Search Basic, lexical BM25. See [[Search-and-Retrieval]] |
| Object store | `STORAGE_BACKEND` picks the primary store. `minio` is `nrs.objectstore.gov.bc.ca`, an S3 API read through the MinIO client. `azure` is the documents account `demidocs<env>…`. A timer sync keeps each a full copy of the other ([[Operating-DEMI-in-Azure]]) |
| Identity | Keycloak for users; Entra managed identity for app-to-Azure |
| Frontend | React demo app on a Storage static website behind Azure Front Door; test only (`deployStaticSite = false` in prod) |

## Sources and the merge model

| Source | Content |
|---|---|
| Track (`GET /api/v1/projects` on epictrack-api) | Project records. `track_project_id` is the master project id. Track sends each change to DEMI, and DEMI polls Track on a schedule as catch-up ([[Sync-Architecture]]); the checked-in snapshot is the seed's offline fallback ([[Identity-Model]]) |
| Eagle (`/api/public/search` on eagle-api) | Projects, documents, and a 213-item `List` lookup for `type`, `milestone` and `projectPhase` |
| NRPTI (`/api/public/search` on the NRPTI API) | Test only. Mines and regulatory records, linked to a project by EPIC project id; kept in their own containers and a `sources.nrpti` summary, outside the merge; see [[Sources-and-Status]]. The Project details screen also reads the same API from the browser and stores nothing |

`buildRegistry` (`src/merge/project.js`) joins Track and Eagle on `epic_guid`, the Eagle project `_id`. It
matched 348 projects, left 28 Track rows with no `epic_guid` and 6 whose `epic_guid` points at nothing,
and found 10 Eagle projects with no Track row (measured 2026-08-26). An Eagle project with no Track
counterpart is kept as `eagle-<eagleId>` with `sourceSystem: 'eagle'`, unless a DEMI-created project
holds that Eagle id.

A re-seed keeps DEMI-created projects whole. When Cosmos is configured, `seed-nosql.js` reads them
with `listNative` and passes them to `buildRegistry` as `nativeRows`.

- A native row is not rewritten, and its `eagleId` makes no `eagle-<eagleId>` row.
- A Track row with the same id as a native row is not merged.
- A Track `epic_guid` that names an Eagle id sync-out minted for a native row builds with no Eagle id
  and counts as `nativeClash`. The stored documents of that Track row move to the native project.
- Other conflicts between Track rows and native rows stop a live seed
  ([[Seeding#running-a-seed]]).

[[Sources-and-Status]] has the row counts per container.

Merge rules are pure functions with no I/O, so every rule is tested as data. [[Identity-Model]] owns
the field meanings.

- `SOURCE_FIRST` names the source that wins each field (Eagle for `projectState`, Track for the rest); the
  other fills a gap. The fields come from `TRACK_PRECEDENCE`, an explicit
  `[target, trackField, eagleField]` map rather than `{...eagle, ...track}`. A spread overwrites with
  `undefined` and would erase real data, such as the `abbreviation` that 12 Track records lack.
  A field staff saved keeps its stored value over both sources ([[Sync-Architecture]]).
- `isPublished` mirrors the `read[]` ACL and is never an independent signal, on both the Track and the
  Eagle-only path.
- `buildProjectIndex(projects).resolve(ref)` returning null is load-bearing. A row whose parent does
  not resolve is dropped, never given a fabricated parent. That replaces fuzzy name matching.
- Raw payloads stay unindexed under `sources.track` and `sources.eagle`, so a re-merge never
  re-fetches upstream. The API never reads them.
- Coordinates are GeoJSON `[longitude, latitude]` throughout, with no axis swap. 7 of 382 Track
  records carry a positive longitude (a dropped sign). `validCoordinates` negates it and checks
  the BC bounding box, recovering 6. `Sparwood Wells #04` has both values wrong
  and gets no centroid.

## Containers

`azure/modules/cosmos-nosql.bicep` declares every container, each owned by a module under
`src/repositories/`.

| Container | Partition key | Why |
|---|---|---|
| `projects` | `/id` (Track id) | Point reads or full lists; no grouping dimension exists |
| `documents` | `/projectId` | `?project=X` is the dominant list, so single-partition |
| `chunks` | `/documentId` | Delete-then-reinsert stays single-partition |
| `boundaries` | `/type` | The only filter that exists |
| `wildfires` | `/id` | Spatial index, 7-day TTL. The sync re-upserts every fire still in the DataBC feed, so a dropped fire expires itself |
| `mines` | `/projectId` | NRPTI mines, one row per mine and linked project, so the scalar scope field gates reads. 7-day TTL: the sync re-upserts every linked mine, so a dropped link expires |
| `regulatoryRecords` | `/projectId` | NRPTI inspections, orders, permits and the like, told apart by `kind`. 7-day TTL, as `mines` |
| `apikeys` | `/id` | Service-credential store, see [[ADR-007-Service-to-Service-Credentials]] |
| `config` | `/id` | Runtime config documents |
| `userdata` | `/userId` | One partition per user; every read and write of a user's own data is single-partition. See [[User-Data]] |
| `appLogins` | `/userId` | Last login per user and staff app for eagle-centre. `userId` is the caller's Keycloak token `sub`, `id` is the app name, so a repeat login overwrites its row. Declared only when `deployCentreData` is true (test). See [[Identity-Model]] § Centre users |
| `accessRequests` | `/appName` | Centre access requests, one partition per staff app. A pending row has id `pending:<app>:<sub>`, so an app holds at most one pending request per user. Declared only when `deployCentreData` is true (test) |
| `serviceInventory` | `/kind` | Centre service inventory, told apart by `kind`: `url`, `cert`, `slot`, `notice` and `lease`. A `slot` row holds an app and environment while an active URL uses it. A notice id is deterministic, so a 409 on create means the notice was already sent. Declared only when `deployCentreData` is true (test) |
| `users` | `/id` | Eagle user mirror. The partition key is also the scope field, so a project-scoped key reads no user |
| `groups` | `/projectId` | Eagle project contact groups. Indexes `projectId` |
| `inspections` | `/inspection` | Eagle inspections, elements and items, told apart by `kind`. One inspection and everything under it is one partition. Indexes `kind`, `projectId`, `element` |

`boundaries`, `wildfires`, `mines` and `regulatoryRecords` are enrichment data and carry rows in test only. [[Sources-and-Status]]
owns that contract.

Indexing excludes `/*` and includes only filtered paths. Two are load-bearing: `/read/[]/?` must be
indexed or every ACL read is a full scan, and `/name` must be indexed or `ORDER BY` fails outright.

Cosmos NoSQL caps an item at 2 MB. Boundaries reach 1.58 MB (Peace River Regional District; 9 exceed
1 MB); everything else is under 6 KB. [[Seeding]] fills the containers.

## Centre service inventory

`/api/centre/application-urls` and `/api/centre/ssl-certificates` serve the `serviceInventory` container to eagle-centre. Every route needs a session token ([[Identity-Model]] § Routes) and one capability, read from the caller's `epic-centre` client roles. The routes are mounted only when `DEMI_CENTRE_ENABLED` is `true`.

Every route also answers 403 without its capability, 502 when Keycloak cannot be read and 503 when the read client is unset.

| Method and path | Capability | Audit action | Notable statuses |
|---|---|---|---|
| `GET /api/centre/application-urls` | `ssl-view` | none | none |
| `POST /api/centre/application-urls` | `ssl-edit` | `centre.url.create` | 201; 400 bad field; 409 the app already has an active URL for that environment |
| `PUT /api/centre/application-urls/:id` | `ssl-edit` | `centre.url.update` | 400 bad `url`; 404 no active URL; 409 row changed by another write |
| `DELETE /api/centre/application-urls/:id` | `ssl-edit` | `centre.url.delete` | 204; 404 no active URL; 409 row changed |
| `GET /api/centre/ssl-certificates` | `ssl-view` | none | none |
| `PATCH /api/centre/ssl-certificates/:id` | `ssl-edit` | `centre.cert.renewal` | 400 bad renewal field; 404 no certificate in use; 409 row changed |
| `POST /api/centre/ssl-certificates/:id/check` | `ssl-edit` | `centre.cert.check` | 404 no certificate in use; 409 row changed; 429 with `Retry-After: 60` |

- A `DELETE` deactivates the URL and keeps the row for history. A `PUT` changes only `url`.
- `PATCH` takes `ticketReference` (up to 50 characters), `renewalComments` (up to 2,000) and `renewalStatus` (`NONE`, `TICKET_CREATED`, `ORDERED` or `PLANNED`).
- A check opens a TLS connection and stores the result. A failed handshake is a 200 with `checkError` set. Each caller gets 10 checks a minute per Function instance.

A certificate id is `cert:<host>:<port>`, with the host in lower case and port 443 when the URL names none. Put the id in a path with the colons URL-encoded.

An https URL row carries that id as `certificateId`, so URLs on one origin share one certificate row. An http URL has `certificateId` null. A certificate is listed, and its routes answer, only while an active URL uses it.

[[Operating-DEMI-Data-Plane]] § Import the centre inventory loads the rows from EPIC.centre.

## Authorization

Two orthogonal dimensions. [[ADR-004-Read-ACL-Authorization-Model]] has the full rationale.

`read[]` holds role types only (`public`, `sysadmin`, `staff`, `demi-admin`, `demi-service-read`), so
it stays bounded and indexed. Project scope rides the partition key instead, which is already the
partition boundary and so costs nothing extra.

```
project:207        -> scoped to project 207 (a canonical project id = the partition key)
staff, compliance  -> role TYPES, matched against read[]
```

There are three access tiers: privileged, scoped and public. `rolesFor()` strips `project:*` from the
role list so a project id never lands in the `read[]` `IN` clause. No project role means public tier,
which differs from an explicit `projectScope: []` that scopes to nothing (`scopeClause` → `false`).
Privileged roles ignore scope, and scope values are ids so `resolveAccess` stays synchronous.

`readClause(roles)` in `src/helpers/access-sql.js` is the only place a visibility predicate is built:

```sql
(EXISTS(SELECT VALUE r FROM r IN c.read WHERE r IN (@role0, @role1))
 OR ((NOT IS_DEFINED(c.read) OR ARRAY_LENGTH(c.read) = 0) AND c.isPublished = true))
```

`EXISTS`-with-subquery, not `ARRAY_CONTAINS_ANY` — the latter does not use the index.

The `unsetIsPublic` option drops the `isPublished` half of the second branch, so a row carrying
neither field is visible. Only `boundaries` (`src/repositories/boundaries.js`) passes it, because its
seeded rows carry no ACL. A boundary given an explicit `read[]` is still gated by the first branch.

`systemAccess()` is the one context that reads every item regardless of ACL. It resolves to `true`
through `readClause` rather than being a bypass flag, so the SQL-asserting tests cover it. It takes no
arguments, so a request can never derive it.

Database-level ACLs driven by Keycloak are not available. Cosmos NoSQL data-plane RBAC is Entra-only
with a container as its finest scope, and resource tokens are key-derived (incompatible with
`disableLocalAuth`), expire in 1–5 hours and cannot express role types. The browser never touches
Cosmos, so the API is the trust boundary.

### The double gate

A document is public only when its own `read[]` contains `public` **and** its parent project's does.
Denormalisation keeps the two in step, not a join ([[Sync-Architecture]] covers the cascade). The seed
fails any document that is public under a non-public project, and publishing a document under an
unpublished project returns 409.

Chunks are gated by their parent **document**, resolved at query time, so a chunk's own `read[]`
can never leak text on its own. See
[[Deep-Search-Queries#the-parent-document-is-the-chunk-gate]].

## Data access

There is no Mongo-to-SQL translator. The operators where the two disagree (`$ne`, `$exists`, `$size`)
are what a read filter is built from, and the application has about 12 distinct query shapes.

`query(name, spec, opts)` throws unless the spec is `{query: string, parameters: array}`: parameters
only, never interpolation.

- No generic `find(filter)`. Each method owns its SQL and cannot emit an unfiltered read.
- `countWhere` shares `selectWhere`, so a count can never drift from its list predicate and leak the
  size of a set the caller cannot read.
- Paging uses continuation tokens, not skip/take, because Cosmos has no efficient offset. An anonymous
  caller is capped at `pageSize` 100 and refused above it; any authenticated caller may ask for up to
  1000.
- `patch()` is capped at 10 operations by Cosmos and guarded. Use it for partial updates; `upsert()`
  replaces the whole item and will erase fields written by another path.
- Point reads bypass the query predicate, so `canRead()` is mandatory after `readItem()`.

In the controllers, a hidden project returns 404 rather than 403, since a 403 would confirm the id
exists. Update paths refuse to reassign a partition key (`id` on projects, `projectId` on documents,
`type` on boundaries), because in Cosmos that is a delete-and-reinsert. Both document write paths call
`resolveDocumentAcl()`, so an intake upload cannot be published under a private project.

### Layering

Writes follow one import direction: `routes.js` -> `controllers/native/<kind>.js` -> `domain/<kind>.js` -> `repositories/<kind>.js` -> `db/cosmos-nosql` and `_sql`. `test/domain/layering.test.js` checks it by a text scan of `src/`.

- Route: decides who may call, by role only. The guard admits the roles eagle-api lists for the route in its `x-security-scopes`.
- Controller: an HTTP adapter. `writeHandler(domainFn)` resolves the caller's access, calls the domain function, maps its `status` to a response and redacts the saved row. The statuses are 200 or 201, 400, 403, 404, 409, and 503 when an etag race is lost after retries. A native controller that imports `domain/` never imports `db/*` and never writes `res.status` or `res.json`.
- Domain: the business rules. It checks the body with `_schema.check`, a typed allowlist that rejects unknown keys. It loads the row through a repository with the caller's access (an unreadable row is not found), refuses fields from `refusedWriteKeys`, then calls `writeRow`. A domain module never imports `http/*` or `db/*` and never touches `res`.
- Repository: storage only. It never imports the domain, the controllers, `utils/audit` or `vis/redact`. Three files are exempt: `repositories/links.js` and `repositories/_sql.js` for `vis/redact`, and `repositories/credentials.js` for `utils/audit`. The test also fails when an exemption no longer excuses a real violation.

`controllers/nosql/project.js` and `controllers/nosql/document.js` keep their Eagle-shaped handlers and their own `res` answers, but never import `db/*`. Their write rules live in the domain: `project-compose.js`, `project-rows.js`, `project-cascade.js` and `project-push.js` for projects, and `documents.js` and `document-ingest.js` for documents. Examples are `runCascade`, `mergeEaglePush`, `resolveDocumentAcl` and `recordIngested`. The test fails if either controller defines one of the moved rules again.

Only `src/controllers/` and `src/http/` import a controller. The same test checks this across all of `src/`, scripts included. A rule that a script needs lives in `src/domain/`: `update-announce.js` (`announce`), `public-config.js` (`PUBLIC_KEYS`, `pickPublicKeys`) and `users.js` (`storedRead`, beside `create` and `update`). Two scripts that import mirror controllers are exempt: `src/scripts/seed-public-reads.js` and `src/scripts/parity-map.js`. The push stamping that the mirror controllers share lives in `src/domain/eagle-push.js`.

`writeRow` writes through the etag-guarded retry loop, writes one audit event when the save succeeds, and throws if the caller gave no audit description. Authorization has no layer of its own: the route guard checks the role, `resolveAccess` and the access-filtered repository read check the record, and `refusedWriteKeys` checks the fields.

`test/controllers/route-inventory.test.js` reads the inventory files under `test/controllers/route-inventory/`. Every non-GET route needs an audit action or an exemption reason, and ported routes carry the eagle-api roles that must match the route guard. The per-object tracker is `docs/eagle-api-port.md` in the eagle-demi repository.

## Deletion semantics

| Action | What it does |
|---|---|
| Unpublish (`PUT /documents/:id/level`; `PUT /documents/:id/published` is a deprecated alias) | `isPublished: false`, `read[]` loses `public`, the document's AI Search ACL is rewritten, and its chunks are patched to the same ACL. This is the hide mechanism |
| Delete (`DELETE /documents/:id`) | Flags the row `isDeleted`, narrows `read[]` to staff (level 2) and rewrites the document's AI Search ACL and its chunks' ACL. The row, chunks and stored file stay, and document sync-out narrows Eagle's copy. A row held in Eagle answers 409, because eagle-api owns that delete |
| Hard delete (`DELETE /documents/:id?purge=true`) | Sysadmin only, else 403. Removes the Cosmos item, its chunks, and both the document and chunk entries in the search index. It is the incident door in `docs/takedown-runbook.md`. The seed's `--reconcile` uses the same helper (`src/helpers/purge.js`) for a document that left the feed, but a document that moved to a new row loses only its old row, through `repos.documents.deleteById` |
| The stored blob | Never deleted by any request path. The purge response says so explicitly (`storedFileRetained`) |

A purge removes index entries directly, because the change feed emits no deletes in latest-version mode,
so no soft-delete marker exists. They go before the record, so a retried purge finds everything again.
With search configured, an incomplete search cleanup keeps the record and `DELETE /api/documents/:id?purge=true` answers 503 with `Retry-After`. A retry finishes it.

## Object storage

`src/storage/` is the single entry point for stored files. Callers read through `getDownloadUrl`,
`getObjectStream` and `readRange`, write through `putFile`, `putObjectStream` and `getUploadUrl`
(with the headers from `uploadHeaders`), and manage keys with `statObject`, `copyObject` and
`removeObject`.

No bucket, container or client escapes the module. An explicit `STORAGE_BACKEND` (`minio` | `azure`)
picks the backend; an unknown value throws at load and the choice is never inferred from credentials.
The MinIO backend owns the environment key prefix, so no caller can forget it.

| | MinIO | Azure Blob |
|---|---|---|
| Auth | access key + secret | Entra managed identity, no keys (`allowSharedKeyAccess: false`) |
| Environment isolation | one bucket, nested key prefix | one container per environment, `documents-<env>` |
| Download URL | presigned GET | user delegation SAS, `sp=r`, https-only |
| Upload URL | presigned PUT, Content-MD5 signed into the link | SAS PUT. The PUT must send `x-ms-blob-type: BlockBlob`, and the store checks the Content-MD5 it receives |
| Checksum | the ETag, for a single-part upload only | `Content-MD5` on the blob. The ETag is opaque |
| Container creation | on demand | never; it comes from Bicep |

`statObject` returns `contentMd5` on both backends. Code that compares two copies of an object uses
size and `contentMd5`, and falls back to the ETag only when either side has none.

The blob name is the document's `s3Key`, with no prefix, so a key means the same object in both stores.

### The documents account

`azure/modules/document-storage.bicep` deploys the account `demidocs<env>…` with two containers,
`documents-<env>` and `sync-state-<env>`. Both environments set `deployDocumentStorage = true`.

| Setting | Value |
|---|---|
| Redundancy and tier | ZRS (`Standard_ZRS`), Hot |
| Versioning | On. Previous versions of a document blob are kept, and no lifecycle rule deletes them |
| Soft delete | 30 days for blobs and containers |
| Access | Shared keys off, anonymous access off. The API identity holds Data Contributor on both containers and Delegator on the account |
| Network | Public network access on, so browsers, the extraction host and the PDF title worker can follow a SAS link. The private endpoint stays for the Function app |
| Defender for Storage | On, with malware scanning on upload and the scan result written as a blob index tag. The `sync-state-<env>` container is excluded. The monthly scan cap is `documentCapGBPerMonth` |

The sync records in `sync-state-<env>` live in their own container because a metadata write on a
document blob would add a version and change its ETag.

Three Azure Blob traps:

- `Storage Blob Delegator` is required and `Storage Blob Data Contributor` does not imply it. Without
  it `getUserDelegationKey` fails, and with shared-key access disabled every download breaks.
- The delegation key's `signedStartsOn` and `signedExpiresOn` must be `Date` objects. The generated
  mapper types them as `String`, but `generateBlobSASQueryParameters` calls `toISOString()` on them.
- The delegation key is cached for 30 minutes (it is valid up to 7 days). Uncached, every download
  adds a round trip; cached too long, it produces SAS URLs that fail authentication.

[[Operating-DEMI-in-Azure]] ("Store sync and the flip to Azure") owns the sync and the steps to move
the primary store.

## Map boundary layers

Boundary polygons are pre-generated static assets under `frontend/public/assets/geojson/`, not live
WFS calls, which cost 3–8 s per layer and rate-limit. `scripts/export-topological-boundaries.js`
generates them. Mapshaper simplifies each layer through its shared topological arc graph
(`-clean -simplify visvalingam keep-shapes`), never polygon by polygon. Neighbouring polygons store
shared edges in reverse vertex order, so separate downsampling leaves overlaps and slivers.

The seeder also reads these files, so `scripts/package-api.py` re-includes that path out of the
excluded `frontend/` tree. Without it the seed fails in Azure with ENOENT on `regional_districts.geojson`.

## See also

- [[User-Data]] — the `/me` routes, saved map areas and preferences
- [[Environment-Reality-and-Operational-Gotchas]] — what exists in Azure, and the traps
- [[Search-and-Retrieval]] — AI Search configuration and the retrieval measurements
- [[Extraction-Pipeline]] — how documents become chunks
- [[ADR-004-Read-ACL-Authorization-Model]] — the read-ACL authorization decision
