# Search and retrieval

Azure AI Search Basic, canadacentral, keyless, private endpoint only: `demi-search-test` in test, `demi-search-prod` in prod. Estates: [[Environment-Reality-and-Operational-Gotchas]].

Retrieval is lexical BM25 over three indexes, with no vector fields and no embeddings. Azure's semantic ranker reorders the top 50 chunk hits and is not a second retrieval path. It cannot surface what the keyword query missed, and the measured `found@50` is identical with it on and off.

AI's only role is a final summarizer over results the lexical index already returned. Cosmos full-text search was ruled out: [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]].

## Pipeline

The summarizer is the fifth step and the only one that touches a model. Steps 1–4 do not:

| | Step | Function | AI? |
|---|---|---|---|
| 1 | tokenize, build the Lucene query | `ai-search.tokenize`, `ai-search.buildQuery` | no |
| 2 | BM25 + the OData ACL filter | `ai-search.runSearch`, `access-odata.filterFor` | no |
| 3 | top N chunk ids, ranked by BM25 score | `ai-search.searchChunks` | no |
| 4 | fetch those chunks' text from Cosmos | `repositories/chunks.getById` | no |
| 5 | LLM composes a short answer with `[n]` citations | `summarize` in `src/controllers/search/summary.js` | **yes** |

Step 4 point-reads from Cosmos as the second ACL gate. `content` is retrievable, so the `select` list in `searchChunks` keeps chunk text out of responses.

Without the model deployment, steps 1–4 still work and only the summary panel disappears. Design and limitations: [[ADR-006-AI-Summarization-over-BM25]].

## Why AI Search

Costed against the real corpus with the Azure retail pricing API in canadacentral, measured 2026-07-30.

| Option | Cost/mo | Fuzzy | Verdict |
|---|---|---|---|
| Cosmos DB full-text search | ~$9 | no — silent no-op | ruled out, [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]] |
| Azure AI Search Basic | ~$75–81 | yes, GA | chosen. Also gives highlighting, faceting and synonyms natively |
| Typesense Dedicated D8 | ~$700 | yes, GA | ruled out: its RAM-only index does not fit, [[ADR-001-Typesense-for-DFL-Search]] |

## Ranking

The `^0.5` down-weight sits on the fuzzy `~1` arm only. On the eval set it raised pooled recall@10 from 0.592 to 0.620, with recall@1 and MRR up and no hit turned into a miss (measured 2026-08-04).

Chunk search sends a plain-text `semanticQuery` beside the full Lucene `search`, because `queryType: 'semantic'` rejects Lucene syntax. Azure reranks only the top 50.

A Basic service allows 2 concurrent semantic requests. Beyond that, `semanticErrorHandling: 'partial'` serves BM25 order.

A 402 means the free monthly allowance is spent, and the app stops asking until the next UTC month. The `semanticStats` counters are per process.

## Chunk results

AI Search has no result collapsing or group-by, so app code groups chunk hits per document (`src/search/group-chunks.js`). The grouped row keeps the shape the eagle-public content-result card binds: `snippets[]`, `matchCount`, and `_id` holding the document id, so download links point at the document.

On a chunk row `milestone` is the label, not the list id, because the card binds it raw. `milestoneId` sits beside it.

eagle-public shows "Page N" and links `#page=N` only when a row or passage has `pageNumbered: true`. Otherwise it shows "Passage N" with no link ([[Extraction-Pipeline]]).

Paging and the window rules are in [[Deep-Search-Queries]].

## Availability check

The availability web test requests `availabilityUrl` (set in each `main.<env>.bicepparam`) and expects HTTP 200 with `searchResultsTotal` in the body. The URL must be a query only AI Search can answer, such as `dataset=Document` with keywords. A Cosmos-served URL stays green through an index outage.

## DEMI search is not EPIC.search

EAO's other search product, `EPIC.search`, is a vector and RAG stack that shares none of this implementation. The differences are in [[EPIC-Search-Business-Rules]].

## Detail pages

- [[Search-Index-Reference]] — indexes, indexers, data sources, api-versions, analyzers, field
  metadata and what the schema cannot express.
- [[Search-Query-Construction]] — how a request becomes a Lucene query and an OData filter, plus highlighting, deletes, paging and the search controller's decisions.
- [[Native-List-Reads]] — native list endpoints and mirror list reads.
- [[Deep-Search-Queries]] — chunk filters, passages and the chunk gates.
- [[Search-Measurements]] — the retrieval scorecard, the hypotheses tested and rejected, and the
  rules a probe has to follow.

## See also

- [[Architecture]] — containers, ACL model, deletion semantics
- [[BC-Gov-Azure-Landing-Zone]] — private endpoints, DNS and the policies that force them
- [[Extraction-Pipeline]] — how the indexed text is produced
- [[ADR-001-Typesense-for-DFL-Search]] — superseded, kept for why Typesense was chosen and dropped
