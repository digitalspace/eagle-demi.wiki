# ADR-001: Use Typesense as Unified DFL Search Engine

## Status

**Superseded 2026-07-31 by Azure AI Search.** See [[Search-and-Retrieval]].

Typesense was deleted entirely on 2026-07-31, code and infrastructure. It could not hold this corpus:
its indexed fields are RAM-only with no on-disk mode, clustering is replication rather than sharding,
and its own sizing rule put the corpus at 17–26 GB RAM against the 8 GiB Container Apps Consumption
ceiling. A bigger container was not a lever. The `ts/e5-small` embeddings this ADR is largely built on
were never enabled, and retrieval today is lexical BM25 with no vector component.

Everything below is the original record, kept for why the choice was made. A catalogue of Typesense
features that were never implemented has been removed. Do not read any of it as current.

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
