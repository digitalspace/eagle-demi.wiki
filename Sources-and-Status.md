# Sources and Status

Every data source and served surface in DEMI, each in exactly one state. Measured 2026-08-24
against the deployed test bundle and the live test API. Direction: **prod serves Eagle + Track data
only, to eagle-public, through `GET /api/search`.** The demo frontend and its enrichment sources
are a test-only surface — supported there, never deployed to prod.

States:

- **Served** — reachable from eagle-public or the demo frontend; must work end to end and have a test.
- **Proven, parked** — exists to prove a source can be added; runs on demand, writes nothing a
  served surface reads.
- **Gone** — nothing references it; code, container and Bicep go together.

## Surfaces

| Surface | Environment | Routes consumed |
|---|---|---|
| eagle-public (`bcgov/eagle-public`) | test now, prod after §4 of `TODO.md` | `GET /api/search` only, datasets `Project`, `Document`, `DocumentChunk` (`src/app/services/api.ts:52,198`). Item reads, downloads, RecentActivity and ProjectNotification stay on eagle-api. |
| Demo frontend `/map`, `/search`, `/summary`, `/intake` | test only | `/config`, `/boundaries*`, `/search`, `/search/summary`, `/documents/:id/download` |
| Extractor / intake (GPU box, Submit later) | test | `POST /documents`, `/documents/extract`, `/documents/:id/chunks`, `PUT /documents/:id*` |
| Admin | test | `/db/stats`, `/admin/index-progress`, `/admin/api-keys*`, `POST /admin/sync/wildfires` |
| No consumer | — | `GET /projects`, `/projects/:id`, `/documents`, `/documents/:id` — anonymous, API-first surface; `TODO.md` §2.4 sign-off |

## Sources

| Source | State | Depended on by | Evidence | To promote / retire |
|---|---|---|---|---|
| `projects` container + `projects` index | Served | both frontends | 392 rows (prod-sourced 2026-08-25), 348 anonymous | — |
| `documents` + index | Served | both frontends, download | 61,587 rows (prod-sourced 2026-08-25) | — |
| `chunks` + index | Served | deep search, DocumentChunk dataset, summariser | 1,128,733 rows, only extracted copy | — |
| Track static file `src/data/track_projects_enriched.json` | Served (seed) | 382 track-sourced projects | snapshot 2026-07-29 | live feed: wiki `Track-Feed-Request` |
| Eagle seed `src/scripts/seed-nosql.js` | Served (ran 2026-08-25 against prod, `--reconcile`) | corpus refresh | preserves extraction state; deletes surplus under a ceiling | re-run on demand until the Eagle push (3.7) lands |
| 6 Eagle-only projects, 227 documents | Served, unlisted | document search, point reads | `sourceSystem: 'eagle'`, hidden from project list by `sourceSystem eq 'track'` | retained by direction; a Track counterpart lists them |
| `boundaries` | Served, test only | demo `/map` | 281 rows (Municipality 160, Electoral District 93, Regional District 28), `simplifiedGeometry` only | not copied to prod |
| `config` | Served | `/api/config` on every page load | 1 row | — |
| `apikeys` | Served (infra) | `authMiddleware` | — | — |
| `sources.wildfire` on project rows | Served, test only — **broken until `TODO.md` §3.1** | demo `/map` panel | sync writes `activeCountWithin50km`, `nearestDistanceKm`, `firesOfNoteNearby`, `lastCalculatedAt`; bundle reads `count`, `activeNearby`; all rows stamped 2026-08-11 | repair the reader; stays on-demand |
| `wildfires` container + `sync-wildfires.js` | Proven, parked | nothing reads the container | write-only repository; no schedule; only `POST /admin/sync/wildfires` | scheduler only if someone asks |
| DataBC wildfire WFS | Served (external, browser-side) | demo `/map` fire layer | fetched in `map-explorer.component.ts:888`; no DEMI storage | — |
| NRPTI | Gone | — | removed `952f5de` 2026-08-07; 9 comment/fixture mentions left | re-enters only as a new source under the contract below |
| `logs` | Gone | — | 0 code references, 0 rows; logging is stdout + OTel | remove from Bicep, hand-delete container |
| `leases` | Gone | — | 0 code references; change-feed trigger never built | same |
| `syncState` | Gone | — | live, undeclared, empty (`cosmos-nosql.bicep:437`) | hand-delete |
| Old `demi-*` indexes + indexers | Gone (deleted 2026-08-24) | — | rollback is refill-from-Cosmos; `demi-*-ds` data sources kept | — |
| eagle-search + eagle-public in OpenShift dev/test | Retiring | test rproxy `ROOT` already AFD; dev site still the pod | `TODO.md` §5 | prod kept as switch-back |

## Prod purity

`sources.*` on a project row is the only place non-Eagle/Track data touches a served row, and
`publicView` (`src/repositories/projects.js`) already allowlists it. `TODO.md` §3.2 makes that
allowlist an app setting, `ENRICHMENT_SOURCES` — `wildfire` in test, empty in prod — so a corpus
copied from test into prod serves no enrichment data even if the rows carry it. Prod Bicep declares
`projects`, `documents`, `chunks`, `config`, `apikeys` only.

## Contract for adding an enrichment source

Documented here, not as a code layer — one source exists and its DataBC parsing is most of it.

1. `src/scripts/sync-<name>.js`, runnable from the CLI and `POST /admin/sync/<name>` (`authMiddleware` + `requireWrite`). No scheduler unless a consumer needs freshness.
2. Writes only `sources.<name>` on `projects`, always with `lastCalculatedAt`. A scratch container is optional and TTL'd.
3. `publicView` and `ENRICHMENT_SOURCES` gate what leaves the API.
4. The consumer renders the stamp and handles absence — absence is what prod looks like.
5. One test asserts the written shape is the shape the consumer reads. The wildfire bug was the absence of exactly this test.
