# Search index reference

The three Azure AI Search indexes DEMI queries. Definitions are committed under `azure/search/` and
applied by `src/scripts/apply-search-definitions.js`. The JSON in the tree is the authority on which
fields are searchable, retrievable and filterable — read it, not the live service. Overview:
[[Search-and-Retrieval]].

## Indexes, indexers and data sources

| Index | Indexer | Data source | Cosmos container |
|---|---|---|---|
| `chunks` | `chunks-indexer` | `demi-chunks-ds` | `chunks` |
| `documents` | `documents-indexer` | `demi-documents-ds` | `documents` |
| `projects` | `projects-indexer` | `demi-projects-ds` | `projects` |

Routes that read the `projects` index: `GET /search`, `GET /search/counts`, native `GET /projects`,
native `GET /counts?kind=projects` and `GET /suggest?kind=projects`. `GET /suggest` reads the same index as the native
list of each kind it serves; `kind=comment-periods` reads Cosmos, as its list does. Which routes read `documents` and `chunks`: [[Search-Query-Construction]] for `GET /search`, [[Native-List-Reads]] for native lists, [[Deep-Search-Queries]] for chunks.

Index names come from `SEARCH_INDEX`, `SEARCH_INDEX_DOCUMENTS` and `SEARCH_INDEX_PROJECTS` and
default to the names above. Each indexer runs on a `PT5M` schedule with `maxFailedItems: 0` and an
`_ts` high-water mark.

The data source's `SELECT` decides which Cosmos columns the indexer sees, so a field missing from it stays null with no error. The script `apply-search-definitions.js` never writes a data source and warns when the live one differs from the committed copy. Only `src/scripts/put-search-datasources.js` writes them.

No data source declares a `dataDeletionDetectionPolicy`, so deletes are application work — see
[[Search-Query-Construction]].

## Api-versions

| Object | Api-version |
|---|---|
| indexes, indexers, every query call | `2024-07-01` |
| data sources | `2024-05-01-preview` |

A data source carrying a user-assigned `identity` is rejected on `2024-07-01`, which is why
`put-search-datasources.js` pins its own version.

## Similarity, analyzers and semantic configuration

All three indexes use BM25 similarity with Azure's default `k1` and `b`, and declare no scoring
profile. Searchable text fields use the `en.microsoft` analyzer.

`documents` and `projects` each add one custom analyzer, `filename`: a pattern tokenizer splitting
on `[^A-Za-z0-9]+` plus a lowercase filter. On `documents` it analyzes `fileNameTokens`, a
non-retrievable copy of `documentFileName`; on `projects` it analyzes `nameTokens`, a
non-retrievable copy of `name`. These fields are what make `keywords=mine` match
`2019-mine-plan.pdf` and a project named "Red Mountain Mine" — `en.microsoft` strips stopword
terms like `mine` at both index and query time, so on its own it matches neither.

Only `chunks` declares a semantic configuration. Its name is derived as `<index>-semantic` rather
than hard-coded, so a renamed index cannot point at a configuration it does not declare. `content`
is `retrievable: true` because a field named in a semantic configuration must be both searchable and
retrievable.

## Searchable fields

| Index | Searchable fields | Notes |
|---|---|---|
| `projects` | `name`, `displayName`, `description`, `proponent`, `nameTokens` | `nameTokens` uses the `filename` analyzer and is `retrievable: false`; the rest `en.microsoft`. `proponentId` is filterable, not searchable — see Proponent filter below |
| `documents` | `displayName`, `documentFileName`, `description`, `fileNameTokens` | `fileNameTokens` uses the `filename` analyzer and is `retrievable: false` |
| `documents` sort key | `displayNameSort` | not searchable, `sortable: true`. Zero-padded copy of `displayName` (`src/helpers/natural-sort.js`); `sortBy=displayName` on `GET /api/documents` redirects to it (`SORT_KEYS` in `src/search/eagle-query.js`) because `$orderby` on a plain string field is codepoint order and puts "Item 10" ahead of "Item 2" |
| `chunks` | `content` | twelve fields in total; every field is `sortable: false` |

Every name in a `searchFields` or `select` list must exist in the index. A stray one is a 400 on
every query, not a missing field on one row.

### Field metadata comes from the committed index definitions

`filterable`, `sortable` and the Edm type are read out of `azure/search/indexes/*.json` at require
time, so no hand-written copy can drift. Two consequences follow.

- The index PUT must land before or just after the app deploy, or the app emits `$orderby` on a
  field the service lacks.
- The deploy package must include `azure/search/indexes`, which `scripts/package-api.py` excludes
  unless re-included.

### Type gates, not filterable and sortable flags

Whether a key can be filtered or sorted on is decided by the field's Edm type (`TERM_TYPES`,
`ORDER_TYPES`), never by its `filterable`/`sortable` flag. `projects.centroid` is both filterable
and sortable and is still a 400 either way, because OData reaches a geography only through
`geo.distance(...)`. `ORDER_TYPES` is one type wider: `Edm.DateTimeOffset` has no `eq` case but
sorts, and `documents.datePosted` is eagle-public's default document sort.

### Cosmos and index field names differ

The indexer's SELECT aliases stored columns (`c.projectState AS status`, `c.eagleId AS
legacyEagleId`, `c.projectType AS type`), so an AI Search hit and a row read straight out of Cosmos
carry different names for the same value. Reading index names on the Cosmos branch is worse than a
missing value. On a Cosmos row `p.status` is undefined, so a `|| 'Active'` default fires on every
row and the registry asserts every project is Active.

The index has no column for `address`, `eaCertificate` or `assessments`, so only the Cosmos branch
returns `location`, `eaCertificate` and `assessments`.

### searchVis on documents

`documents.searchVis` is `Edm.Int32`, filterable only: not retrievable, searchable, sortable or
facetable. A native `GET /documents` with `q` filters `searchVis ge <caller level>`, so a keyword
cannot count a row whose searched field the caller may not see.

Value: the highest level from 4 to 0 at which all three dials (`displayName`, `documentFileName`,
`description`) allow the row, else -1. A dial allows a level when it is absent, or is an integer at
or above that level. A dial that is not an integer allows nothing, so the row gets -1. The integer
guard keeps one odd value from stopping `documents-indexer`, which has `maxFailedItems: 0`.

The data source `SELECT` in `azure/search/datasources/demi-documents-ds.json` computes it as nested
ternaries `AS searchVis`. Nothing writes it to Cosmos; a dial change bumps `_ts`, so the next `PT5M`
indexer pass carries it. Once the indexer catches up, no row has `searchVis eq null`.

### Proponent filter

`projects` carries two proponent columns.

- `proponent` is the name the list renders and sorts on, aliased from Cosmos `proponentName`.
- `proponentId` is the Organization ObjectId, filterable but not sortable.

`and[proponent]=<ObjectId>` maps onto `proponentId` (`ALIASES.Project` in `src/search/eagle-query.js`). A bare sort on `proponent` falls back to the name column. `pcp` is a filter of the Cosmos-served `ProjectNotification` dataset, not a `projects` index field.

### Chunk parent fields

`chunks` repeats five fields of its parent document row, plus `parentFieldsVersion`; see [[Chunk-Parent-Fields]]. Rolling them into an environment: [[Chunk-Parent-Field-Backfill]].

### What DEMI's indexes cannot express

No wire key resolves to a real field in the wrong value space (`UNMAPPED_KEYS` in
`src/search/eagle-query.js` is empty). A filter key that names no field, or an unfilterable one, is
dropped and reported under `meta.dropped` — see [[Search-Query-Construction]].

### dateUpdated and documentUrl

`projects` carries `dateUpdated` (`Edm.DateTimeOffset`, filterable, sortable, retrievable), the
"Last updated" column and default project sort. `activities` carries `documentUrl` (`Edm.String`,
filterable, not searchable, not retrievable), the "has an attachment" filter. The row itself is read
back from Cosmos.

Both are widenings, so they need no rebuild. Each needs an index PUT, a data source PUT
(`demi-projects-ds`, `demi-updates-ds`) and an indexer reset: "Widening an index is three separate
writes" in `azure/search/README.md`.

### The Updates fields on activities

`activities` carries `shortHeadline` and `summary` (`Edm.String`, searchable with the English
analyzer, like `headline`), and `status` (`Edm.String`) and `publishDate` (`Edm.DateTimeOffset`),
both filterable, for the publish gate. A keyword search matches `headline`, `shortHeadline`,
`summary`, `content` and `notificationName`.

The gate filter is `status eq null or (status eq 'published' and publishDate le <now>)`. The app
names all four fields in `searchFields` and `$filter`, and the service answers an unknown field with
a 400, so the rollout order is fixed:

1. Deploy the infra bicep with the `updates` container index paths, and wait for the Cosmos index
   rebuild to finish.
2. PUT the `activities` index, PUT `demi-updates-ds`, then reset and run `activities-indexer`.
3. Deploy the DEMI app.
4. Run the `publishDate` backfill (`src/scripts/backfill-update-publish-date.js --live`), and
   repeat a dry run until it reports `undated=0`. Then set `updatesPublishDateFallback = false`
   and redeploy.
5. Deploy eagle-api (its migration, then `demi-repush`), then eagle-admin.

Step 2 resets the indexer because a row pushed between the two PUTs reaches the index with `status`
null. That row passes the gate in counts, and search cannot find its `summary`. The commands are in
`azure/search/README.md`.

### Project type spellings

DEMI stores Track's `type_name` for a Track-backed project and Eagle's `type` for an Eagle-only one,
while eagle-public's option list is Eagle's. Three spellings differ, listed in
`PROJECT_TYPE_SPELLINGS` in `src/helpers/spellings.js`; `spellingsOf` returns a value with its
other spelling.

A filter matches both spellings, because both are stored. `GET /search` (`VALUE_ALIASES` in
`src/search/eagle-query.js`) and the native `GET /projects` and `GET /counts?kind=projects`
(`projectsKind` in `src/controllers/nosql/project.js`) share the one table. An unlisted value is
matched as sent.

### Project sub-type and the sector fallback

`projects` carries `projectSubType` (`Edm.String`, filterable, sortable, facetable, retrievable, not
searchable), the stored `projectSubType` the merge takes from Track's `sub_type_name`, and
`legislationYear` (`Edm.Int32`, filterable, retrievable, not searchable, sortable or facetable),
Eagle's `legislationYear`. A Project row's displayed `sector` is Eagle's sector, else the sub-type
in eagle-admin's `PROJECT_SUBTYPES` names (`normalizeSubType` in `src/search/sub-type.js`), else
`Other`. Three Track names differ:

| Track name | 2002 Act or earlier | Otherwise |
|---|---|---|
| `Transmission Lines` | `Electric Transmission Lines` | `Electric Transmission Lines` |
| `Solid Waste Management Facilities` | `Local Government Solid Waste Management Facilities` | `Solid Waste Management` |
| `Marine Port Projects` | `Marine Port Facilities` | `Marine Port Projects` |

The year comes from `legislationYear` on both paths. The bare Cosmos list also reads the
`legislation` label (`2002 Environmental Assessment Act`) when the year is missing. The index has no
such column, so a keyword or filtered search uses the 2018 name for that row; no year reads as 2018.

The sub-type fills in only when the stored row has no `sector`. A `sector` a dial withholds from the
caller shows as `Other`, never as the sub-type.

The fallback changes the displayed value only. `and[sector]=X` and `sortBy=sector` read the index
`sector` column, so a filter on a sub-type does not match the rows that display it.

## Cosmos-served datasets

`GET /search` also answers six datasets straight out of Cosmos NoSQL, with no index, indexer or
data source behind them. Redaction is the same as on indexed datasets (`redactAllForAccess`);
paging, filtering and sorting are Cosmos SQL, so the Edm type gates, analyzers and `UNMAPPED_KEYS`
do not apply.

| Dataset | Container | Partition key | Params |
|---|---|---|---|
| `List` | `lists` (`kind: 'List'`) | `/kind` | no filter; caller pages the whole set and resolves ids client-side |
| `Organization` | `lists` (`kind: 'Organization'`) | `/kind` | `companyType` |
| `CommentPeriod` | `commentPeriods` | `/projectId` | `_id`; or `and[project]=<Eagle project id>` (translated to the DEMI project id first), paged and sorted within that project; or, with no project, every period this caller may see — `keywords`/`q` (substring match on the period label, or on its project's name for keywords of 2+ characters), `and[status]=open\|upcoming\|closed` (one value), `sortBy=dateStarted\|dateCompleted\|dateAdded` (`+`/`-`, default `-dateStarted`), paged across the whole filtered set. Deleted periods and rows whose parent project or notification the caller cannot see are withheld. `and[status]=open` with no `sortBy`, keywords or `pageNum` answers the capped home-rail read instead (soonest to close first, plus `closedCount`) |
| `Comment` | `comments` | `/periodId` | `_id`, or `and[period]=<id>` — required; a bare list with neither is refused, not answered empty |
| `RecentActivity` | `updates` | `/id` | `top=true` (the home strip: at most 4 rows, pinned first, no paging), or `and[project]=<Eagle project id>` plus `keywords`/`q`. Below staff level, drafts and not-yet-due Updates are withheld here and on the `activities` index; see [[Eagle-Mirror-Reference]] § Updates |
| `ProjectNotification` | `notifications` | `/id` | `_id`, or `and[type]`, `and[region]`, `and[pcp]`, `and[decision]` |

`List` and `Organization` share one container, told apart by `kind`; `List` has no eagle-api push —
see [[Eagle-Mirror-Reference]] § Migration re-push rule. A `CommentPeriod` row's `project` and a
`RecentActivity` row's `projectId` carry the Eagle project id, resolved from the stored DEMI id
under the caller's own access. A `ProjectNotification` row's `proponent` is resolved from an
Organization id to its name when one matches, and sent through unchanged otherwise.

A request that carries a filter or a keyword is capped at 500 rows (`aiSearch.MAX_PAGE_ROWS`) and
refused with a 400 above it, as on the indexed datasets. The unscoped `CommentPeriod` list uses the
ceiling of every other Cosmos list read (`pageSizeFor`): 10 rows when `pageSize` is absent, a 400
above 100 when unauthenticated, a clamp to 1000 when authenticated. A `sortBy` key `CommentPeriod`
cannot use is named in `meta[0].dropped.sort`.

`and[status]=closed` treats a period whose `dateCompleted` falls exactly at Pacific midnight
(`America/Vancouver`) as `open` for that whole Pacific day, as eagle-public renders it.

## See also

- [[Search-Query-Construction]] — what the query layer does with these fields
- [[Architecture]] — containers and the ACL model
- [[Environment-Reality-and-Operational-Gotchas]] — indexer and data source gotchas in the estates
- [[Bulk-Download-Operations]] — rolling `displayNameSort` into an environment
- [[Chunk-Parent-Field-Backfill]] — rolling the chunk parent fields into an environment
