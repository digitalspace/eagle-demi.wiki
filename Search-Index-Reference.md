# Search index reference

The three Azure AI Search indexes DEMI queries. Definitions are committed under `azure/search/` and
applied by `src/scripts/apply-search-definitions.js`. The JSON in the tree is the authority on which
fields are searchable, retrievable and filterable.

Overview: [[Search-and-Retrieval]].

## Indexes, indexers and data sources

| Index | Indexer | Data source | Cosmos container |
|---|---|---|---|
| `chunks` | `chunks-indexer` | `demi-chunks-ds` | `chunks` |
| `documents` | `documents-indexer` | `demi-documents-ds` | `documents` |
| `projects` | `projects-indexer` | `demi-projects-ds` | `projects` |

Routes that read the `projects` index: `GET /search`, `GET /search/counts`, native `GET /projects`,
native `GET /counts?kind=projects` and `GET /suggest?kind=projects`. `GET /suggest` reads the index behind each kind's native list, except `kind=comment-periods`, which reads Cosmos. Routes for `documents` and `chunks`: [[Search-Query-Construction]], [[Native-List-Reads]], [[Deep-Search-Queries]].

Index names come from `SEARCH_INDEX`, `SEARCH_INDEX_DOCUMENTS` and `SEARCH_INDEX_PROJECTS` and
default to the names above. Each indexer runs on a `PT5M` schedule with `maxFailedItems: 0` and an
`_ts` high-water mark.

`SEARCH_INDEX_ACTIVITIES` and `SEARCH_INDEX_PROJECT_NOTIFICATIONS` have no default. Absent or empty means Cosmos answers the keyword search, and a 404 for a missing index falls back the same way.

The data source's `SELECT` decides which Cosmos columns the indexer sees. A field missing from it stays null with no error. `apply-search-definitions.js` never writes a data source and warns when the live one differs from the committed copy. Only `put-search-datasources.js` does.

No data source declares a `dataDeletionDetectionPolicy`, so deletes are application work: [[Search-Query-Construction]].

The indexer mints chunk keys with `base64Encode`, which is .NET `HttpServerUtility.UrlTokenEncode`. It swaps `+` and `/` for `-` and `_` and turns `=` padding into a digit count, so `...YzA=` is stored as `...YzA1`. Keys are read back, never derived.

## Api-versions

Indexes, indexers and every query call use `2024-07-01`. Data sources use `2024-05-01-preview`, because a data source carrying a user-assigned `identity` is rejected on `2024-07-01`, so `put-search-datasources.js` pins its own version.

## Similarity, analyzers and semantic configuration

All three indexes use BM25 similarity with Azure's default `k1` and `b`, and declare no scoring
profile. Searchable text fields use the `en.microsoft` analyzer, except the token copies below.

`documents` and `projects` each add one custom analyzer, `filename`: a pattern tokenizer splitting
on `[^A-Za-z0-9]+` plus a lowercase filter. It analyzes the non-retrievable `projects` and `documents` token copies below. These copies keep words like `mine` that `en.microsoft` drops at index and query time, so `keywords=mine` matches
`2019-mine-plan.pdf`, "Red Mountain Mine" and a description that says "mine".

`chunks` defines no analyzer. Its copy, `contentTokens`, uses the built-in `standard.lucene` analyzer, which keeps stop words such as `mine`, so the `analyzers` list of the index stays empty. The data source `demi-chunks-ds` fills it with `c.content AS contentTokens`.

| Index | Token copy | Copy of | Analyzer |
|---|---|---|---|
| `projects` | `nameTokens` | `name` | `filename` |
| `projects` | `descriptionTokens` | `description` | `filename` |
| `documents` | `fileNameTokens` | `documentFileName` | `filename` |
| `documents` | `displayNameTokens` | `displayName` | `filename` |
| `documents` | `descriptionTokens` | `description` | `filename` |
| `chunks` | `contentTokens` | `content` | `standard.lucene` |

`projects` also holds `tagsTokens`, a copy of `tags` under the `filename` analyzer. Project and document highlights read the token copies too. A word matched only in a copy is marked in the field's own text.

`chunks` searches and highlights `contentTokens` only when the query holds a stop word. See [[Search-Query-Construction]].

Only `chunks` declares a semantic configuration, named `<index>-semantic` so a renamed index cannot point at one it lacks. `content` is `retrievable: true` because a semantic field must be searchable and retrievable.

`CHUNK_SELECT` alone keeps full chunk text out of responses. A request with no `select` returns every retrievable field, so the schema-drift degrade never empties a `select`.

## Searchable fields

| Index | Searchable fields | Notes |
|---|---|---|
| `projects` | `name`, `displayName`, `description`, `proponent`, `nameTokens`, `descriptionTokens`, `searchLabels`, `tags`, `tagsTokens` | `nameTokens`, `descriptionTokens`, `tagsTokens`, `searchLabels` and `tags` are `retrievable: false`; the three token fields use the `filename` analyzer. `searchLabels` joins the sector, status, region, type, phase and decision labels in the data source, so a label search needs no rebuild. `tags` holds former and alternate names set in DEMI |
| `documents` | `displayName`, `documentFileName`, `description`, `fileNameTokens`, `displayNameTokens`, `descriptionTokens` | The three token fields are `retrievable: false` and use the `filename` analyzer |
| `documents` sort key | `displayNameSort` | not searchable, `sortable: true`. Zero-padded copy of `displayName` (`src/helpers/natural-sort.js`); `sortBy=displayName` redirects to it (`SORT_KEYS`), because `$orderby` on a string is codepoint order and puts "Item 10" ahead of "Item 2" |
| `chunks` | `content`, `contentTokens` | fourteen fields in total; every field is `sortable: false`. `contentTokens` is `retrievable: false` and uses `standard.lucene`. A chunk query searches it only when a term is on the analyzer stop list |

Every name in a `searchFields` or `select` list must exist in the index. A stray one is a 400 on
every query, not a missing field on one row.

### Field metadata comes from the committed index definitions

`filterable`, `sortable` and the Edm type are read out of `azure/search/indexes/*.json` at require
time, so no hand-written copy can drift. The index PUT must land before or just after the app deploy, or the app emits `$orderby` on a field the service lacks. The deploy package must include `azure/search/indexes`, which `scripts/package-api.py` excludes
unless re-included.

### Schema drift

No deploy workflow applies an index definition, so a release can meet a live index narrower than its `select`. Every query then fails and search returns 502 `SEARCH_SCHEMA_DRIFT`. Widen and reindex before the release.

`runSearch` drops a missing field once, logs an error and sets `meta[0].degraded`. It never drops `read`, `isPublished` or `vis`, which answer 502. `/health/search-schema` probes the live service with the selects and orders the app emits, and CI gates on its status alone. It needs no extra role, so the prod deploy job runs it before swapping code.

The route is anonymous and APIM has no per-caller throttle, so a posted override is bounded to 64 entries of 64 characters and 20 probes. An unbounded 1 MB body measured 6,254 sequential calls. An override's `sortable` flags become no order, since the type gate rejects `centroid`.

A queue job (`src/jobs/search-definitions.js`) applies definitions, because a chunks rebuild takes hours and Flex HTTP cuts off at about 230 s. It needs Search Service Contributor at service scope, held only in a grant window.

A worker killed mid-run leaves `running` on its row, which stops blocking applies 35 minutes after its start. `docs/runbook-search-outage.md` holds the break-glass devbox recipe.

### Type gates, not filterable and sortable flags

The field's Edm type (`TERM_TYPES`, `ORDER_TYPES`) decides whether a key can be filtered or sorted on, never its `filterable`/`sortable` flag. `projects.centroid` is flagged both ways and still a 400. OData reaches a geography only through
`geo.distance(...)`. `ORDER_TYPES` is one type wider: `Edm.DateTimeOffset` has no `eq` case but
sorts, and `documents.datePosted` is eagle-public's default document sort.

### Cosmos and index field names differ

The indexer's SELECT aliases stored columns (`c.projectState AS status`, `c.eagleId AS
legacyEagleId`, `c.projectType AS type`), so an AI Search hit and a Cosmos row carry different names
for the same value. Reading index names on the Cosmos branch leaves `p.status` undefined, so every project reads Active.

The index has no column for `address`, `eaCertificate` or `assessments`, so only the Cosmos branch
returns `location`, `eaCertificate` and `assessments`. The `documents` index has no `s3Key`, so a missing `documentFileName` falls back to `document.pdf`. The redaction catalog for `projects` hits is keyed on index field names, and `dialsForIndex` restates stored dial keys as index keys, or a dial has no effect on the renamed fields.

### searchVis on documents

`documents.searchVis` is `Edm.Int32` and filterable only. A native `GET /documents` with `q` filters `searchVis ge <caller level>`, so a keyword cannot count a row whose searched field the caller may not see.

Value: the highest level from 4 to 0 at which all three dials (`displayName`, `documentFileName`,
`description`) allow the row, else -1. A dial allows a level when it is absent or an integer at
or above it. A non-integer dial allows nothing, which keeps one odd value from stopping `documents-indexer` (`maxFailedItems: 0`).

The data source `SELECT` in `azure/search/datasources/demi-documents-ds.json` computes it as nested
ternaries. Nothing writes it to Cosmos; a dial change bumps `_ts`, so the next `PT5M` pass carries it.

Filter and sort fields in `documents` carry no dial. Cosmos re-checks their dials only on the returned page, which is safe only while no route writes document field dials.

### Proponent filter

The `projects` index carries two proponent columns. `proponent` is the name the list renders and sorts on, aliased from Cosmos `proponentName`. `proponentId` is the Organization ObjectId, filterable but not sortable.

`and[proponent]=<ObjectId>` maps onto `proponentId` (`ALIASES.Project` in `src/search/eagle-query.js`), and a bare sort on `proponent` uses the name column. `pcp` filters the Cosmos-served `ProjectNotification` dataset, not the `projects` index.

### What DEMI's indexes cannot express

`UNMAPPED_KEYS` in `src/search/eagle-query.js` is empty. A filter key that names no field, or an unfilterable one, is dropped and reported under `meta.dropped`: [[Search-Query-Construction]].

### dateUpdated and documentUrl

`projects` carries `dateUpdated` (`Edm.DateTimeOffset`, filterable, sortable, retrievable), the
"Last updated" column and default project sort. `activities` carries `documentUrl` (`Edm.String`,
filterable only), the "has an attachment" filter.

### The Updates fields on activities

`activities` carries `shortHeadline` and `summary` (`Edm.String`, searchable, English analyzer), and the filterable `status` (`Edm.String`) and `publishDate` (`Edm.DateTimeOffset`) for the publish gate. A keyword search matches `headline`, `shortHeadline`, `summary`, `content` and `notificationName`.

The gate filter is `status eq null or (status eq 'published' and publishDate le <now>)`. The service answers an unknown field with a 400, so the index and data source PUTs land before the app deploy.

The indexer resets after them, because a row pushed between the PUTs has `status` null and no searchable `summary`. Rollout order: `azure/search/README.md`.

### Project type spellings

DEMI stores Track's `type_name` for a Track-backed project and Eagle's `type` for an Eagle-only one, while eagle-public's option list is Eagle's. Three spellings differ (`PROJECT_TYPE_SPELLINGS` in `src/helpers/spellings.js`).

A filter matches both, because both are stored. `GET /search` (`VALUE_ALIASES` in
`src/search/eagle-query.js`), native `GET /projects` and `GET /counts?kind=projects` share the one table. An unlisted value is matched as sent.

### Project sub-type and the sector fallback

`projects` carries `projectSubType` (`Edm.String`, filterable, sortable, facetable, retrievable), taken by the merge from Track's `sub_type_name`, and
`legislationYear` (`Edm.Int32`, filterable, retrievable), Eagle's `legislationYear`. A Project row's displayed `sector` is Eagle's sector, else the sub-type
in eagle-admin's `PROJECT_SUBTYPES` names (`normalizeSubType` in `src/search/sub-type.js`), else
`Other`. Three Track names differ:

| Track name | 2002 Act or earlier | Otherwise |
|---|---|---|
| `Transmission Lines` | `Electric Transmission Lines` | `Electric Transmission Lines` |
| `Solid Waste Management Facilities` | `Local Government Solid Waste Management Facilities` | `Solid Waste Management` |
| `Marine Port Projects` | `Marine Port Facilities` | `Marine Port Projects` |

Of Track's 28 names, 26 are on eagle-admin's 2018 list and 24 on its 2002 list. Oil Refineries has no 2002 entry and passes through unchanged.

The year comes from `legislationYear`. The bare Cosmos list also reads the `legislation` label when the year is missing; the index has no such column, so a search uses the 2018 name for that row. No year reads as 2018.

The sub-type fills in only when the stored row has no `sector`. A `sector` a dial withholds shows as `Other`, never as the sub-type.

`and[sector]=X` also matches a no-sector row whose sub-type shows as X (`sectorFallbackTerm` in `src/search/eagle-query.js`). `sortBy=sector` orders on the index `sector` column only.

## Cosmos-served datasets

`GET /search` also answers six datasets from Cosmos NoSQL, with no index behind them. Redaction is the same as on indexed datasets (`redactAllForAccess`); paging, filtering and sorting are Cosmos SQL, so the Edm type gates, analyzers and `UNMAPPED_KEYS` do not apply.

| Dataset | Container | Partition key | Params |
|---|---|---|---|
| `List` | `lists` (`kind: 'List'`) | `/kind` | no filter; caller pages the whole set and resolves ids client-side |
| `Organization` | `lists` (`kind: 'Organization'`) | `/kind` | `companyType` |
| `CommentPeriod` | `commentPeriods` | `/projectId` | `_id`; `and[project]=<Eagle project id>` (translated to the DEMI id), paged and sorted within that project; or, with no project, every period the caller may see, filtered by `keywords`/`q` (substring of the period label, or of its project's name), `and[status]=open\|upcoming\|closed` and `sortBy=dateStarted\|dateCompleted\|dateAdded` (`+`/`-`, default `-dateStarted`). Deleted periods and rows with an unreadable parent are withheld. `and[status]=open` with no `sortBy`, keywords or `pageNum` answers the capped home-rail read (soonest to close first, plus `closedCount`) |
| `Comment` | `comments` | `/periodId` | `_id`, or `and[period]=<id>` — required; a bare list with neither is refused, not answered empty |
| `RecentActivity` | `updates` | `/id` | `top=true` (home strip: at most 4 rows, pinned first, no paging), or `and[project]=<Eagle project id>` plus `keywords`/`q`. Below staff level, drafts and not-yet-due Updates are withheld, as on the `activities` index ([[Eagle-Mirror-Reference]] § Updates) |
| `ProjectNotification` | `notifications` | `/id` | `_id`, or `and[type]`, `and[region]`, `and[pcp]`, `and[decision]` |

`List` and `Organization` share one container, told apart by `kind`; `List` has no eagle-api push, see [[Eagle-Mirror-Reference]] § Migration re-push rule. A `CommentPeriod` row's `project` and a
`RecentActivity` row's `projectId` carry the Eagle project id, resolved from the stored DEMI id
under the caller's own access. A `ProjectNotification` row's `proponent` is the Organization name when an id matches, else sent unchanged.

A request that carries a filter or a keyword is capped at 500 rows (`aiSearch.MAX_PAGE_ROWS`) and
refused with a 400 above it, as on the indexed datasets. The unscoped `CommentPeriod` list uses the
ceiling of every other Cosmos list read (`pageSizeFor`): 10 rows by default, a 400
above 100 unauthenticated, a clamp to 1000 authenticated. A `sortBy` key `CommentPeriod`
cannot use is named in `meta[0].dropped.sort`.

`and[status]=closed` treats a period completing at Pacific midnight as `open` for that whole Pacific day, as eagle-public renders it.

## See also

- [[Search-Query-Construction]] — what the query layer does with these fields
- [[Architecture]] — containers and the ACL model
- [[Environment-Reality-and-Operational-Gotchas]] — indexer and data source gotchas
- [[Bulk-Download-Operations]] — rolling `displayNameSort` out
- [[Chunk-Parent-Fields]] — parent fields on `chunks`
- [[Chunk-Parent-Field-Backfill]] — rollout
