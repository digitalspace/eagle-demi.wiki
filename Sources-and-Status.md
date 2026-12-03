# Sources and Status

Every data source and served surface in DEMI, each in exactly one state. Counts are measured
2026-08-26 against the live test API.

**Prod holds Eagle and Track data only.** The demo frontend and every enrichment source are test-only.

States:

- **Served**: reachable from eagle-public, the demo frontend or an API route; works end to end and has a test.
- **Proven, parked**: proves a source can be added; runs on demand and writes nothing a served surface reads.
- **Built, off**: code and routes exist but no schedule or setting turns them on, so nothing runs and every route answers 404.
- **Gone**: nothing references it; code, container and Bicep go together.

## Surfaces

| Surface | Environment | Routes consumed |
|---|---|---|
| eagle-public (`bcgov/eagle-public`) | test | `GET /api/search` only, datasets `Project`, `Document`, `DocumentChunk` (`src/app/services/api.ts:52`), plus `GET /api/documents/recent-uploads` for the homepage panel ([[Recent-Uploads]]). Item reads, downloads, RecentActivity and ProjectNotification stay on eagle-api. Prod site search reads `/demi-search`, the same route as test |
| Demo frontend Project details `/project-details`, `/project-details/:id` | test only | `GET /projects/:id` for the project, then NRPTI's public API straight from the browser; see [NRPTI mines and records](#nrpti-mines-and-records). Staff only, registered only when `ENVIRONMENT` is `dev` or `test`: `GET /projects/:id/sheet-works` and `GET /sheet-works/summary` (source: Business works spreadsheets, in the Sources table) |
| Demo frontend Workplans `/workplans` and Record `/workplans/:projectId` | test only | Staff only, registered only when `ENVIRONMENT` is `dev` or `test`: `GET /workplans`, every shown work (Track and sheet) of the projects the caller may read, sorted by `projectId`. Both screens read it. It leaves out the Track copies a sheet work replaces, and sends the project's `eagleId` and `outcomeFrom` (`track` when a sheet work with no outcome took its Track copy's). It ignores `WORKS_READ_SOURCES` and leaves the public project read as it is. Each phase carries a `timeLimit` ([Workplans phase time limits](#workplans-phase-time-limits)). A Track work, and a sheet work that replaces one, carries `team` and `staff`, and every row of a project carries `activityGroup`, `projectEpd` and `projectLead` ([[Workplans-Screen]], Payload). The edge read allowlist omits it, so the public host answers 404 |
| Demo frontend `/map`, `/search`, `/summary`, `/intake` | test only | `/config`, `/boundaries*`, `/search`, `/search/summary`, `/documents/:id/download` |
| eagle-api mirror push | test | `PUT /eagle/projects/:eagleId`, `PUT /eagle/documents/:eagleId` ([[Sync-Architecture]]) |
| Extractor (Container Apps job `demi-extract-cpu-<env>`) | test | `GET /documents/:id`, `GET /documents/:id/download`, `POST /documents/:id/chunks`. The off-platform host is a secondary path and also reads `GET /documents/scan` ([[Extraction-Pipeline]]) |
| Document intake | test | Write role: `POST /intake/uploads`, `GET /intake/uploads` and `POST /intake/uploads/:id/abandon`, then `PUT /documents/:id` and `PUT /documents/:id/level`. Sign-in only: `GET /intake/uploads/:id`. The parent in `projectId` is a project or a project notification. Where the intake account is not deployed (`deployDocumentIntake` is false, as in the prod parameter file) the four intake routes answer 503 ([[Document-Intake]]) |
| Admin | test | `/db/stats`, `/admin/index-progress`, `/admin/api-keys*`, `POST /admin/sync/wildfires`, `/admin/audit`, `/admin/analytics`, `/admin/cost` |
| No consumer, test only | — | `GET /projects/:id/mines` and `GET /projects/:id/regulatory-records`: 404 unless `ENRICHMENT_SOURCES` lists `nrpti`; no frontend reads them. The Project details page reads NRPTI itself, in the browser ([NRPTI mines and records](#nrpti-mines-and-records)) |
| No consumer | — | `GET /projects`, `/projects/:id`, `/documents`, `/documents/:id` — anonymous, API-first; list pages cap at 100 rows without a credential. `/api-docs` is test-only and 404s in prod |

## Workplans phase time limits

Each phase of `GET /workplans` carries a `timeLimit` object, counted in whole calendar days, or `null` when the phase has no legislated day budget and start.

| Field | Value |
|---|---|
| `timeLimit` | `null` unless the phase is legislated, has `numberOfDays` and has a `startDate` |
| `dayCount` | `one` only for a Track work's phase that starts on the known end of a legislated phase before it, or the day after. The start day then counts as day 1. Otherwise `zero`. A sheet work's phase is always `zero`: it starts on the date the phase before it ended, that shared date is day zero, and the count starts the day after |
| `allowedDays` | `numberOfDays` plus `extensionDays`; `null` when `extensionDays` is `null` |
| `deadline` | The start plus `allowedDays` and `suspendedDays`, minus 1 on `one`; `null` when either count is `null` |
| `countedDays` | Days from the start to the phase end, or while the phase runs to today (Pacific) or to the start of its open suspension, minus `suspendedDays`, plus 1 on `one`. 0 before the phase starts. `null` when `suspendedDays` is `null`, the end is before the start, or the phase is neither finished nor running |
| `overDays` | `countedDays` past `allowedDays`, or 0 when within it, while an open suspension holds the phase, or when `coveredByExtension` is `true`. `null` when `countedDays` or `allowedDays` is `null` or `endKnown` is `false`, unless an extension order covers the phase |
| `endKnown` | `false` on a 2002 sheet Evaluation with no Extra Time phase after it, because the time before Review is proponent time; otherwise `true` |
| `coveredByExtension` | `true` on a finished phase whose end is known (`endKnown` is `true`) and not before its start, that ended past its limit and has an extension order that covers it. The limit is the start plus `numberOfDays` and `suspendedDays`, minus 1 on `one`. Dated orders are taken in date order. An order dated before the limit adds its days to it. A Track extension order (event type 10) or a sheet `extension` interruption dated on or after the limit covers the phase to its end. A Track interregnum (event type 11) only adds its days and never covers. An order is dated by the Track milestone's actual date, or the sheet interruption's `startDate`. A sheet extension with no `startDate` covers the phase when it is past `allowedDays` or `allowedDays` is `null`. So does a limit that an order with an unknown day count leaves unknown. A running phase is never covered |

A phase runs when its work is in progress or suspended, Track has not switched the work off, and Track does not mark another phase current. An unfinished phase that does not run has no count. A running phase under an open suspension (Track `isSuspended`, or a sheet suspension covering today) counts only to the day the suspension began and is never over.

## Sources

| Source | State | Depended on by | Evidence |
|---|---|---|---|
| `projects` container + `projects` index | Served | both frontends | 393 rows, 348 of them anonymously readable |
| `documents` + index | Served | both frontends, download | 61,587 rows |
| `chunks` + index | Served | deep search, `DocumentChunk` dataset, summariser | 1,128,576 rows, matching the index; the only extracted copy |
| epictrack-api `GET /api/v1/projects` | Served | Track-sourced project identity and fields | read by the `syncTrackProjects` timer and nightly by `sync-track-teams.js` ([[Sync-Architecture]]), with the `demi-track-reader` bearer; the mirror is `sync-track-projects.js` |
| epictrack-api `GET /api/v1/works` + `/works/<id>/phases` | Served | `phases` on project rows, and the derived `assessments`, `phaseIds` and `activeWork` | nightly run, same bearer; see Track work phases below |
| epictrack-api `GET /api/v1/works/<id>/staff-roles?is_active=true` | Served, dev and test only | `team` and `staff` on Track works, and on the sheet works that replace one, in `GET /workplans` | nightly run, same bearer; stored in one `track-staff` document per project; see [[Sync-Architecture]] under "Track works" |
| epictrack-api milestone events and outcome configurations | Served | eagle-public project Timeline tab (PR #998, `react` line) | reads `works` from the public project read; nightly run only; `TRACK_WORKS_SYNC` is `true` in test and prod; rules in [[Sync-Architecture]] under "Track works" |
| Track static file `src/data/track_projects_enriched.json` | Served (seed) | 382 Track-sourced projects | the fallback when no reader client is configured; carries no work phases or works |
| eagle-api push | Served | project and document mirroring | `PUT /eagle/{projects,documents}/:eagleId` ([[Sync-Architecture]]) |
| Eagle seed `src/scripts/seed-nosql.js` | Served (on demand) | corpus refresh, disaster recovery | reads prod eagle-api's public API; see [[Seeding]] |
| Eagle-only projects | Served | project list, project search, document search, point reads | `sourceSystem: 'eagle'`, id prefix `eagle-`; counted as `unlinkedProjects` by `GET /api/db/stats` |
| `boundaries` | Served, test only | demo `/map` | 281 rows (Municipality 160, Electoral District 93, Regional District 28), `simplifiedGeometry` only; the prod container is empty |
| `config` | Served | `/api/config` on every page load | 1 row |
| `apikeys` | Served (infra) | `authMiddleware` | — |
| `sources.wildfire` on project rows | Served, test only | demo `/map` panel | `activeCountWithin50km`, `nearestDistanceKm`, `firesOfNoteNearby`, `lastCalculatedAt`, written by `sync-wildfires.js` and read under those names by `frontend/src/api/types.ts` and `frontend/src/map/map-state.ts` |
| `wildfires` container + `sync-wildfires.js` | Proven, parked | nothing reads the container | write-only repository; no schedule; only `POST /admin/sync/wildfires` |
| DataBC wildfire WFS | Served (external, browser-side) | demo `/map` fire layer | `wildfiresUrl` in `frontend/src/api/layers.ts`, used by `MapExplorer.tsx`; no DEMI storage |
| NRPTI public search | Built, off | `mines`, `regulatoryRecords`, `sources.nrpti` | read by `src/scripts/sync-nrpti.js`; datasets and link rules under [NRPTI mines and records](#nrpti-mines-and-records) |
| NRPTI public search, read by the browser | Served, test only (external, browser-side) | Project details `/project-details/:id` | `frontend/src/api/nrpti.ts`, `frontend/src/screens/NrptiPanel.tsx`; no DEMI storage, no browser storage; needs the NRPTI host in the DEMI CSP `connect-src` |
| Business works spreadsheets (1996 and 2002 Acts) | Served, test only | Project details `/project-details` and `/project-details/:id`; Workplans `/workplans` and `/workplans/:projectId` | stored as `works` rows with owner `sheet`, loaded by `yarn works:load` ([prod flip runbook](https://github.com/digitalspace/eagle-demi/blob/main/docs/prod-flip-runbook.md)); public read off because `WORKS_READ_SOURCES` is `track`; load output on test: 715 works (184 under the 1996 Act, 531 under the 2002 Act) and 161 override markers |
| `mines` container | Built, off | `GET /projects/:id/mines` | one row per mine and linked project; 7-day TTL; none in prod |
| `regulatoryRecords` container | Built, off | `GET /projects/:id/regulatory-records` | inspections, orders and the like by `kind`; 7-day TTL; none in prod |
| `sources.nrpti` on project rows | Built, off | nothing; the Project details page reads NRPTI directly | per-project summary written by `sync-nrpti.js`; dropped from the API unless `ENRICHMENT_SOURCES` lists `nrpti` |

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

## NRPTI mines and records

Two readers use NRPTI's public search API and share no code. The sync below copies into DEMI and is off. The Project details page reads in the browser and stores nothing.

`src/scripts/sync-nrpti.js` copies NRPTI mines and regulatory records onto DEMI projects. It is off in test and prod: no schedule is set and `ENRICHMENT_SOURCES` leaves out `nrpti`. Prod keeps Eagle and Track data only: it has no NRPTI containers, no timer, and both routes answer 404.

### Browser read (Project details)

The "NRPTI (CORE stand-in)" section of `/project-details/:id` calls `https://nrpti-api-f00029-prod.apps.silver.devops.gov.bc.ca/api/public/search` from the browser, with no token. Nothing goes through DEMI, and nothing is kept in DEMI or in browser storage: the business has not approved storing NRPTI data. The code is `frontend/src/api/nrpti.ts` and `frontend/src/screens/NrptiPanel.tsx`.

- Mines (`MineBCMI`) match `and[_epicProjectIds]` on the project's Eagle id. Six business projects whose mine lacks that id use a fixed Eagle id to mine `_sourceRefId` table in `nrpti.ts`.
- Records come in one call per read, with the ten record datasets comma-listed. They match `and[_epicProjectId]`, and repeated `and[mineGuid]` for any of the project's mines. Galore Creek's 9 EPD inspections carry no project or mine id, so they are fetched by fixed record ids (repeated `and[_id]`).
- Rows with `sourceSystemRef` `epic` are dropped, as in the sync. Only public documents show. A permit number shows only when `showPermitNumber` is true. `issuedTo` and `summary` are never read.
- Pages hold 1000 rows, newest first, at most 5 pages. A query that hits the cap says so on the page.
- The four queries render as each lands; a project takes about 5 seconds.
- The project search tags the 37 projects on the business list with an "NRPTI" pill. Giscome and Sulphurets are on the list but have no confirmed NRPTI match, so they show no data.

The browser needs the NRPTI host in the DEMI CSP `connect-src`. That is `demiCsp` in `eagle-edge` `azure/main.bicep`; only test has a DEMI frontend site, so prod never applies it. `vite dev` sends no CSP.

### Link rules

- A row links to a DEMI project only by EPIC project id: `_epicProjectId` on a record, `_epicProjectIds` on a mine, matched to `projects.eagleId`.
- Names are never compared. Rows that match no project are dropped; the sync creates no project.
- Where two project rows share an Eagle id, the link goes to the row `GET /projects/:eagleId` returns: a non-twin over the `eagle-<id>` twin, then a Track row, then the lowest id. Deleted projects never link.
- A mine that names several projects becomes one row per linked project, because the access check compares one `projectId` value. A credential scoped to project P reads only its own rows.
- NRPTI rows with `sourceSystemRef` `epic` are skipped as `eagleOrigin`: NRPTI copied them from Eagle, and DEMI already holds them.
- The other drop reasons are `noEpicId` and `unknownEpicId`.

### Datasets

| Dataset | Fetched | Becomes |
|---|---|---|
| `MineBCMI` | yes | `mines` rows |
| `Inspection`, `Order`, `AdministrativePenalty`, `Warning`, `Certificate`, `Permit`, `Agreement`, `ConstructionPlan`, `ManagementPlan`, `SelfReport` | yes | `regulatoryRecords` rows, `kind` is the dataset name in lower camel case |
| `Correspondence`, `Report`, `DamSafetyInspection`, `AnnualReport` | no | carry a mine id only, so no project link exists; linking through the mine is undecided |
| `AdministrativeSanction`, `Ticket`, `RestorativeJustice`, `CourtConviction` | no | no row carries an EPIC project id (measured 2026-11-16) |
| `CollectionBCMI` | no | a grouping, not a record |

### Stored shape

| Container | Partition | Row id | Fields |
|---|---|---|---|
| `mines` | `/projectId` | `<mineGuid>:<projectId>` | `projectId`, `eagleId`, `mineId`, `mineNo`, `name`, `permitNumber`, `permittee`, `status`, `type`, `commodities`, `region`, `tailingsImpoundments`, `location`, `summary`, `description`, `links`, `source`, `read`, `syncedAt` |
| `regulatoryRecords` | `/projectId` | `nrpti-<_id>` | `projectId`, `eagleId`, `kind`, `title`, `subtype`, `issuedAt`, `issuingAgency`, `issuedTo`, `summary`, `documents`, `source`, `read`, `syncedAt` |

- `source` is `{ system: 'nrpti', upstream, id, updatedAt }`. `upstream` is `core` for a mine and NRPTI's `sourceSystemRef` for a record.
- `permitNumber` is null when NRPTI sets `showPermitNumber` to false. A mine's `summary` and `description` are HTML as NRPTI publishes them.
- `documents` keeps only publicly readable files that have a URL, as `{ fileName, url }`.
- `read` is the public read list; NRPTI's own `read` and `write` are not copied.
- `sources.nrpti` on the project row holds `mines` (`mineId`, `name`, `status`, `commodities`), `recordCounts` per `kind`, `lastRecordDate` and `lastCalculatedAt`.

### Field visibility

Levels are in `src/vis/catalog/mines.js`, `regulatory-records.js` and `projects.js` ([[Attribute-Level-Access]] explains the levels; 4 is anonymous, 2 is staff).

| Field | Default level | Maximum level |
|---|---|---|
| Every stored field above except `issuedTo`, `source` and `read` | 4 | 4 |
| `issuedTo` on a record | 2 | 4 |
| `source` | 2 | 2 |
| `sources.nrpti` on the project | 4 | 4 |

`issuedTo` can name a private person, so it stays staff-only until a dial raises it. NRPTI's age rule for that field is not carried over. The field is empty unless NRPTI's name block is publicly readable and the name is not `Unpublished`.

### Routes

| Route | Answers |
|---|---|
| `GET /projects/:id/mines` | The project's `mines` rows |
| `GET /projects/:id/regulatory-records` | The project's `regulatoryRecords` rows |

- `:id` is a DEMI id or a 24-character hex Eagle id, resolved as `GET /projects/:id` does.
- Both answer 404 when `ENRICHMENT_SOURCES` lacks `nrpti` and when the caller cannot see the project.
- `pageSize` and `continuationToken` page the list; the next token comes back in the `x-continuation-token` header. Signed-in callers get `cache-control: no-store`.

### Running the sync

| Setting | Test | Prod | Effect |
|---|---|---|---|
| `ENRICHMENT_SOURCES` | `wildfire` | empty | `--live` writes only when it lists `nrpti`; the routes and `sources.nrpti` need it too |
| `NRPTI_SYNC_SCHEDULE` | unset | unset | registers the `syncNrpti` timer; unset, no timer exists |

- With a schedule set, the timer runs a live sync and logs a failure without rethrowing.
- The CLI runs a dry run by default and writes nothing. `--live` writes only when `ENRICHMENT_SOURCES` lists `nrpti`.
- `--clear-only` counts the projects that hold `sources.nrpti`. `--clear-only --live` removes it from each of them, whatever `ENRICHMENT_SOURCES` says.
- No admin route runs the sync; a full sweep suits the timer or the CLI, not one request.
- A run reads every page before it writes, so a failed page leaves DEMI as it was. It then upserts both containers, patches `sources.nrpti` on linked projects, and removes it from every other project.

CLI commands and the result line: repo README, "NRPTI sync (test only)".

## Prod purity

`sources.*` on a project row is the only place non-Eagle/Track data touches a served row. The `sources` branch of `src/vis/redact.js` keeps a key only when the `ENRICHMENT_SOURCES` app setting lists it: `wildfire` in test, empty in prod. A corpus copied from test into prod serves no enrichment data even if the rows carry it.

`deployEnrichment: false` in `azure/main.prod.bicepparam` leaves prod with no `wildfires`, `mines` or `regulatoryRecords` container ([[Azure-Environments]]).

## Contract for adding an enrichment source

This is a contract, not a code layer: two sources exist, wildfire (DataBC parsing) and NRPTI (id linking), and neither shares a runner.

1. `src/scripts/sync-<name>.js`, runnable from the CLI. `POST /admin/sync/<name>` (`authMiddleware` + `requireAdmin`) is optional; a run too long for one request is CLI only. A timer is allowed when a consumer needs freshness or when TTL'd rows need refreshing.
2. Writes `sources.<name>` on `projects`, always with `lastCalculatedAt`. A container is optional; it carries a TTL, and a read route serves it.
3. The `sources` allowlist in `src/vis/redact.js` and `ENRICHMENT_SOURCES` gate what leaves the API. A container's read route answers 404 unless the setting lists the source.
4. A row links to a project by an id the source carries, never by name; rows with no match are dropped.
5. The consumer renders the stamp and handles absence, which is what prod looks like.
6. One test asserts the written shape is the shape the consumer reads.
