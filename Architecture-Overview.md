# DEMI Architecture — Revised Plan

## Design Principles (Updated)

1. **Eagle over EPIC.search** — Eagle already has Typesense 30.1 with RBAC, change streams, and content extraction. EPIC.search adds 6 services, 2 languages, and 3 databases for capabilities Typesense provides natively.
2. **Typesense is the search engine** — Already integrated in eagle-api (v30.1) with proxy, change streams, content extraction, chunking, and role-based access control.
3. **Minimize AI costs** — No LLM-based classification in v1. Use rule-based + Typesense built-in embeddings (`ts/e5-small`) for semantic search. LLM only where absolutely necessary (future v2+).
4. **Build on existing infrastructure** — eagle-api already has: Typesense proxy with security, change stream sync, PDF text extraction, chunking, popularity scoring.
5. **OCR without AI** — Use Tesseract (free, local) or Azure Document Intelligence (pay-per-page, no AI inference). Text extraction ≠ AI.
6. **OpenShift-first** — Everything runs in OpenShift (free for the team). Azure ONLY for external AI model API calls (Document Intelligence, OpenAI). No Azure infrastructure (no Azure Blob, no Azure VMs, no Azure databases).

---

## Existing Typesense Infrastructure (eagle-api)

### Already Built

| Component | File | What It Does |
|-----------|------|--------------|
| Proxy controller | `api/controllers/typesenseProxy.js` | Server-side search proxy. Injects role-based `allowed_roles` filter. Sanitizes client filters. Strips sensitive fields from responses. |
| Change stream sync | `typesense-sync/src/index.js` | Real-time MongoDB → Typesense via Change Streams. Insert/update/delete mirrored instantly. |
| Full sync (nightly) | `typesense-sync/src/full-sync.js` | Complete re-index with alias swap (zero-downtime). Fills gaps from change stream restarts. |
| Content extraction | `typesense-sync/src/content-extract.js` | Batch PDF → text. Downloads from Minio, parses with `pdf-parse`, chunks by page, stores as `DocumentChunk` in MongoDB. |
| Chunker | `typesense-sync/src/chunker.js` | Page-based chunking. Max 4000 chars, 200 char overlap, min 100 chars. Merges tiny pages. |
| Collection schemas | `typesense-sync/src/collections.js` | 5 collections: `documents`, `projects`, `activities`, `notifications`, `document_chunks`. All with `allowed_roles` for RBAC. |
| Popularity sync | `typesense-sync/src/popularity-sync.js` | 30-day click scores updated nightly. |
| Transform layer | `typesense-sync/src/transform.js` | MongoDB document → Typesense document mapping. |
| Docker service | `docker-compose.yml` | Typesense 30.1 with persistent volume. |

### Collections Already Defined

```
documents        — file metadata (displayName, description, type, milestone, dates)
projects         — EA projects (name, region, status, phase, sector, proponent)
activities       — recent activity posts (headline, content)
notifications    — project notifications (name, description, region)
document_chunks  — PDF page text (content field, indexed for full-text search)
```

### Security Model (Already Solved)

- `allowed_roles` array on every document
- Server-side filter injection: `allowed_roles:=[role1,role2,public]`
- Client NEVER sees the search API key
- Allowlisted filter keys only — injection-proof
- Forbidden key stripping (defense-in-depth)

---

## DFL Integration Strategy

### Approach: Extend eagle-api + Typesense (Not Replace)

Instead of building a standalone DFL service, extend the existing infrastructure:

```
eagle-api (Express/Node.js)
├── Existing: MongoDB (projects, documents, activities)
├── Existing: S3 Object Storage (OpenShift, free)
├── Existing: Typesense 30.1 (search + chunked content)
├── Existing: ClamAV (virus scanning)
├── Existing: Change Stream sync (real-time search updates)
│
├── NEW: DFL metadata fields on Document model
├── NEW: DFL visibility/status enforcement
├── NEW: DFL staging collection (Metadata Verification Hold)
├── NEW: Office format extractors (docx/xlsx/pptx/msg)
├── NEW: Typesense auto-embedding on document_chunks
└── NEW: DFL audit event logging
```

### Why Extend (Not Replace)

1. **Typesense proxy already handles RBAC** — DFL visibility maps directly to `allowed_roles`
2. **Change stream sync already works** — New DFL fields auto-sync to Typesense
3. **Content extraction already works** — Just needs Office format support added
4. **No new services to deploy** — Fewer moving parts, less ops burden
5. **Team knows Node.js/Express** — No Python service to maintain

---

## Search Architecture (Typesense-Only)

### DFL Search Priorities → Typesense Implementation

| Priority | Requirement | Typesense Implementation |
|----------|-------------|--------------------------|
| 1 | Find all files for a specific project | `filter_by: projectId:=<id>` |
| 2 | Find current file of record for a doc type within a project | `filter_by: projectId:=<id> && type:=<type> && status:=Active` |
| 3 | Find all public files for a project | `filter_by: projectId:=<id> && visibility:=Public` |
| 4 | Find all files of a given type across projects | `filter_by: type:=<type>` with facets |
| 5 | Find all files with a given topic metatag | `filter_by: topics:=<tag>` |

### Full-Text Content Search (document_chunks)

Already working. `content-extract.js` pulls PDF text, chunks it, stores in `document_chunks` collection. Users search document content via the chunks collection, results link back to parent document.

### Semantic Search (Future, No External AI)

Typesense 30.x supports **built-in embedding models** (`ts/e5-small`). Add to `document_chunks` schema:

```javascript
{
  name: 'embedding',
  type: 'float[]',
  embed: {
    from: ['content'],
    model_config: { model_name: 'ts/e5-small' }
  }
}
```

This gives semantic search with **zero external API costs**. Typesense generates embeddings locally on the server. Query with:

```json
{
  "q": "environmental impact assessment fish habitat",
  "query_by": "content,embedding",
  "vector_query": "embedding:([], k:100, distance_threshold:0.30)"
}
```

**Hybrid search** (keyword + semantic) with no LLM, no API keys, no per-query cost.

### Conversational Search / RAG (Optional, User-Triggered)

Typesense 30.x has **built-in Conversational Search (RAG)** — eliminates need for a separate RAG pipeline. When a user wants an AI-assisted answer:

```json
// POST /multi_search?conversation=true&conversation_model_id=dfl-conv-model
{
  "searches": [{
    "collection": "document_chunks",
    "q": "what are the fish habitat mitigation requirements for this project?",
    "query_by": "content,embedding",
    "filter_by": "allowed_roles:=[public] && projectId:=<id>"
  }]
}
```

**Response includes BOTH:**
1. `conversation.answer` — LLM-generated answer grounded in retrieved chunks
2. `results[].hits[]` — actual source documents/chunks the answer came from

**Anti-hallucination by design:**
- System prompt enforces: *"Only answer from provided context. If context doesn't contain the answer, say so explicitly."*
- User always sees source chunks alongside the AI answer → can verify claims
- Typesense handles: retrieval → context assembly → LLM call → history management
- No custom RAG pipeline code needed

**Cost model:**
- Base search (keyword + semantic): **$0** (local `ts/e5-small` embeddings, runs in Typesense pod)
- Conversational mode: **~$0.001/query** (GPT-4o-mini: ~4,250 input tokens + ~500 output tokens)
- At 100 queries/day: **~$2.20/month**. At 500 queries/day: **~$11/month**
- User controls when to invoke AI vs just browsing results

> GPT-4o-mini pricing (May 2026): $0.15/1M input tokens, $0.60/1M output tokens.

**Configuration (one-time, stored in Typesense):**
```json
{
  "id": "dfl-conv-model",
  "model_name": "openai/gpt-4o-mini",
  "api_key": "${AZURE_OPENAI_KEY}",
  "history_collection": "dfl_conversations",
  "system_prompt": "You are a document search assistant for BC Environmental Assessment Office. Answer ONLY from the provided document context. Always cite the document name and page number. If the context does not contain the answer, say so explicitly.",
  "max_bytes": 16384,
  "ttl": 3600
}
```

**This replaces EPIC.search's entire 4-service RAG stack with ONE Typesense config object.**

---

## OCR Pipeline (No AI Required)

### What OCR Actually Is

OCR = optical character recognition. Converts scanned images to text. This is NOT AI classification — it's image processing. Two proven tools:

| Tool | Cost | Quality | Speed | Where It Runs |
|------|------|---------|-------|---------------|
| **Tesseract 5** | Free | Good for clean docs | ~1-2s/page | Local (container) |
| **Azure Document Intelligence** | ~$1.50/1000 pages | Excellent for complex layouts | ~2-5s/page | Azure cloud |

Neither requires LLM inference. Neither is "AI" in the expensive sense.

### Pipeline Design

```mermaid
flowchart TD
    UPLOAD[File Upload] --> CLAM[ClamAV scan]
    CLAM --> STORE[(S3 Object Storage<br/>OpenShift)]
    STORE --> JOB[Async Job]

    JOB --> NATIVE["Native Extraction<br/>(pdf-parse, mammoth, xlsx)"]
    JOB --> OCR["OCR<br/>(Tesseract in-pod, or<br/>Azure Doc Int API fallback)"]

    NATIVE --> CHUNK[chunker.js]
    OCR --> CHUNK

    CHUNK --> MONGO[(MongoDB<br/>DocumentChunk)]
    MONGO --> |Change Stream auto-sync| TS[(Typesense<br/>document_chunks)]
```

### Extending content-extract.js

Current `content-extract.js` only handles PDFs via `pdf-parse`. Extend to:

1. **Office formats**: `mammoth` (docx→text), `xlsx` (spreadsheet cells), `pptx2md` or custom (slides)
2. **Email**: `mailparser` for .msg/.eml files
3. **Scanned PDFs**: Detect text-less pages → route to OCR
4. **OCR**: Tesseract via `tesseract.js` (Node.js) or spawn `tesseract` CLI

### Cost Estimate (OCR Only)

| Corpus | Files | Est. Scanned Pages (~30%) | Tesseract Cost | Azure DI Cost (fallback only) |
|--------|-------|--------------------------|----------------|-------------------------------|
| Priority 1A (EPIC.eagle) | 65,000 | ~195,000 | $0 (free) | ~$293 (all scanned) or ~$29 (10% complex only) |
| Paper records (future) | 27,000 | ~162,000 | $0 (free) | ~$243 (all scanned) or ~$24 (10% complex only) |

> Azure Document Intelligence Read model: **$1.50/1,000 pages** (pay-as-you-go). Tesseract handles ~90% of scanned docs adequately.

**Recommendation**: Tesseract for bulk batch jobs. Azure DI only for complex/degraded documents where Tesseract fails.

---

## AICT — Rethought Without LLM

### What AICT Actually Needs to Do (v1)

| Function | Can Do Without AI? | How? |
|----------|-------------------|------|
| Identify file type | Yes | MIME detection + file extension |
| Extract search-index text | Yes | pdf-parse + OCR + Office extractors |
| Flag duplicate/near-duplicate | Yes | Content hash (exact) + Typesense "more like this" (fuzzy) |
| Suggest document type | Partially | Rule-based: keyword matching against controlled vocabulary |
| Suggest topic metatags | Partially | Rule-based: term frequency against known tag list |
| Suggest ORCS classification | Partially | Rule-based: document type → ORCS mapping table |
| Extract/infer title | Partially | First heading / PDF title metadata / filename parsing |
| Extract creator/date | Yes | PDF metadata fields, email headers, Office document properties |
| Suggest retention class | Yes | Direct lookup: ORCS code → retention schedule |

### Rule-Based Classification Approach

Instead of an LLM at $0.01-0.03 per document:

```javascript
// Example: Document type suggestion via keyword scoring
function suggestDocumentType(text, vocabularyList) {
  const scores = {};
  for (const docType of vocabularyList) {
    const keywords = docType.indicators; // e.g., ['assessment', 'environmental impact']
    let score = 0;
    for (const keyword of keywords) {
      const regex = new RegExp(keyword, 'gi');
      const matches = text.match(regex);
      score += matches ? matches.length : 0;
    }
    if (score > 0) scores[docType.name] = score;
  }
  // Return top 3 by score with normalized confidence
  return Object.entries(scores)
    .sort(([,a], [,b]) => b - a)
    .slice(0, 3)
    .map(([name, score], i, arr) => ({
      name,
      confidence: score / arr[0][1] // normalized to top score
    }));
}
```

### Where LLM Might Be Justified (v2+)

- **Title generation** from document content (rule-based is brittle for diverse docs)
- **Complex ORCS classification** where keyword matching isn't sufficient
- **Semantic deduplication** beyond simple content similarity

Even then: use Typesense's built-in embedding similarity, not a separate LLM service.

---

## Metadata Verification Hold — Implementation

### MongoDB Approach (Simple)

Add to existing Document model:

```javascript
// New fields on Document schema
holdState: { type: String, enum: ['staged', 'admitted'], default: 'staged' },
holdStarted: Date,
holdCompletedBy: ObjectId, // ref to User
holdCompletedDate: Date,
intendedVisibility: String, // captured during hold
effectiveVisibility: String, // applied at admission
aictSuggestions: {
  documentType: [{ name: String, confidence: Number }],
  topics: [{ name: String, confidence: Number }],
  title: { value: String, confidence: Number },
  creator: { value: String, confidence: Number },
  // ...
},
aictProcessedDate: Date,
```

### Visibility During Hold

- `holdState: 'staged'` → NOT synced to Typesense (not searchable)
- Change stream sync skips documents where `holdState === 'staged'`
- Only uploader + project team see it (checked via `project` ref membership)
- On admission: `holdState` → `'admitted'`, sync triggers, enters Typesense with `allowed_roles`

---

## DFL Visibility → Typesense allowed_roles Mapping

| DFL Visibility | Typesense allowed_roles |
|----------------|------------------------|
| Project Team Only | `['project:<projectId>']` |
| All EAO | `['eao-staff', 'project:<projectId>']` |
| All IDIR | `['idir-user', 'eao-staff', 'project:<projectId>']` |
| Public | `['public', 'idir-user', 'eao-staff', 'project:<projectId>']` |

Keycloak roles already include project membership. The existing proxy injects roles from JWT. **No change needed to the security model.**

---

## Architecture Diagram (Revised)

```mermaid
graph TB
    subgraph "Frontends"
        EP[EPIC.public<br/>Angular]
        EC[EPIC.centre<br/>eagle-admin Angular]
        ES[EPIC.submit]
    end

    subgraph "eagle-api (Extended)"
        PROXY[Typesense Proxy<br/>Role injection + filter sanitization]
        API[Express REST API<br/>Upload, metadata, visibility]
        SYNC[Change Stream Sync<br/>Real-time MongoDB → Typesense]
        EXTRACT[Content Extractor<br/>PDF + Office + OCR]
        CLASSIFY[Rule-Based Classifier<br/>Keyword scoring, metadata extraction]
    end

    subgraph "Data (All OpenShift)"
        MONGO[(MongoDB<br/>Documents, Projects,<br/>DFL metadata, Audit log)]
        TS[(Typesense 30.1<br/>Search + Embeddings<br/>Built-in ts/e5-small)]
        BLOB[(S3 Object Storage<br/>File binaries)]
        CLAM[ClamAV]
    end

    subgraph "OCR"
        TESS[Tesseract 5<br/>In-pod, free]
        AZDI[Azure Doc Intelligence API<br/>Complex layouts only<br/>☁️ Only Azure dependency]
    end

    EP --> PROXY
    EC --> PROXY
    EC --> API
    ES --> API

    API --> MONGO
    API --> BLOB
    API --> CLAM
    API --> EXTRACT
    EXTRACT --> TESS
    EXTRACT --> AZDI
    EXTRACT --> CLASSIFY
    CLASSIFY --> MONGO

    SYNC --> MONGO
    SYNC --> TS
    PROXY --> TS

    classDef existing fill:#2a4a2a,stroke:#1a3a1a,color:#fff
    classDef new fill:#4a3a1a,stroke:#3a2a0a,color:#fff

    class PROXY,API,SYNC,MONGO,TS,BLOB,CLAM,EP,EC,ES existing
    class EXTRACT,CLASSIFY,TESS,AZDI new
```

---

## Work Packages (Revised)

| WP | Description | Builds On |
|----|-------------|-----------|
| **WP1** | Extend Document model: DFL metadata fields, visibility enum, status enum, hold state, audit fields | Existing Mongoose schema |
| **WP2** | Extend content-extract.js: Office formats (docx/xlsx/pptx), email (.msg), OCR fallback (Tesseract) | Existing content-extract.js + chunker.js |
| **WP3** | Rule-based classifier: keyword scoring against controlled vocabularies, metadata extraction from file properties | New module in typesense-sync/src/ |
| **WP4** | DFL visibility enforcement: extend change stream sync to map visibility → allowed_roles, skip staged docs | Existing index.js change stream |
| **WP5** | EPIC.centre UI: search via Typesense proxy, upload with hold workflow, metadata review/confirm | Existing eagle-admin + Typesense proxy |
| **WP6** | Priority 1A ETL: batch content extraction + classification of existing 65K docs in S3 | Existing full-sync.js pattern |
| **WP7** | Audit logging + public publish path: append-only event log, visibility change events, 30s publish target | Existing MongoDB + change streams |
| **WP8** | Typesense schema update: add DFL fields (visibility, status, topics, orcs) + auto-embedding on document_chunks | Existing collections.js |

---

## Cost Comparison

| Approach | Monthly Cost | One-Time ETL Cost |
|----------|-------------|-------------------|
| **This plan** (OpenShift + Tesseract + rule-based) | **$0** (v1) / ~$2-11 (v2 with AI answers) | $0 (Tesseract) or ~$29-293 (Azure DI fallback) |
| EPIC.search approach (pgvector + Azure OpenAI + Azure DI) | ~$500-2000/mo | ~$293 (Azure DI) |
| Full LLM AICT (GPT-4o-mini per document) | ~$9/mo at 50 docs/day | ~$26 (65K docs × $0.0004) |

> **Pricing basis** (May 2026): GPT-4o-mini $0.15/1M input + $0.60/1M output tokens. Azure DI Read $1.50/1K pages. OpenShift $0.
