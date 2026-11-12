# Sources and Status

Every data source and served surface in DEMI, each in exactly one state. Counts are measured
2026-08-26 against the live test API.

**Prod holds Eagle and Track data only.** The demo frontend and every enrichment source are test-only.

States:

- **Served**: reachable from eagle-public or the demo frontend; works end to end and has a test.
- **Proven, parked**: proves a source can be added; runs on demand and writes nothing a served surface reads.
- **Gone**: nothing references it; code, container and Bicep go together.

## Surfaces

| Surface | Environment | Routes consumed |
|---|---|---|
| eagle-public (`bcgov/eagle-public`) | test | `GET /api/search` only, datasets `Project`, `Document`, `DocumentChunk` (`src/app/services/api.ts:52`), plus `GET /api/documents/recent-uploads` for the homepage panel ([[Recent-Uploads]]). Item reads, downloads, RecentActivity and ProjectNotification stay on eagle-api. Prod site search reads `/demi-search`, the same route as test |
| Demo frontend `/map`, `/search`, `/summary`, `/intake` | test only | `/config`, `/boundaries*`, `/search`, `/search/summary`, `/documents/:id/download` |
| eagle-api mirror push | test | `PUT /eagle/projects/:eagleId`, `PUT /eagle/documents/:eagleId` ([[Sync-Architecture]]) |
| Extractor / intake (GPU box) | test | `POST /documents`, `/documents/extract`, `/documents/:id/chunks`, `PUT /documents/:id`, `PUT /documents/:id/published` |
| Admin | test | `/db/stats`, `/admin/index-progress`, `/admin/api-keys*`, `POST /admin/sync/wildfires`, `/admin/audit`, `/admin/analytics`, `/admin/cost` |
| No consumer | — | `GET /projects`, `/projects/:id`, `/documents`, `/documents/:id` — anonymous, API-first; list pages cap at 100 rows without a credential. `/api-docs` is test-only and 404s in prod |

## Sources

| Source | State | Depended on by | Evidence |
|---|---|---|---|
| `projects` container + `projects` index | Served | both frontends | 393 rows, 348 of them anonymously readable |
| `documents` + index | Served | both frontends, download | 61,587 rows |
| `chunks` + index | Served | deep search, `DocumentChunk` dataset, summariser | 1,128,576 rows, matching the index; the only extracted copy |
| epictrack-api `GET /api/v1/projects` | Served | Track-sourced project identity and fields | read by the `syncTrackProjects` timer and nightly by `sync-track-teams.js` ([[Sync-Architecture]]), with the `demi-track-reader` bearer; the mirror is `sync-track-projects.js` |
| epictrack-api `GET /api/v1/works` + `/works/<id>/phases` | Served | `phases` on project rows, and the derived `assessments`, `phaseIds` and `activeWork` | nightly run, same bearer; see Track work phases below |
| epictrack-api milestone events and outcome configurations | Served | eagle-public project Timeline tab (PR #998, `react` line) | reads `works` from the public project read; nightly run only; `TRACK_WORKS_SYNC` is `true` in test and prod; rules in [[Sync-Architecture]] under "Track works" |
| Track static file `src/data/track_projects_enriched.json` | Served (seed) | 382 Track-sourced projects | the fallback when no reader client is configured; carries no work phases or works |
| eagle-api push | Served | project and document mirroring | `PUT /eagle/{projects,documents}/:eagleId` ([[Sync-Architecture]]) |
| Eagle seed `src/scripts/seed-nosql.js` | Served (on demand) | corpus refresh, disaster recovery | reads prod eagle-api's public API; see [[Seeding]] |
| Eagle-only projects | Served | project list, project search, document search, point reads | `sourceSystem: 'eagle'`, id prefix `eagle-`; counted as `unlinkedProjects` by `GET /api/db/stats` |
| `boundaries` | Served, test only | demo `/map` | 281 rows (Municipality 160, Electoral District 93, Regional District 28), `simplifiedGeometry` only; the prod container is empty |
| `config` | Served | `/api/config` on every page load | 1 row |
| `apikeys` | Served (infra) | `authMiddleware` | — |
| `sources.wildfire` on project rows | Served, test only | demo `/map` panel | `activeCountWithin50km`, `nearestDistanceKm`, `firesOfNoteNearby`, `lastCalculatedAt`, written by `sync-wildfires.js` and read under those names by `registry.models.ts` |
| `wildfires` container + `sync-wildfires.js` | Proven, parked | nothing reads the container | write-only repository; no schedule; only `POST /admin/sync/wildfires` |
| DataBC wildfire WFS | Served (external, browser-side) | demo `/map` fire layer | fetched in `map-explorer.component.ts:888`; no DEMI storage |
| NRPTI | Gone | — | no ingest path |

## Track work phases

`phases` on a project row is the assessment schedule eagle-public draws its progress rail from.
Track is the only source. Eagle's `currentPhaseName` and `phaseHistory` are a separate record this
does not touch.

`assessments[]`, `phaseIds` and `activeWork` on a project row have no upstream source. DEMI derives
them from the project's public Eagle documents and comment periods, plus its Track works and phases.
The nightly assessment pass writes them; its flag and rules are in [[Sync-Architecture]] under
"Assessment pass".

Two epictrack-api endpoints, on the same bearer as the project list:

1. `GET /api/v1/works`, once. Each work carries `project_id`, `work_type_id` and `is_active`.
2. `GET /api/v1/works/<id>/phases`, once per project, for the one work whose `work_type_id` is 6
   (Assessment). Where a project has two assessment works the active one wins, then the highest
   work id.

`GET /api/v1/work-phases` cannot replace the pair. Its rows carry no project id, and it returns only
completed, legislated phases that ran over or under budget. `GET /api/v1/projects?with_works=true`
only filters the project list and returns no works.

Each phase carries `name`, `eaActId`, `eaActName`, `workType`, `startDate`, `endDate`,
`numberOfDays`, `legislated`, `sortOrder` and `isCompleted`, ordered by `sortOrder`. They read from the
snake-case fields of `work_phase`, with three exceptions. `name` falls back to the phase's own name,
`eaActId` and `eaActName` come from `work_phase.phase` (`ea_act_id`, `ea_act.name`), and `workType`
comes from `work_phase.phase.work_type.name`. Dates are ISO 8601 or `null`.

Nothing else off a phase row leaves DEMI: staff and responsibility notes stay upstream. The whole
array is public (`src/vis/catalog/projects.js`, `defaultVis: 4`).

`sync-track-teams.js` pulls the phases and `sync-track-projects.js` writes them with the other
Track-owned fields. The five-minute poll pulls none, so phases change in the nightly run, or on a push once `WORKS_READ` is on ([[Sync-Architecture]] under "Track push"). A run
that pulls none leaves the stored ones alone. `trackPhases=` in the nightly summary line counts the
projects it had phases for, and `reconcile-eagle.js` reports the same count read-only.

The same nightly run can also mirror each project's works and milestones into `works[]`, behind
`TRACK_WORKS_SYNC`. It reads the same `GET /api/v1/works` list, then phases, milestone events and
outcome names per work. Types, stored keys, budget and the Eagle push rule:
[[Sync-Architecture]] under "Track works".

**`GET /api/projects/:id` accepts an Eagle id.** A 24-character hex `:id` resolves through `eagleId`;
a Track project number or `eagle-<ObjectId>` is a DEMI id. The two id spaces cannot collide and answer
under the same ACL and field redaction ([[Identity-Model]]).

## Prod purity

`sources.*` on a project row is the only place non-Eagle/Track data touches a served row. `publicView`
(`src/repositories/projects.js`) allowlists it against the `ENRICHMENT_SOURCES` app setting: `wildfire`
in test, empty in prod. A corpus copied from test into prod serves no enrichment data even if the rows
carry it.

`deployEnrichment: false` in `azure/main.prod.bicepparam` leaves prod with no `wildfires` container ([[Azure-Environments]]).

## Contract for adding an enrichment source

This is a contract, not a code layer: one source exists and its DataBC parsing is most of it.

1. `src/scripts/sync-<name>.js`, runnable from the CLI and `POST /admin/sync/<name>` (`authMiddleware` + `requireWrite`). No scheduler unless a consumer needs freshness.
2. Writes only `sources.<name>` on `projects`, always with `lastCalculatedAt`. A scratch container is optional and TTL'd.
3. `publicView` and `ENRICHMENT_SOURCES` gate what leaves the API.
4. The consumer renders the stamp and handles absence, which is what prod looks like.
5. One test asserts the written shape is the shape the consumer reads.
