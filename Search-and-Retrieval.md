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
| 5 | LLM composes a short answer with `[n]` citations | `controllers/search.summarize` | **yes** |

Step 4 point-reads from Cosmos as the second ACL gate. `content` is retrievable, so the `select` list in `searchChunks` keeps chunk text out of responses.

Without the model deployment, steps 1–4 still work and only the summary panel disappears. Design and limitations: [[ADR-006-AI-Summarization-over-BM25]].

## Why AI Search

Costed against the real corpus with the Azure retail pricing API in canadacentral, measured 2026-07-30.

| Option | Cost/mo | Fuzzy | Verdict |
|---|---|---|---|
| Cosmos DB full-text search | ~$9 | no — silent no-op | ruled out, [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]] |
| Azure AI Search Basic | ~$75–81 | yes, GA | chosen. Also gives highlighting, faceting and synonyms natively |
| Typesense Dedicated D8 | ~$700 | yes, GA | ruled out: its RAM-only index does not fit, [[ADR-001-Typesense-for-DFL-Search]] |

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
