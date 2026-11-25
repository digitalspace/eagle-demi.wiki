# Deep Search queries

Deep Search is keyword search inside documents. It runs on `dataset=DocumentChunk` of `GET /search` and on `GET /documents/passages`, and the `chunks` index answers it. This page owns how those queries filter, page, degrade and gate.

Routing and the rest of `GET /search`: [[Search-Query-Construction]]. Native list endpoints: [[Native-List-Reads]]. Index fields: [[Search-Index-Reference]].

## Native GET /documents/passages

The endpoint returns one row per chunk hit. Each row also carries the parent document's `documentName`, `documentType`, `milestone`, `milestoneId` and `datePosted`, as the caller may see them. A withheld or empty field is left out of the row.

`q` is required. `pageSize` defaults to 100 and takes at most 250 for a signed-in caller and at most 100 without a credential; a larger value answers 400. `count=true` and `page` work as on [[Native-List-Reads]], and `ids=` and `sort` are not accepted. Filters: `project`, `documentId` and the four id filters of `GET /documents`.

`fuzzy=true` matches words one edit away, as on [[Native-List-Reads]]. Any other `fuzzy` value is a 400 `fuzzy takes only true`. A second `fuzzy` is a 400 `parameter given more than once: fuzzy`.

`searchChunks` answers the query. The parent gate then drops chunks whose document the caller cannot read, with the count net of the drop (`src/search/chunk-query.js`, see "The parent document is the chunk gate").

A type, milestone, phase or author type filter the chunks index cannot answer for the scope is answered through the documents index, as on `/search` (see "Chunk filters answer on the chunk's own copy"). Here a comma inside a facet value is one literal value, not a separator.

- Within 249 matching documents, the rows and count are the same as on `/search`.
- Over 249, the documents index cannot scope the filter. Each passage is checked against its parent document, so a page can be shorter than `pageSize`, and `x-total-count` is an upper bound.

The over-cap check logs a warning that starts `[passages] facet filter checked on parent documents: the documents index could not scope it`.

## Chunk filters answer on the chunk's own copy

`and[type]`, `and[milestone]`, `and[projectPhase]` and `and[documentAuthorType]` filter `dataset=DocumentChunk` directly. `buildFilter` maps each wire key onto a field the `chunks` index already carries (`typeId`, `milestoneId`, `projectPhaseId`, `documentAuthorTypeId`; `DOCUMENT_FACETS` in `src/search/eagle-query.js`) and emits one clause, as for any other chunk filter. No document-index lookup runs first. Field reference and how the copy stays current: [[Chunk-Parent-Fields]].

Three cases are not answered on the chunk row, and all three take the same path out.

The first is a facet the live index does not carry. The app reads expressibility from the service, not from the `chunks.json` in the deployed package, which nothing on the deploy path applies.

Between an app release and the index PUT the two disagree. A clause on a missing field is a 400, which the route answers as a 502 over the whole tab.

- The answer is cached for ten minutes, so widening the index works without a restart.
- A probe that could not run is held for 30 seconds, because that is a hiccup and not a fact about the index.
- Only a field the probe vouched for is sent. An unreachable field is treated as inexpressible. Guessing it exists answers the whole tab as 502, while dropping it costs one filter the documents index usually answers.
- The probe asks one question per field, all at once, so one field's hiccup drops one filter, not all four.

The second is a column the live index carries but this request's rows do not all hold a value for yet. The schema probe answers only whether the column exists. A chunk that `backfill-chunk-parent-fields.js` has not reached holds `null` in all four parent columns. `typeId eq '<id>'` over it is a non-match, and the 200 reads as "this project has no documents of that type".

`liveChunkFacets` in `src/search/chunk-query.js` counts stale chunks under the caller's own ACL and project scope. It keeps all four facets off the chunk query together when the count is nonzero, because one facet answering zero poisons the whole conjunction. This is the common case during a backfill run.

The third is a document-only key: `datePostedStart`, `datePostedEnd`, `isFeatured`, `legislation` or `documentSource`. A chunk carries no copy of those.

All three are resolved through the documents index: ask which documents match, then scope the chunk query to their ids. That query runs under the documents index's own ACL.

A document-scoped credential compares `documentId` on chunks and `id` on documents. Reusing the chunk clause is a 400 naming a field the documents index lacks, which the route answers as a 502.

The id list is capped at 249, one service request's worth. Over the cap the facet is checked on each row's parent document, not applied to an arbitrary prefix of the matching documents. A document-only key has no parent column, so over the cap it stays in `meta[0].dropped.filter`.

Project-scoped, which is how eagle-public sends these, the set is a handful of documents and the filter applies in full. Corpus-wide, a date range does not.

The parent check reads the same on both routes, the envelope `GET /search?dataset=DocumentChunk` and native passages.

- The check covers `and[type]`, `and[milestone]`, `and[projectPhase]` and `and[documentAuthorType]`, or the native `typeId`, `milestoneId`, `projectPhaseId` and `documentAuthorTypeId`.
- A row stays only when its parent document, as the caller may read it, holds an asked value of each checked column.
- When the scope holds unstamped chunks, the live index carries every checked column and the probes answered, the chunk query adds `<column> in <values> or <column> eq null`. The index filters stamped chunks, and only unstamped ones need the check.
- When the live index lacks a checked column, or a probe or the stamp count could not answer, the chunk query has no such clause. The check then covers every match.
- A page can hold fewer rows than asked, and the total is an upper bound.
- `meta[0].dropped.filter` names only keys that neither index nor the parent check can answer. An empty facet value is no filter, and it is not named.

The envelope keeps `meta[0].degraded.reasons` (next section). Passages carries no `meta`, so it logs the warning in the first section and reports the bound in `x-total-count`.

## Deep Search can be degraded three ways

`meta[0].degraded` on `dataset=DocumentChunk` carries `missing` and up to three `reasons`, in any combination.

- `missing: [field]`: the live index could not answer a column the app selected, so the search layer dropped it and retried once. The page is narrower than asked for.
- `reasons: ['chunk-parent-fields-unstamped']`: the facet filter was checked on each row's parent document, not by the index. This request's scope is mid-backfill, and the documents-index recovery was over the 249-document cap, so the page is short. When the recovery lands under the cap, the documents index answers the filter in full and nothing is marked, which covers most requests because eagle-public sends them project-scoped.
- `reasons: ['chunk-parent-fields-unknown']`: the same parent check, for a question nobody could answer. A live-index probe that could not run, or a stale-chunk count the service could not give, keeps the facet off the chunk query as a positive count does. It clears when the service answers again, while the unstamped mark clears when the backfill finishes.
- `reasons: ['chunk-parent-fields-missing']`: the same parent check, because the live chunks index does not carry the column. This is a deploy before someone applies `azure/search/indexes/chunks.json`, and an operator clears it by applying that definition.

All three reasons are raised only when the documents-index recovery was over the cap, since only then is the page short. They can appear together, for example a probe that died while the count that did answer came back positive.

The mark covers the rows the caller asked for, not the corpus. The count behind it uses the same `filterFor` clause as the page, plus the request's project scope. A backfill in one project therefore does not banner another project's page.

The index-wide count is only a free short-circuit: it is a superset of any scope, so zero there is zero everywhere, and `null` marks nothing. Counts are cached per access-and-project scope for ten minutes, like the schema answer, in a map bounded at 32 scopes. A count of "cannot say" (the service failed, or the index has no stamp column) is held for 30 seconds.

Unknown is not zero in either direction. A per-scope count of `null` keeps the facet off the chunk query as a positive count does, but only a measured positive count raises `chunk-parent-fields-unstamped`. An unanswered count is not evidence the backfill is behind, so it reports `chunk-parent-fields-unknown`.

The reason carries no count. The route answers anonymous callers, and a backfill statistic is not something a caller can act on.

The app reads the state off the stamp, `parentFieldsVersion` below `CHUNK_PARENT_FIELDS_VERSION` or absent, never off the four values. A document with no List refs legitimately stamps four nulls, and prod has many, so a probe counting "all four null" would never reach zero.

A live index with the four fields but no stamp column answers "unknown" and leaves the page unmarked.

## Chunk paging is a window

Chunk rows are grouped by parent document, so a page of documents costs a window of chunks. The window is both the fetch and the paging unit, and `skip` and `top` must share it or consecutive pages leave gaps.

`SERVICE_MAX_TOP` caps the window, not `MAX_PAGE_ROWS`. This query runs on every debounced keystroke, and a larger window costs a second request. `pageSize` is a fetch knob for this dataset, not a row count.

The window is `pageSize` times `FANOUT` (10 chunks per document), up to that ceiling. The measured worst case is about 3 chunks per document, and too small a fanout silently returns fewer documents per page.

The window is the page: it is never sliced to `pageSize`. The caller advances `skip` by a whole window, so a sliced-off document would be reachable from no page.

A document whose passages cross a window edge shows on both pages, and `matchCount` counts only the passages in that window. A true per-document total would need a second aggregate query or a cursor.

## The parent document is the chunk gate

A chunk is a fragment of its document, so a caller who cannot read the document cannot read its text. The chunk's own `read[]` is an ingest-time snapshot. DEMI cascades a document's ACL onto chunks only on a publish transition, so a stale chunk ACL cannot leak text on its own.

`count` is net of what the page withheld and floored at the surviving chunk count, never at the row count, because one row can carry a dozen matches.

## The summary endpoint's gates

`GET /api/documents/passages/summary` and `GET /api/search/summary` run one handler on `authMiddleware`, not `passiveAuthMiddleware`. The passages route takes only `q` and `fuzzy`; any other parameter answers 400.

A `<mark>` fragment discloses a phrase, and a synthesised cross-chunk answer discloses substance. Three gates are load-bearing:

- the AI Search ACL filter
- `chunksRepo.getById` re-applying the ACL at the database
- the parent-document check the chunk search path also applies

The model is never called when retrieval returns nothing; that is the grounding guarantee.
