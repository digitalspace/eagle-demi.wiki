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

Index names come from `SEARCH_INDEX`, `SEARCH_INDEX_DOCUMENTS` and `SEARCH_INDEX_PROJECTS` and
default to the names above. Each indexer runs on a `PT5M` schedule with `maxFailedItems: 0` and an
`_ts` high-water mark.

The data source's `SELECT` decides which Cosmos columns the indexer can see at all, so a field added
to an index but not to the live data source stays null with no error anywhere.
`apply-search-definitions.js` never writes a data source; it prints a warning when the live one
differs from the committed copy. Data sources are written by `src/scripts/put-search-datasources.js`.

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

`documents` and `projects` each add one custom analyzer, `filename` — a pattern tokenizer splitting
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
| `chunks` | `content` | seven fields in total; every field is `sortable: false` |

Every name in a `searchFields` or `select` list must exist in the index. A stray one is a 400 on
every query, not a missing field on one row.

### Field metadata comes from the committed index definitions

`filterable`, `sortable` and the Edm type are read out of `azure/search/indexes/*.json` at require
time, so a schema change cannot leave a hand-written copy behind. Two consequences: the index PUT
must land before (or immediately after) the app deploy, or the app emits `$orderby` on a field the
service does not have; and the deploy package must include `azure/search/indexes`, which
`scripts/package-api.py` excludes wholesale unless re-included.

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
missing value: `p.status` is undefined there, so a `|| 'Active'` default fires on every row and the
registry asserts every project is Active. `address` is the one column the index cannot emit at all,
so the Cosmos branch alone returns `location`.

### Proponent filter

`projects` carries two proponent columns: `proponent`, the NAME the list renders and sorts on
(aliased from Cosmos `proponentName`), and `proponentId`, the Organization ObjectId, filterable but
not sortable. `and[proponent]=<ObjectId>` maps onto `proponentId` (`ALIASES.Project` in
`src/search/eagle-query.js`); a bare sort on `proponent` falls back to the name column, since
`proponentId` cannot be sorted.

`pcp` is a `ProjectNotification` filter, not a `projects` index field, and that dataset is
Cosmos-served, not index-served — see below.

### What DEMI's indexes cannot express

No wire key today resolves to a real, wrong-value-space field the way `proponent` used to (the
gate for that case, `UNMAPPED_KEYS` in `src/search/eagle-query.js`, is empty). A filter key that
names no field, or an unfilterable one, is dropped and reported under `meta.dropped` rather than
sent to the service — see [[Search-Query-Construction]].

### Project type spellings

DEMI stores Track's `type_name` for a Track-backed project and Eagle's `type` for an Eagle-only one,
while eagle-public's option list is Eagle's. Three spellings differ. `VALUE_ALIASES` matches both
spellings rather than swapping one for the other, because both are stored: the index holds more
projects than the 382-record Track export accounts for, and the surplus are Eagle-only. An unlisted
value is matched as sent; Track can add a type without asking us.

## Cosmos-served datasets

`GET /search` also answers six datasets straight out of Cosmos NoSQL, with no index, indexer or
data source behind them. Redaction runs the same way as the indexed datasets
(`redactAllForAccess`), but paging, filtering and sorting are Cosmos SQL, not OData, and none of the
rules above (Edm type gates, analyzers, `UNMAPPED_KEYS`) apply to them.

| Dataset | Container | Partition key | Params |
|---|---|---|---|
| `List` | `lists` (`kind: 'List'`) | `/kind` | no filter; caller pages the whole set and resolves ids client-side |
| `Organization` | `lists` (`kind: 'Organization'`) | `/kind` | `companyType` |
| `CommentPeriod` | `commentPeriods` | `/projectId` | `_id`, or `and[project]=<Eagle project id>` (translated to the DEMI project id first) |
| `Comment` | `comments` | `/periodId` | `_id`, or `and[period]=<id>` — required; a bare list with neither is refused, not answered empty |
| `RecentActivity` | `updates` | `/id` | `top=true` (the home strip: at most 4 rows, pinned first, no paging), or `and[project]=<Eagle project id>` plus `keywords`/`q` |
| `ProjectNotification` | `notifications` | `/id` | `_id`, or `and[type]`, `and[region]`, `and[pcp]`, `and[decision]` |

`List` and `Organization` share one container, told apart by `kind`; `List` has no eagle-api push —
see [[Sync-Architecture]]. A `CommentPeriod` row's `project` field and a `RecentActivity` row's
`projectId` are the Eagle project id, resolved from the stored DEMI id under the caller's own
access, because eagle-public's models read the Eagle id. A `ProjectNotification` row's `proponent`
is resolved from an Organization id to its name when one matches; sent through unchanged otherwise.

Every dataset here is subject to the same `pageSize` ceiling as the indexed ones: a request that
carries a filter or a keyword is capped at 500 (`aiSearch.MAX_PAGE_ROWS`), refused with a 400 above
it rather than truncated.

## See also

- [[Search-Query-Construction]] — what the query layer does with these fields
- [[Architecture]] — containers and the ACL model
- [[Environment-Reality-and-Operational-Gotchas]] — indexer and data source gotchas in the estates
- [[Bulk-Download-Operations]] — rolling `displayNameSort` into an environment: index PUT, data
  source PUT, backfill, indexer catch-up
