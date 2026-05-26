# DFL/AICT Implementation Proposal

> Leverage Eagle. Minimize AI. Keep costs down. Run in OpenShift.

## Executive Summary

DFL (Digital File Library) and AICT (AI Classifier Tool) can be delivered by **extending eagle-api** — not building new services. The existing Eagle platform already handles 70% of what DFL needs. Net-new work is limited to: text extraction for non-PDF formats, OCR for scanned documents, and a rule-based classifier. No LLM required for v1.

**Monthly cost: ~$50.** Compare to EPIC.search approach: ~$500–2000/mo.

**Hosting: 100% OpenShift** (free for team). Azure used ONLY for AI model API calls when absolutely needed.

---

## Hosting Strategy

| Where | What | Cost |
|-------|------|------|
| **OpenShift** (free) | eagle-api, MongoDB, Typesense, ClamAV, S3 Object Storage, Tesseract (in-pod), all application code | $0 |
| **Azure** (pay-per-use) | Document Intelligence API (complex OCR fallback), Azure OpenAI API (v2 conversational search) | ~$5–20/mo + one-time ETL |

**Rule: If it can run in a container, it runs in OpenShift.** Azure is only for external API calls to AI models that cannot be self-hosted cost-effectively.

```mermaid
graph LR
    subgraph "OpenShift (Free)"
        API[eagle-api]
        MONGO[(MongoDB)]
        TS[(Typesense)]
        S3[(S3 Object Store)]
        CLAM[ClamAV]
        TESS[Tesseract 5]
    end

    subgraph "☁️ Azure (Pay-per-use API calls only)"
        AZDI[Document Intelligence<br/>~$1.50/1K pages]
        AOAI[OpenAI API<br/>~$0.002/query, v2 only]
    end

    API -.-> |complex OCR fallback| AZDI
    TS -.-> |conversational search, v2| AOAI

    classDef free fill:#2a4a2a,stroke:#1a3a1a,color:#fff
    classDef paid fill:#4a1a1a,stroke:#3a0a0a,color:#fff
    class API,MONGO,TS,S3,CLAM,TESS free
    class AZDI,AOAI paid
```

---

## What Eagle Already Has (Reuse)

```mermaid
graph LR
    subgraph "Already Running in OpenShift (Free)"
        direction TB
        CLAM[ClamAV<br/>Virus scanning]
        S3[(S3 Object Storage<br/>OpenShift)]
        MONGO[(MongoDB 8.0<br/>Replica set + Change Streams)]
        TS[(Typesense 30.1<br/>5 collections, RBAC proxy)]
        UPLOAD[Upload Pipeline<br/>multer → scan → store]
        SYNC[Change Stream Sync<br/>Real-time → Typesense]
        EXTRACT[content-extract.js<br/>PDF text extraction]
        CHUNK[chunker.js<br/>Page-based chunking]
        RBAC[Scoped Search Keys<br/>allowed_roles filter injection]
    end
```

### Detailed Inventory

| Component | Status | Location | DFL Reuse |
|-----------|--------|----------|-----------|
| **ClamAV scanning** | ✅ Prod + Test | `api/helpers/utils.js:76-99` | Every DFL upload scanned before storage |
| **S3 Object Storage (OpenShift)** | ✅ Prod | `api/helpers/minio.js` | File binary storage for all DFL docs |
| **MongoDB replica set** | ✅ Prod | Change Streams enabled | DFL metadata, job state, audit log |
| **Typesense 30.1** | ✅ Prod | `typesense-sync/` (5 files) | Full-text search, facets, semantic (ready to enable) |
| **Upload endpoints** | ✅ Prod | `api/controllers/document.js` | POST/PUT with multer, ClamAV, S3 pipeline |
| **Document model** | ✅ Prod | `api/helpers/models/document.js` | `read[]`/`write[]`/`delete[]` arrays, audit fields |
| **RBAC proxy** | ✅ Prod | `api/controllers/typesenseProxy.js` | Role injection, filter sanitization, field stripping |
| **Change Stream sync** | ✅ Prod | `typesense-sync/src/index.js` | Real-time MongoDB→Typesense mirror |
| **Full reindex** | ✅ Prod | `typesense-sync/src/full-sync.js` | Zero-downtime alias swap nightly |
| **PDF extraction** | ✅ Prod | `typesense-sync/src/content-extract.js` | pdf-parse → text → chunks → Typesense |
| **Chunker** | ✅ Prod | `typesense-sync/src/chunker.js` | 4000 char pages, 200 overlap |
| **Popularity scoring** | ✅ Prod | `typesense-sync/src/popularity-sync.js` | 30-day click scores |

### What This Means

We don't need to build:
- ❌ A new search engine
- ❌ A new file storage service
- ❌ A new virus scanning service
- ❌ A new database
- ❌ A new RBAC system
- ❌ A new upload pipeline
- ❌ A new real-time sync mechanism

---

## What's Net-New (Must Build)

### Work Package 1: Schema Extension

**Effort**: ~2 days | **Cost**: $0

Add DFL-specific fields to existing Document model:

```javascript
// New fields on existing Document schema
holdState:           { type: String, enum: ['staged', 'admitted'], default: 'staged' },
holdCompletedBy:     { type: ObjectId, ref: 'User' },
holdCompletedDate:   Date,
visibility:          { type: String, enum: ['team', 'eao', 'idir', 'public'] },
classification: {
  documentType:      String,       // from controlled vocabulary
  topics:           [String],      // metatags
  orcsCode:          String,       // ORCS classification code
  retentionClass:    String,       // from ORCS lookup
},
aictSuggestions: {
  documentType:     [{ name: String, confidence: Number }],
  topics:           [{ name: String, confidence: Number }],
},
aictProcessedDate:   Date,
```

**Visibility → allowed_roles mapping** (enforced by existing proxy):

| DFL Visibility | Typesense `allowed_roles` |
|----------------|---------------------------|
| `team` | `['project:<id>']` |
| `eao` | `['eao-staff', 'project:<id>']` |
| `idir` | `['idir-user', 'eao-staff', 'project:<id>']` |
| `public` | `['public', 'idir-user', 'eao-staff', 'project:<id>']` |

No changes to Typesense proxy logic needed — `allowed_roles` filter injection already works.

---

### Work Package 2: Extended Text Extraction

**Effort**: ~5 days | **Cost**: $0 (all libraries are free/open-source)

Extend existing `content-extract.js` to handle:

| Format | Library | npm Package | Status |
|--------|---------|-------------|--------|
| PDF (native) | pdf-parse | `pdf-parse` | ✅ Already works |
| PDF (scanned) | Tesseract 5 | `tesseract.js` or CLI | 🆕 New |
| Word (.docx) | mammoth | `mammoth` | 🆕 New |
| Excel (.xlsx) | xlsx | `xlsx` | 🆕 New |
| Email (.msg/.eml) | mailparser | `mailparser` | 🆕 New |
| PowerPoint (.pptx) | pptx2md | custom or `officegen` | 🆕 New (low priority) |

**Detection logic** (route to correct extractor):

```mermaid
flowchart TD
    FILE[Incoming File] --> MIME{MIME Type?}
    MIME --> |application/pdf| PDF{Has text layer?}
    PDF --> |Yes| NATIVE[pdf-parse<br/>✅ Existing]
    PDF --> |No| TESS[Tesseract 5<br/>🆕 New]
    MIME --> |docx| MAMMOTH[mammoth<br/>🆕 New]
    MIME --> |xlsx| XLSX[xlsx parser<br/>🆕 New]
    MIME --> |msg/eml| MAIL[mailparser<br/>🆕 New]
    MIME --> |Other| SKIP[Store without extraction]

    NATIVE --> CHUNK[chunker.js<br/>✅ Existing]
    TESS --> CHUNK
    MAMMOTH --> CHUNK
    XLSX --> CHUNK
    MAIL --> CHUNK

    CHUNK --> MONGO[(MongoDB<br/>✅ Existing)]
    MONGO --> |Change Stream| TS[(Typesense<br/>✅ Existing)]
```

**Docker change**: Add `tesseract-ocr` + `tesseract-ocr-eng` (~50MB) to eagle-api Dockerfile.

---

### Work Package 3: Rule-Based Classifier (AICT v1)

**Effort**: ~5 days | **Cost**: $0/document (no LLM)

Keyword scoring against YAML-defined controlled vocabularies:

```yaml
# vocabularies/document-types.yaml
- name: "Environmental Assessment Certificate"
  indicators: ["certificate", "EA certificate", "environmental assessment certificate"]
  weight: 3
- name: "Application Information Requirements"
  indicators: ["AIR", "application information requirements", "valued component"]
  weight: 2
- name: "Assessment Report"
  indicators: ["assessment report", "findings", "recommendation"]
  weight: 1
```

**Algorithm**: Count keyword occurrences in extracted text → score → rank → return top-3 suggestions with confidence.

**Human always reviews**. Classifier suggests; staff confirms or overrides during Metadata Verification Hold. No auto-classification without human sign-off.

---

### Work Package 4: Metadata Verification Hold

**Effort**: ~3 days | **Cost**: $0

Upload → auto-extract → auto-classify → **HOLD** → staff reviews → admit

- Documents in `holdState: 'staged'` are NOT synced to Typesense (invisible to search)
- Staff reviews AICT suggestions, corrects/approves metadata
- On admission: `holdState → 'admitted'`, change stream picks up, syncs to Typesense

This is a UI + workflow concern on eagle-admin. Backend is just a status field + sync filter.

---

### Work Package 5: Typesense Schema Update

**Effort**: ~1 day | **Cost**: $0

Add DFL fields to existing `documents` collection schema + enable embeddings on `document_chunks`:

```javascript
// Add to documents collection
{ name: 'visibility', type: 'string', facet: true },
{ name: 'documentType', type: 'string', facet: true },
{ name: 'topics', type: 'string[]', facet: true },
{ name: 'orcsCode', type: 'string', facet: true },
{ name: 'holdState', type: 'string' },

// Enable semantic search on document_chunks (one-line change)
{ name: 'embedding', type: 'float[]', embed: {
    from: ['content'],
    model_config: { model_name: 'ts/e5-small' }
}}
```

Semantic search is then available at $0/query — Typesense generates embeddings locally.

---

### Work Package 6: eagle-admin UI (DFL Interface)

**Effort**: ~10 days | **Cost**: $0

Staff-facing Angular interface for:
- Upload with hold workflow
- AICT suggestion review (accept/reject/override)
- Search with DFL facets (type, topic, ORCS, visibility)
- Batch operations (admit multiple, change visibility)

Reuses existing Angular patterns in eagle-admin.

---

### Work Package 7: Priority 1A ETL (Existing EPIC Documents)

**Effort**: ~3 days | **Cost**: $0 (Tesseract) or ~$975 (Azure DI for complex docs)

Batch-process existing 65,000 EPIC documents:
1. Read from current Minio storage
2. Run through extended content-extract.js
3. Run through classifier
4. Stage with `holdState: 'staged'` for review (or auto-admit known-good)
5. Change stream syncs admitted docs to Typesense

Pattern already exists in `full-sync.js` (zero-downtime reindex). Adapt for ETL.

---

### Work Package 8: Conversational Search (Optional v2)

**Effort**: ~1 day config | **Cost**: ~$0.002/AI query (only when user requests)

Typesense 30.x has built-in Conversational Search. One config object:

```json
{
  "id": "dfl-conv-model",
  "model_name": "openai/gpt-4o-mini",
  "system_prompt": "Answer ONLY from provided context. Cite document name and page.",
  "max_bytes": 16384
}
```

User triggers AI answer explicitly. Not automatic. Source docs always shown alongside for verification. Prevents hallucination by design.

---

## What We're NOT Building (Cost Avoidance)

| EPIC.search Component | Cost | Our Alternative | Our Cost |
|----------------------|------|-----------------|----------|
| PostgreSQL + pgvector | ~$100/mo | Typesense (already running) | $0 |
| search-vector-api (Flask) | Ops overhead | Typesense built-in embeddings | $0 |
| search-model (Ollama/vLLM) | ~$200-500/mo GPU | Typesense `ts/e5-small` | $0 |
| search-api (Flask + OpenAI) | ~$200-1500/mo API | Typesense Conversational Search | ~$5/mo |
| search-web (React) | Dev time | eagle-admin/eagle-public (existing) | $0 |
| sentence-transformers (Python) | Ops overhead | Typesense built-in | $0 |
| Custom RAG pipeline | Dev time + LLM cost | Typesense built-in | Config only |
| LLM classification per doc | ~$1950 one-time + ongoing | Rule-based keyword scoring | $0 |

---

## Architecture Summary

```mermaid
graph TB
    subgraph "✅ Existing — OpenShift (No Changes, Free)"
        CLAM[ClamAV]
        S3[(S3 Object Storage)]
        MONGO[(MongoDB)]
        PROXY[Typesense RBAC Proxy]
        SYNC[Change Stream Sync]
        CHUNK[chunker.js]
    end

    subgraph "🆕 New — OpenShift (Extend, Free)"
        EXTRACT[content-extract.js<br/>+ Office + OCR]
        CLASS[Rule-Based Classifier]
        HOLD[Metadata Verification Hold]
        SCHEMA[Schema: DFL fields]
        EMBED[Typesense Embeddings<br/>ts/e5-small]
        TESS[Tesseract 5<br/>In-pod]
    end

    subgraph "🔮 Optional v2 — Azure API calls"
        CONV[Conversational Search<br/>Azure OpenAI via Typesense]
        AZDI[Document Intelligence<br/>Complex OCR fallback]
    end

    EXTRACT --> CHUNK
    EXTRACT --> TESS
    EXTRACT -.-> AZDI
    CLASS --> HOLD
    HOLD --> SYNC
    SYNC --> EMBED
    EMBED -.-> CONV

    classDef existing fill:#2a4a2a,stroke:#1a3a1a,color:#fff
    classDef new fill:#4a3a1a,stroke:#3a2a0a,color:#fff
    classDef future fill:#4a1a1a,stroke:#3a0a0a,color:#fff

    class CLAM,S3,MONGO,PROXY,SYNC,CHUNK existing
    class EXTRACT,CLASS,HOLD,SCHEMA,EMBED,TESS new
    class CONV,AZDI future
```

---

## Cost Summary

| Item | Monthly | One-Time |
|------|---------|----------|
| Typesense (OpenShift pod) | $0 | — |
| MongoDB (OpenShift pod) | $0 | — |
| S3 Object Storage (OpenShift) | $0 | — |
| ClamAV (OpenShift pod) | $0 | — |
| Tesseract (in eagle-api pod) | $0 | $0 |
| Rule-based classifier | $0 | $0 |
| npm packages (mammoth, xlsx, mailparser) | $0 | $0 |
| Azure Document Intelligence (complex scans only) | $0 | ~$29 (10% complex) to ~$293 (all scanned) |
| Conversational Search — GPT-4o-mini (v2, user-triggered) | ~$2-11 | — |
| **Total** | **$0** (v1) / **$2-11** (v2) | **$0–293** |

> **Pricing basis** (May 2026): GPT-4o-mini: $0.15/1M input, $0.60/1M output tokens (~$0.001/query). Azure DI Read: $1.50/1K pages. OpenShift: $0 (free for team).

---

## Effort Summary

| Work Package | Days | Dependencies |
|--------------|------|--------------|
| WP1: Schema extension | 2 | None |
| WP2: Extended text extraction | 5 | WP1 |
| WP3: Rule-based classifier | 5 | WP2 |
| WP4: Metadata verification hold | 3 | WP1 |
| WP5: Typesense schema update | 1 | WP1 |
| WP6: eagle-admin UI | 10 | WP1, WP4, WP5 |
| WP7: Priority 1A ETL | 3 | WP2, WP3 |
| WP8: Conversational search (v2) | 1 | WP5 |
| **Total** | **~30 days** | — |

Critical path: WP1 → WP2 → WP3 → WP7 (ETL). UI (WP6) can parallel after WP1.

---

## Decision Points

1. **Azure Document Intelligence**: Use for ETL of complex/degraded scans? Or Tesseract-only?
   - Tesseract: $0, good for clean docs, ~90% accuracy on typed text
   - Azure DI: ~$975 one-time, excellent for complex layouts, tables, handwriting

2. **Conversational Search timing**: v1 (ship with search) or v2 (after core DFL)?
   - Recommendation: v2. Core DFL value is filing + finding, not AI chat.

3. **Auto-admit threshold**: Should high-confidence classifications skip hold?
   - Recommendation: No. Human review for v1. Consider auto-admit for v2 after classifier is proven.

---

## Principles

1. **OpenShift-first** — If it runs in a container, it runs in OpenShift (free). Azure only for AI API calls.
2. **No AI where rules work** — Keyword scoring at $0 beats LLM at $0.03/doc
3. **Leverage existing infra** — Eagle has 70% of what DFL needs running in OpenShift today
4. **Human in the loop** — AICT suggests, staff decides. No black-box classification.
5. **AI only when user asks** — Conversational search is opt-in, not default
6. **Source verification** — Every AI answer shows source documents. Anti-hallucination by design.
7. **Extend, don't replace** — Same codebase, same team, same deployment pipeline
