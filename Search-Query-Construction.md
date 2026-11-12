# Search query construction

A search request becomes a Lucene query, an OData filter and a page of results in `src/controllers/search.js`, `src/search/ai-search.js` and `src/search/eagle-query.js`. This page records the decisions those files point at.

Related pages:

- Index schema: [[Search-Index-Reference]]
- Evidence behind the retrieval choices, and semantic reranking: [[Search-Measurements]]
- Native list endpoints: [[Native-List-Reads]]
- Keyword search inside documents: [[Deep-Search-Queries]]

## The Lucene query

`queryType: 'full'`, so `+ - * " ~ ( ) :` are all Lucene operators.

Each term becomes `(term OR term~1^0.5)`, and the per-term groups join with ` AND `. A `term*` prefix is added on the last term only, because the frontend searches on debounced keystrokes and results would otherwise thin out mid-typing.

The ` AND ` join is the whole query semantics. Every term is mandatory, so BM25 ranks only chunks that contain all of them.

The OR inside each group is not redundant. A fuzzy term bypasses the query analyzer and matches only literal index text; the plain term picks up `en.microsoft` stemming.

Three constants shape the result:

- `buildQuery` lowercases `AND`, `OR` and `NOT`. Lucene operators are case-sensitive and `tokenize` cannot strip an operator *word*, so `EAST TOBA AND MONIROSE` would build `… AND AND AND …` and 400. `en.microsoft` lowercases the index side, so a lowercased term still matches. Exposure is 2 of 72 labels, measured 2026-08-03.
- `MIN_FUZZY_LENGTH` is 4. Shorter terms get neither a fuzzy nor a prefix variant. Without the floor, "the and of" returns OCR debris, because `the~1` matches a scanned "th".
- `MAX_TERMS` is 16, and it protects recall rather than cost. Under a conjunction each extra term is a filter, so terms past the cap can only reduce recall.

`ANALYZER_STOPWORDS` holds the 20 terms at or above `MIN_FUZZY_LENGTH` that `en.microsoft` removes at query time. They get neither variant, because `~1` and `*` bypass the query analyzer and make the clause unsatisfiable on a term the index does not hold, which is fatal under a conjunction. The plain term stays and analyzes away harmlessly.

Regenerate the list with `searchChunks({keywords: word, fuzzy: false})`: a count of 0 means the analyzer removed the word. The Analyze API returns 403 for the app identity.

## The ACL filter

Reads compose `filterFor(access, partitionField)` from `src/helpers/access-odata.js`: projects scope on `id`, everything else on `projectId`. A null or empty filter is unrestricted. OData has no `false` literal, so "matches nothing" is an `empty` flag and the caller issues no request.

## The project dial exclusion

A project row can carry its own dial (`vis`) that hides one field below a level ([[Attribute-Level-Access]]). The projects index cannot apply that dial per row, so the legacy `/api/search` project paths leave out every project whose dial hides a column the request reads. A column counts as read when the request filters on it, sorts on it or searches it by keyword.

`buildFilter` and `buildOrderBy` return the index columns each clause reads as `fields`. A filtered list with no keyword and no `sortBy` sorts on the default `name asc`, so it counts as reading `name`.

`dialExclusion(access, indexFields, searchedColumns)` in `src/search/project-dials.js` maps those index columns to stored fields through `storedFieldsOf` and returns a `not search.in(id, ...)` clause, or null. `src/controllers/search.js` (`withoutDialHidden`) adds the clause to the filter with `and`.

`listDialHiddenIds(access, storedFields)` in `src/repositories/projects.js` reads the hidden ids from Cosmos. It answers at most `DIAL_HIDDEN_MAX_IDS` (500) ids. Over the cap, or when Cosmos cuts the read short, it throws with code `DIAL_HIDDEN_OVER_CAP`, because a partial list would let the rest through.

The read runs only when the request has columns to check, and a caller at or above the dial level has no hidden ids.

| Read | Columns checked | Over the cap |
|---|---|---|
| `dataset=Project` | filter and sort columns, plus `PROJECT_SEARCH_FIELDS` with a keyword | 502 |
| `dataset=Document`, project-name leg | `LEG_TWO_SEARCH_FIELDS` with a keyword | 502 |
| Home feed project decisions | `decisionDate` filter and sort columns | 200 without project decisions; error logged |
| `/search/counts` Project badge | `PROJECT_SEARCH_FIELDS` with a keyword | `null`, listed in `meta[0].unavailable` |
| `/search/counts` Document badge | leg two, as above | `null`, listed in `meta[0].unavailable` |

## Highlighting

`retrievable: false` does not disable highlighting: `@search.highlights` returns marked fragments with no chunk text. A probe that needs chunk text must read Cosmos.

Project and document cards use the same mechanism, not a browser-side regex, which marks words the index never hit and misses stemmed ones (`en.microsoft` matches `flooding` for `flood`). The client path remains only where no analyzer can be asked: the Cosmos project-list read and lists that never touch the search API.

Field-level markup is dropped wherever the frontend substitutes its own text, such as a rebuilt document title, because marking our own sentence claims a match that did not happen. A fragment can arrive with a closing sentinel whose opener was trimmed off, a stray `</mark>` in an `[innerHTML]` binding, so fragments are balanced individually before they join.

## Document search fans out through projects

A Cosmos document row carries no `projectName` and an indexer reads one container, so the `documents` index cannot hold it. Dropping it would cost 77% of hits for "Ajax" and 66% for "pipeline" (measured 2026-08-04).

`searchDocuments` recovers it with a second leg through the `projects` index, capped at `MAX_PROJECT_FANOUT` (25) ids and run under the caller's own document ACL.

The two legs must be disjoint, which makes stateless paging possible. Leg two carries `not search.ismatch(<leg one's own query>, …)`, so the union is leg one followed by leg two and `skip - direct.count` is exact.

The excluded query must match leg one's byte for byte (terms, fuzzy arm, trailing `*`, fields, `queryType: 'full'`), or the legs stop being complements and pages overlap and drop rows. Overlapping legs leave 53 of 250 matching documents unreachable for `keywords=pattullo` at `pageSize=10`.

Leg two's documents matched on their project's name, so they carry no `@search.highlights` and their cards render unmarked.

## Deletes

The `_ts` high-water mark cannot see deletes and no data source declares a deletion detection policy. A hard-deleted row stays searchable until the app deletes it from the index with `aiSearch.deleteFromIndex`: `deleteDocument` and the seed's `--reconcile` for a document, and `deleteChunksForDocument` for its chunk text. No path deletes a project from the index. Deleting from the index is a write, so the app identity needs Search Index Data Contributor, not Reader.

`DELETE /projects/:id` keeps the row, so it removes nothing from the index. The visibility cascade caps the index row's `read[]` at staff, which takes the project out of public lists and search. The seed's `--reconcile` retires a project that Eagle deleted or no longer lists the same way: it flags the row `isDeleted` and caps its `read[]` at staff, and the indexer carries the change.

`deleteChunksForDocument` pages, because a search returns at most 1000 keys and a document can hold more chunks. It loops until the reported count is exhausted, capped at 25 rounds. Deletes are not read-your-write, so re-seeing keys is expected; a total that stops falling ends the loop.

## Search controller decisions

### Project id spaces

Three id spaces meet on a search row, and none derives from another:

- `_id` is the Eagle ObjectId. eagle-public routes and eagle-api's `/api/project/{id}` accept only that.
- `id` and `projectId` are the DEMI project id and Cosmos partition key.
- `trackProjectId` is the Track master id. It is null, never the DEMI id, for an Eagle-only project, which the merge writes under an `eagle-<ObjectId>` key.

Deriving one from another silently matches nothing rather than erroring.

### Unresolved project ids pass through as literals

`&project=` carries an Eagle ObjectId and the indexes hold DEMI ids, so the controller resolves it before any filter is built. An ObjectId with no project row passes through unchanged, because the seed admits documents parented by a `ProjectNotification`, whose ObjectId-shaped `_id` is itself the partition key. A literal that matches nothing is safe; dropping the key would widen to the whole corpus.

### Why the fuzzy parameter is ignored

`fuzzy` is forced on, because eagle-public sends `fuzzy=false` on every search while eagle-search fuzzes anyway. The fuzzy arm cannot outrank the exact one, and the parameter stays accepted so saved URLs do not 400.

### Page size clamping

`pageSize` is clamped with `parsedPageSize >= 1 ? parsedPageSize : 10`, so `abc` (NaN), `0` and `-1` all land on the default of 10. A `Math.max(1, ... || 10)` form would turn `-1` into a one-row page. Unclamped, `pageSize=abc` returns the entire visible corpus and `pageSize=-5&pageNum=3` reaches the service as `{top: -5, skip: -15}`.

A second `Math.min(…, 5000)` caps unindexed Cosmos reads. Indexed reads hit the lower `MAX_PAGE_ROWS` guard first.

### Why large pages are refused, not truncated

Above `MAX_PAGE_ROWS` (500) the only alternatives are a 400 or twenty round trips per keystroke against a 1-SU service.

`runSearch` sends `$skip`, clamped at `MAX_SKIP` (100,000), and fills a page from consecutive `SERVICE_MAX_TOP` (250) requests. The controller computes `skip = pageNum * pageSize` in the caller's row unit.

The guard fires on keyword, criteria or `dataset=Document` searches. The keyword test is load-bearing: `storage.service.ts` and `projects.component.ts` call `getAllFull(1, 1000000)` with neither, take the Cosmos list path and never reach the guard.

### Totals are measured, never the page length

`searchResultsTotal` is emitted, in the envelope and the analytics event, only where a total was measured: absent means "not measured", while `0` is a claim about the index. A page-length fallback would make `pageSize=500` with no `pageNum` report 500 for any registry size and collapse eagle-public's pager to one page.

### The dropped-keys report

`meta.dropped` is omitted when nothing was dropped and otherwise carries both `.filter` and `.sort`. A dropped filter widened the result set, and a dropped sort left an arbitrary order the caller may believe is theirs, so flattening the two would say neither. Without the report, a discarded filter answers 200 with a plausible full-corpus page.

### Project reads split between Cosmos and the index

A bare project list is a read, not a search, so it stays on Cosmos in the repository's own order. Keywords or criteria go to AI Search. Both branches serve every row the caller's `read[]` ACL admits, whatever system the row came from.

### Every document read goes to the index

On `GET /search`, every `dataset=Document` read pages in the index, filtered or bare, with no Cosmos list branch. So `project` is not criteria, and `hasCriteria` tests the Project dataset only. Native `GET /documents` chooses its own store: [[Native-List-Reads]].

### Update-form images are filtered out by default

An image uploaded through an Update's gallery or featured-image field is a Document with `documentSource: 'UPDATE'`. It shows on its Update only, so `buildFilter` adds `documentSource ne 'UPDATE'` to every `dataset=Document` query, unless the caller's own filter names `documentSource`. A caller who asks for a source has said which ones they want.

The clause is `ne`, not `eq 'PROJECT'`, because `null ne 'UPDATE'` is true in Azure AI Search, so legacy rows with `''` or no `documentSource` are unaffected.

### Chunk filters answer on the chunk's own copy

`and[type]`, `and[milestone]`, `and[projectPhase]` and `and[documentAuthorType]` filter `dataset=DocumentChunk` on the chunk row, with a documents-index fallback: [[Deep-Search-Queries]].

### Deep Search can be degraded three ways

`meta[0].degraded` on `dataset=DocumentChunk` names what the page lacks: [[Deep-Search-Queries]].

### Chunk paging is a window

Chunk pages fetch and page in one window of chunks: [[Deep-Search-Queries]].

### The parent document is the chunk gate

A chunk is readable only when its parent document is: [[Deep-Search-Queries]].

### A failed search is never an empty one

Every branch answers 502 on failure rather than 200 with `[]`. A 200 asserts "0 results" as a fact about the index, and the analytics table records it as a zero-result search.

No branch falls back to another source. Falling through to a keywordless Cosmos read would let one `and[centroid]=x` from any anonymous caller turn a keyword search into an arbitrary page of the corpus.

### The summary endpoint's gates

`GET /api/search/summary` has three load-bearing gates: [[Deep-Search-Queries]].

### `and[nameContains]` matches a fragment of the name

`and[nameContains]` renders as `search.ismatch(..., 'full', 'any')` against `name` on `dataset=Project` or `displayName` on `dataset=Document`. It is a substring filter, unlike the `field eq value` exact match of `and[name]` and `and[displayName]`. Any other dataset, or a value over 200 characters, is a 400.

The value splits into words on whitespace and punctuation, so `Kitimat LNG, Phase 2` is four words and commas are not a list separator. The apostrophe stays inside a word, so `dam's` does not split. A value that is empty or holds no letters or digits adds no filter.

Each word of two or more characters matches as a prefix, so `Kitimat LNG, Phase 2` asks the index for `Kitimat*`, `LNG*`, `Phase*` and `2` in the name. Every word has to match.

A word the query analyzer drops as a stopword (`of`, `and`, `the` and the rest of the `en.microsoft` list) matches whole. A starred stopword demands a literal the index lacks and would zero the match.

`GET /search/counts` refuses `and[nameContains]` like every other `/search` filter.

### GET /search/counts answers one number per tab

`GET /search/counts?keywords=&prefix=&datasets=Project,Document,RecentActivity,ProjectNotification,CommentPeriod` gives eagle-public's search page a match count per tab in one request. It has the same guards as `/search` (`passiveAuthMiddleware` then `credentialsMiddleware`), and credentials load first because the counts are ACL-scoped.

The response is a one-element array:

```json
[{
  "counts": { "Project": 4, "Document": 206, "RecentActivity": 13, "ProjectNotification": null, "CommentPeriod": 9 },
  "meta": [{ "unavailable": ["ProjectNotification"], "degraded": [], "cached": false }]
}]
```

A count of `null` means unknown, never zero. A leg that fails answers `null` and names itself in `meta[0].unavailable`. The request still answers 200, so one dead tab does not take the other four with it.

`meta[0].degraded` names a leg answered from the Cosmos container count instead of the index. That is a different question (`CONTAINS`, not BM25), so the caller is told. `RecentActivity` falls back this way when its index is unset or missing. `ProjectNotification` has no fallback: unreachable means `null`.

`CommentPeriod` is Cosmos-only with no index leg: its count is `commentPeriodsRepo.countAll` under the caller's access and `keywords`, with no status filter. It is never `null`, since no index call can fail.

`keywords` (or `q`) and `prefix` take the same defaults as `/search`, and `prefix=false` turns prefix matching off. `datasets` narrows which counts the response carries.

All five are always computed, because a narrower request would split one cache entry into several that each pay full price.

The endpoint takes no filters, so every `/search` filter parameter (`and[...]`, `dataset`, `pageSize`, `sortBy`, `pageNum`, `fuzzy`, `project`, `top`, `docIds`, `period`) is a 400. A badge is one number for all record types, and a silently ignored filter would answer a wrong count. The allow-list is `keywords`, `q`, `prefix` and `datasets`.

Counts are cached 45 seconds, keyed on keywords, prefix and an access fingerprint (tier, level, roles, teams, project scope, compartment, credentials). The cache holds the promise, so concurrent identical requests share one fan-out. The document count reuses `searchDocuments`'s two-leg total, so it equals `searchResultsTotal` for the same query on `/search`.

### Unsupported parameters 400, inexpressible filter keys drop

A parameter this endpoint does not read is refused. `page=2` for `pageNum=1`, or an unparsed filter key, would otherwise answer 200 with page one or the whole corpus. A filter key the index cannot express is dropped, logged and named in `meta.dropped`.

### Query parser shapes

`andParams` reads both wire shapes: the literal key `and[type]` from `querystring.parse`, the dispatcher's query parser, and a nested `req.query.and = {type: 'x'}`. Handling one shape silently drops every filter and returns the whole visible corpus.

### Default order and relevance

`search: '*'` has no stable order, so a keywordless page gets `DEFAULT_ORDER` plus an `id` tiebreak. Without it page 2 repeats and omits rows from page 1, which reads as data loss.

A keyword search gets `search.score() desc, id asc`, which makes relevance explicit so it can be paged.

`chunks` gets no `$orderby`. Every field in it is `sortable: false`, so deep chunk pages are not stable, and `$orderby` would override semantic reranking on the one index that has it.
