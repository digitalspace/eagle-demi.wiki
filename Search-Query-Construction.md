# Search query construction

A search request becomes a Lucene query, an OData filter and a page of results in `src/controllers/search.js` (helpers in `src/controllers/search/`), `src/search/ai-search.js` and `src/search/eagle-query.js`. This page records the decisions those files point at.

Related pages: [[Search-Index-Reference]] (schema), [[Search-Measurements]] (evidence and semantic reranking), [[Native-List-Reads]] (native list endpoints), [[Deep-Search-Queries]] (keyword search inside documents).

## The Lucene query

`queryType: 'full'`, so `+ - * " ~ ( ) :` are all Lucene operators.

Each term becomes `(term OR term~1^0.5)`, and the per-term groups join with ` AND `. A `term*` prefix is added on the last term only, because the frontend searches on debounced keystrokes and results would otherwise thin out mid-typing.

The ` AND ` join is the whole query semantics: every term is mandatory, so BM25 ranks only chunks that contain all of them. The OR inside each group is not redundant, because a fuzzy term bypasses the query analyzer and matches only literal index text, while the plain term picks up `en.microsoft` stemming.

Four rules shape the result:

- `buildQuery` lowercases `AND`, `OR` and `NOT`. Lucene operators are case-sensitive and `tokenize` cannot strip an operator *word*, so `EAST TOBA AND MONIROSE` would build `… AND AND AND …` and 400. `en.microsoft` lowercases the index side, so a lowercased term still matches.
- `MIN_FUZZY_LENGTH` is 4. Shorter terms get no fuzzy variant. Without the floor, "the and of" returns OCR debris, because `the~1` matches a scanned "th".
- `MIN_PREFIX_LENGTH` is 2. A one-letter prefix overruns the service's term-expansion cap, which truncates without an error, so `k*` would answer from a subset of the vocabulary.
- `MAX_TERMS` is 16, and it protects recall rather than cost. Under a conjunction each extra term is a filter, so terms past the cap can only reduce recall.

`ANALYZER_STOPWORDS` in `src/search/stopwords.js` holds the 48 terms `en.microsoft` removes at query time. They get neither variant, because `~1` and `*` bypass the query analyzer and make the clause unsatisfiable on a term the index does not hold, which is fatal under a conjunction. The plain term stays: `content` analyzes it away harmlessly, and the `contentTokens` copy keeps it.

`searchChunks` checks the same list. When a query term is on it, `searchFields` and `highlight` are `content,contentTokens`. Every other query searches and highlights `content` alone, so its ids, totals and order do not depend on the copy.

Twenty of them were measured: regenerate those by searching `chunks` on `searchFields=content` with no fuzzy variant. A count of 0 means the analyzer removed the word. `searchChunks` adds `contentTokens` for these words, so it does not count 0. The other 28 are the standard English stop set, inferred because the Analyze API returns 403 for the app identity.

## The ACL filter

Reads compose `filterFor(access, partitionField)` from `src/helpers/access-odata.js`: projects scope on `id`, everything else on `projectId`. A null or empty filter is unrestricted. OData has no `false` literal, so "matches nothing" is an `empty` flag and the caller issues no request.

## The project dial exclusion

A project row can carry its own dial (`vis`) that hides one field below a level ([[Attribute-Level-Access]]). The projects index cannot apply that dial per row, so the legacy `/api/search` project paths leave out every project whose dial hides a column the request reads. A column counts as read when the request filters, sorts or searches by keyword on it.

`buildFilter` and `buildOrderBy` return the index columns each clause reads as `fields`. A filtered list with no keyword and no `sortBy` sorts on the default `name asc`, so it reads `name`.

`dialExclusion(access, indexFields, searchedColumns)` in `src/search/project-dials.js` maps those columns to stored fields through `storedFieldsOf` and returns a `not search.in(id, ...)` clause, or null. `withoutDialHidden` in `src/controllers/search/project-fields.js` adds it to the filter with `and`.

`listDialHiddenIds(access, storedFields)` in `src/repositories/projects.js` reads the hidden ids from Cosmos, at most `DIAL_HIDDEN_MAX_IDS` (500). Over the cap, or when Cosmos cuts the read short, it throws `DIAL_HIDDEN_OVER_CAP`, because a partial list would let the rest through. The read runs only when the request has columns to check, and a caller at or above the dial level has no hidden ids.

| Read | Columns checked | Over the cap |
|---|---|---|
| `dataset=Project` | filter and sort columns, plus `PROJECT_SEARCH_FIELDS` with a keyword | 502 |
| `dataset=Document`, project-name leg | `LEG_TWO_SEARCH_FIELDS` with a keyword | 502 |
| Home feed project decisions | `decisionDate` filter and sort columns | 200 without project decisions; error logged |
| `/search/counts` Project badge | `PROJECT_SEARCH_FIELDS` with a keyword | `null`, listed in `meta[0].unavailable` |
| `/search/counts` Document badge | leg two, as above | `null`, listed in `meta[0].unavailable` |

## Highlighting

`retrievable: false` does not disable highlighting: `@search.highlights` returns marked fragments with no chunk text. A probe that needs chunk text must read Cosmos.

Project and document cards use the same mechanism, not a browser-side regex, which marks words the index never hit and misses stemmed ones (`en.microsoft` matches `flooding` for `flood`). The client path remains only where no analyzer can be asked, such as the Cosmos project-list read. Markup is dropped where the frontend substitutes its own text, such as a rebuilt document title, because it would claim a match that did not happen.

Fragments come from untrusted PDF text that the frontend renders as HTML. DEMI asks AI Search to wrap matches in U+0001 and U+0002, escapes the whole fragment, then swaps the sentinels for `<mark>` tags.

A fragment cut can drop the sentinel at either edge. Text before a leading closer is marked, and an opener marks to the next sentinel or the end, so a match at the first or last word is marked. Fragments are balanced one by one before they join.

A word that `en.microsoft` drops, such as `mine`, matches only in a token copy ([[Search-Index-Reference]] "Similarity, analyzers and semantic configuration"). Project and document searches ask for highlights on the token copies too. When a field has no fragment of its own, the words marked in its `<field>Tokens` copy are marked in the field's own text, so no copy text reaches the response.

Chunk passages build the snippet from `content` fragments. A hit with no `content` fragment, a match through a stop word alone, takes its `contentTokens` fragments instead, because the copy has no stemmer and marks every stop word.

## Document search fans out through projects

A Cosmos document row carries no `projectName` and an indexer reads one container, so the `documents` index cannot hold it. Dropping it would cost 77% of hits for "Ajax", 66% for "pipeline", 61% for "Coastal GasLink" and 27% for "Site C" (measured 2026-08-04).

`searchDocuments` recovers it with a second leg through the `projects` index. The leg reads every project id that matches on `LEG_TWO_SEARCH_FIELDS`, 250 per request in `id` order, up to `MAX_SKIP` (100000). It then lists the documents of those projects under the caller's own document ACL, so the total does not shrink when many projects match by name.

The two legs must be disjoint, which makes stateless paging possible. Leg two carries `not search.ismatch(<leg one's own query>, …)`, so the union is leg one followed by leg two and `skip - direct.count` is exact.

The excluded query must match leg one's byte for byte, or pages overlap and drop rows. Overlapping legs leave 53 of 250 matching documents unreachable for `keywords=pattullo` at `pageSize=10`. Leg two's documents matched on their project's name, so they carry no `@search.highlights`.

## Deletes

The `_ts` high-water mark cannot see deletes and no data source declares a deletion detection policy. A hard-deleted row stays searchable until the app deletes it from the index with `aiSearch.deleteFromIndex`.

That call runs for a document only on a sysadmin purge (`DELETE /documents/:id?purge=true`, handled by `deleteDocument`) and in the seed's `--reconcile`. The sysadmin purge goes through `purgeDocument`, and `deleteChunksForDocument` removes the chunk text in the same step. `--reconcile` does the same for a surplus document the feed no longer lists. A moved document's old row is removed with `repos.documents.deleteById` instead, because its chunks and index entry now belong to its new row.

A plain `DELETE /documents/:id` removes nothing from the index. It flags the row `isDeleted` and caps its `read[]` at staff, and document lists leave flagged rows out (`NOT_DELETED_DOCUMENT`).

A re-ingest removes the document's surplus chunk ids from the index with `deleteChunksByIds` before it deletes them from Cosmos. `purge-extraction.js` clears a document's chunks from the index first, then from Cosmos.

`npm run db:purge-index-only-chunks` is the hand-run sweep for index rows that have no Cosmos chunk. It is a dry run unless `--live --max-delete N`, and it never writes to Cosmos.

No path deletes a project from the index. Deleting from the index is a write, so the app identity needs Search Index Data Contributor, not Reader.

`DELETE /projects/:id` keeps the row and removes nothing from the index. The visibility cascade caps the index row's `read[]` at staff, which takes the project out of public lists and search. The seed's `--reconcile` retires a project that Eagle deleted or dropped from its list the same way: it flags the row `isDeleted` and caps its `read[]` at staff.

`deleteChunksForDocument` pages, because a search returns at most 1000 keys and a document can hold more chunks. It loops until the count is exhausted, capped at 25 rounds. A delete is not read-your-write, so the remaining count can lag; a total that stops falling ends the loop.

## Search controller decisions

### Project id spaces

Three id spaces meet on a search row, and none derives from another:

- `_id` is the Eagle ObjectId. eagle-public routes and eagle-api's `/api/project/{id}` accept only that.
- `id` and `projectId` are the DEMI project id and Cosmos partition key.
- `trackProjectId` is the Track master id. It is null, never the DEMI id, for an Eagle-only project, which the merge writes under an `eagle-<ObjectId>` key.

Deriving one from another silently matches nothing rather than erroring.

### Unresolved project ids pass through as literals

`&project=` carries an Eagle ObjectId and the indexes hold DEMI ids, so the controller resolves it against projects and notifications before any filter is built. A notification wins, because its documents are partitioned under its own id and a Track project row can carry that id in `eagleId` (from `epic_guid`). 

An ObjectId with neither row passes through as a literal partition id. A literal that matches nothing is safe, while dropping the key would widen to the whole corpus.

### Why the fuzzy parameter is ignored

`fuzzy` is forced on, because eagle-public sends `fuzzy=false` on every search while eagle-search fuzzed anyway. The fuzzy arm cannot outrank the exact one, and the parameter stays accepted so saved URLs do not 400.

### Page size clamping

`pageSize` is clamped with `parsedPageSize >= 1 ? parsedPageSize : 10`, so `abc` (NaN), `0` and `-1` all land on the default of 10. Unclamped, `pageSize=abc` returns the entire visible corpus and `pageSize=-5&pageNum=3` reaches the service as `{top: -5, skip: -15}`.

A `Math.min(…, 5000)` caps unindexed Cosmos reads, and indexed reads hit the lower `MAX_PAGE_ROWS` guard first.

### Why large pages are refused, not truncated

Above `MAX_PAGE_ROWS` (500, eagle-public's `MAX_SHOW_ALL_ITEMS`) the only alternatives are a 400 or twenty round trips per keystroke against a 1-SU service.

`runSearch` sends `$skip`, clamped at `MAX_SKIP` (100,000), and fills a page from consecutive `SERVICE_MAX_TOP` (250) requests. At the ceiling a page comes back short instead of repeating rows. The controller computes `skip = pageNum * pageSize` in the caller's row unit.

The guard fires on keyword, criteria or `dataset=Document` searches. The keyword test is load-bearing: `storage.service.ts` and `projects.component.ts` call `getAllFull(1, 1000000)` with neither, take the Cosmos list path and never reach the guard. Those calls send `sortBy=&sortBy=`, and an empty `sortBy` is not a sort, so the read stays on Cosmos under the 5000 `pageSize` cap.

### Totals are measured, never the page length

`searchResultsTotal` is emitted only where a total was measured: absent means "not measured", while `0` is a claim about the index. A page-length fallback would report 500 for `pageSize=500` at any registry size and collapse eagle-public's pager to one page.

### The dropped-keys report

`meta.dropped` is omitted when nothing was dropped and otherwise carries both `.filter` and `.sort`. A dropped filter widens the result set and a dropped sort leaves an arbitrary order, so flattening the two would say neither. Without the report, a discarded filter answers 200 with a plausible full-corpus page.

### Project reads split between Cosmos and the index

A bare project list is a read, not a search, so it stays on Cosmos in the repository's own order. Keywords or criteria go to AI Search. Both branches serve every row the caller's `read[]` ACL admits, whatever system the row came from.

### Every document read goes to the index

On `GET /search`, every `dataset=Document` read pages in the index, filtered or bare. So `project` is not criteria, and `hasCriteria` tests the Project dataset only. Native `GET /documents` chooses its own store: [[Native-List-Reads]].

### Update-form images are filtered out by default

An image uploaded through an Update's gallery or featured-image field is a Document with `documentSource: 'UPDATE'` and shows on its Update only. `buildFilter` adds `documentSource ne 'UPDATE'` to every `dataset=Document` query, unless the caller's own filter names `documentSource`. The clause is `ne`, not `eq 'PROJECT'`, because `null ne 'UPDATE'` is true in Azure AI Search, so legacy rows with `''` or no `documentSource` are unaffected.

### Update rows resolve once per page

`updateProjects` resolves projects, periods, notifications and documents with one query per kind per page, because a page can hold 1000 rows. A project the caller cannot read gives `project: null`, as eagle-api does and eagle-public's News model expects. An unreadable document drops out, so no public page links a 404 download.

### Deep Search rules

`dataset=DocumentChunk` filters the four List facets on the chunk row, with a documents-index fallback. It pages in a window of chunks, gates each chunk on its parent document and reports `meta[0].degraded`. [[Deep-Search-Queries]] covers all of it, plus the summary endpoint's gates.

### A failed search is never an empty one

Every branch answers 502 on failure rather than 200 with `[]`. A 200 asserts "0 results" as a fact about the index, and the analytics table records it as a zero-result search.

The body carries `code`. `SEARCH_SCHEMA_DRIFT` means the live index lacks a field the app selects. The body's `field` and `/health/search-schema` name it. Widening the index fixes it.

The code `SEARCH_UPSTREAM` means the service did not answer: a role, a timeout or a Cosmos fault. The `traceId` is the request id on every log line of that request.

No branch falls back to another source, except the `RecentActivity` and `ProjectNotification` keyword reads. An empty index setting, or one naming a missing index, serves the Cosmos CONTAINS read and logs one warning per dataset per process. Falling through to a keywordless Cosmos read would let one `and[centroid]=x` from any anonymous caller turn a keyword search into an arbitrary page of the corpus.

### `and[nameContains]` matches a fragment of the name

`and[nameContains]` renders as `search.ismatch(..., 'full', 'any')` against `name` on `dataset=Project` or `displayName` on `dataset=Document`. It is a substring filter, unlike the exact match of `and[name]` and `and[displayName]`. Any other dataset, or a value over 200 characters, is a 400.

The value splits into words on whitespace and punctuation, so `Kitimat LNG, Phase 2` is four words. The apostrophe stays inside a word, so `dam's` does not split. A value with no letters or digits adds no filter.

Each word of two or more characters matches as a prefix, so that example asks for `Kitimat*`, `LNG*`, `Phase*` and `2`, and every word has to match. A word the query analyzer drops as a stopword matches whole, because a starred stopword demands a literal the index lacks and would zero the match.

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

`meta[0].degraded` names a leg answered from the Cosmos container count instead of the index. That is a different question (`CONTAINS`, not BM25), so the caller is told. `RecentActivity` falls back this way when its index is unset or missing, while `ProjectNotification` answers `null`.

`CommentPeriod` is Cosmos-only: its count is `commentPeriodsRepo.countAll` under the caller's access and `keywords`, with no status filter. It is never `null`, since no index call can fail.

For a caller who is not privileged, the `CommentPeriod` list, its count and this badge leave out periods whose parent project or notification the caller cannot read. The list builds the caller's readable parent ids first and adds `ARRAY_CONTAINS(@parentIds, c.projectId)` to the query, so the page and the count use the same filter. Pages stay full and the count equals the rows. Privileged callers are not filtered. On the per-project read (`and[project]`) the one parent is checked first, and an unreadable parent answers no rows and a count of 0. `periodRows` still drops any row whose parent the caller cannot read.

`keywords` (or `q`) and `prefix` take the same defaults as `/search`, and `prefix=false` turns prefix matching off. The `datasets` parameter narrows which counts the response carries. All five are always computed, because a narrower request would split one cache entry into several.

Every `/search` filter parameter (`and[...]`, `dataset`, `pageSize`, `sortBy`, `pageNum`, `fuzzy`, `project`, `top`, `docIds`, `period`) is a 400, because a silently ignored filter would answer a wrong count. The allow-list is `keywords`, `q`, `prefix` and `datasets`.

Counts are cached 45 seconds, keyed on keywords, prefix and an access fingerprint (tier, level, roles, teams, project scope, compartment, credentials). Concurrent identical requests share one fan-out. The document count is `searchDocuments`'s two-leg total, equal to `searchResultsTotal` on `/search`.

### Unsupported parameters 400, inexpressible filter keys drop

A parameter this endpoint does not read is refused, because `page=2` for `pageNum=1` would answer 200 with page one. A filter key the index cannot express is dropped, logged and named in `meta.dropped`.

### Query parser shapes

`andParams` reads both wire shapes: the literal key `and[type]` from `querystring.parse` and a nested `req.query.and = {type: 'x'}`. Handling one shape drops every filter and returns the whole visible corpus.

### Default order and relevance

`search: '*'` has no stable order, so a keywordless page gets `DEFAULT_ORDER` plus an `id` tiebreak. Without it page 2 repeats and omits rows from page 1. A keyword search gets `search.score() desc, id asc`, which makes relevance explicit so it can be paged.

`chunks` gets no `$orderby`. Every field in it is `sortable: false`, and `$orderby` would override semantic reranking on the one index that has it.
