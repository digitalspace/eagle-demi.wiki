# ADR-001: Use Typesense as Unified DFL Search Engine

## Status

**Accepted** (replaces previous pgvector proposal)

## Context

DEMI needs full-text and faceted search over DFL documents with a 10-second response target.

**Existing infrastructure in eagle-api:**
- Typesense 30.1 already deployed (docker-compose + Helm)
- 5 collections defined: `documents`, `projects`, `activities`, `notifications`, `document_chunks`
- Real-time MongoDB → Typesense sync via Change Streams
- PDF content extraction + page-based chunking (`content-extract.js`, `chunker.js`)
- Secure proxy (`typesenseProxy.js`) with role-based `allowed_roles` filter injection
- Full re-index with alias swap (zero-downtime) via `full-sync.js`
- Popularity scoring synced nightly
- Frontend integration: `typesense-instantsearch-adapter` in eagle-public

**EPIC.search (pgvector) not selected because:**
- High per-query cost (Azure OpenAI embeddings per query and per document)
- Adds a separate Python service requiring independent deployment/maintenance alongside eagle-api
- 6 components vs 1 existing service — significantly more operational overhead
- Typesense 30.x offers equivalent capabilities (built-in embeddings, semantic search, RAG) without additional infrastructure

## Decision

**DFL search uses Typesense (already in eagle-api) as its only search backend.**

Specifically:
1. Extend existing `document_chunks` collection with DFL metadata fields
2. Add DFL-specific facets: `documentType`, `topics`, `orcsCode`, `visibility`, `holdState`
3. Enable Typesense built-in `ts/e5-small` embeddings on `content` field for semantic search — no external API, no per-query cost
4. Existing `allowed_roles` security model maps directly to DFL visibility requirements
5. Change stream sync automatically indexes DFL documents as they're created in MongoDB

### Schema Extension

```javascript
// Added to document_chunks collection schema
{ name: 'visibility', type: 'string', facet: true },
{ name: 'holdState', type: 'string', facet: true },
{ name: 'topics', type: 'string[]', facet: true },
{ name: 'orcsCode', type: 'string', facet: true, optional: true },
{ name: 'creator', type: 'string', optional: true },
{ name: 'embedding', type: 'float[]', embed: { from: ['content'], model_config: { model_name: 'ts/e5-small' } } }
```

### Hybrid Search (Keyword + Semantic)

```json
{
  "q": "fish habitat assessment methodology",
  "query_by": "content,embedding",
  "vector_query": "embedding:([], k:100, distance_threshold:0.30)",
  "filter_by": "allowed_roles:=[public] && projectId:=<id>"
}
```

No LLM. No external API. Typesense generates embeddings locally from text.

## Consequences

### Positive

- Zero new infrastructure — Typesense already deployed and proven
- No per-query API costs (built-in embeddings)
- Sub-second search response (Typesense typical: <50ms)
- Existing security model (allowed_roles) handles DFL visibility
- Real-time indexing via change streams (document searchable within seconds of upload)
- Frontend already has typesense-instantsearch-adapter
- Single codebase (Node.js) — no Python service to maintain
- Faceted search for document types, topics, projects built-in

### Negative

- Typesense server needs adequate RAM for embedding model (~2GB for ts/e5-small)
- Built-in model quality (e5-small) slightly below OpenAI embeddings for niche queries
- No cross-encoder re-ranking (if needed later, add via eagle-api middleware)

### Neutral

- MongoDB remains source of truth — Typesense is read-only search index
- If embedding quality insufficient, can upgrade to `ts/e5-base` or external model later
- Legacy eagle-api MongoDB $text search continues for non-DFL endpoints during transition

### Azure Container Apps Deployment Configuration

- **Internal VNet Ingress**: Restricted to port 8108 (`external: false`) accessible only by `demi-api`.
- **Always-On Instance**: Configured with `minReplicas: 1` (`maxReplicas: 1`) to eliminate cold starts and avoid RocksDB file lock corruption.
- **Memory Allocation**: Sized at `1.0 vCPU` / `2.0Gi RAM` to handle the 2x RAM footprint required for zero-downtime collection alias swaps (`full-sync.js`) while maintaining RAM usage below the 85% safety ceiling.
- **Vector Search**: Enabled 768-dimensional float embedding field on `document_chunks`.

---

## Additional Typesense Capabilities for DFL

Beyond core search, Typesense 30.x provides features that solve further DFL requirements with zero additional infrastructure:

### JOINs (Cross-Collection Queries)

Link `document_chunks` → `documents` → `projects` at query time. Staff search "documents where proponent is X" without denormalizing proponent onto every chunk.

```json
{
  "q": "fish habitat",
  "query_by": "content",
  "collection": "document_chunks",
  "join": [{ "collection": "projects", "on": "projectId", "filter_by": "proponent:=BC Hydro" }]
}
```

Eliminates data duplication across collections. No extra sync logic needed.

### Analytics (Query Insights)

Built-in query tracking — zero custom code:

| Metric | Use for DFL |
|--------|-------------|
| Popular queries | Know what staff search for most → optimize facets |
| Zero-result queries | Identify documents missing from corpus |
| Click/view counts | Feed into popularity scoring (already have `popularity-sync.js`) |

```json
// Enable analytics rule
{ "name": "dfl-queries", "type": "popular_queries", "params": { "source": { "collections": ["document_chunks"] }, "limit": 1000 } }
```

### Query Suggestions

Auto-suggest from historical queries (powered by Analytics). Staff start typing → see what others searched. Zero extra code — Typesense generates suggestion collection automatically from analytics data.

### Curation / Overrides

Admin pins critical documents to top of results. Boost recent decisions, bury superseded docs. Tag-based rules for conditional curation.

```json
{
  "rule": { "query": "assessment report", "match": "contains" },
  "includes": [{ "id": "<active-report-id>", "position": 1 }],
  "excludes": [{ "id": "<superseded-report-id>" }]
}
```

Use case: When a new EA decision is published, admin pins it so staff always find current version first.

### Synonyms

Domain vocabulary mapping:

```json
{ "synonyms": ["EA", "Environmental Assessment"] }
{ "synonyms": ["proponent", "applicant", "project holder"] }
{ "synonyms": ["CEA", "Cumulative Effects Assessment"] }
{ "synonyms": ["ORCS", "Operational Records Classification System"] }
```

Better recall without embedding overhead. Staff using different terms still find same docs.

### Stemming + Stop Words

- `stem: true` on content field — `assess/assessed/assessing/assessment` all match
- Stop words list — exclude `the/a/an/of/in` from index, reduce noise

### Grouped Hits

Group search results by `projectId` or `documentType`:

```json
{ "q": "habitat assessment", "group_by": "projectId", "group_limit": 3 }
```

UI shows "3 results from Project X, 2 from Project Y" — much better UX for staff navigating multi-project results.

### Union / Federated Search

Single query searches `document_chunks` + `projects` + `activities` simultaneously:

```json
{
  "searches": [
    { "collection": "document_chunks", "q": "fish habitat", "query_by": "content" },
    { "collection": "projects", "q": "fish habitat", "query_by": "name,description" },
    { "collection": "activities", "q": "fish habitat", "query_by": "headline,content" }
  ]
}
```

One search bar, federated results from all collections. Staff don't need to know where to look.

### Update by Query

Mass-update `holdState` or `visibility` for all docs matching filter:

```json
// Admit all held docs for a specific project
{ "filter_by": "projectId:=<id> && holdState:=staged", "document": { "holdState": "admitted" } }
```

Batch publish/retract without looping. Useful for bulk workflow operations.
