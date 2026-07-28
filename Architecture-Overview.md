# DEMI Architecture — Revised Plan

## Design Principles (Updated)

1. **Eagle over EPIC.search** — Eagle already has Typesense 30.1 with RBAC, change streams, and content extraction. EPIC.search adds 6 services, 2 languages, and 3 databases for capabilities Typesense provides natively.
2. **Typesense is the search engine** — Already integrated in eagle-api (v30.1) with proxy, change streams, content extraction, chunking, and role-based access control.
3. **Minimize AI costs** — No LLM-based classification in v1. Use rule-based + Typesense built-in embeddings (`ts/e5-small`) for semantic search. LLM only where absolutely necessary (future v2+).
4. **Build on existing infrastructure** — eagle-api already has: Typesense proxy with security, change stream sync, PDF text extraction, chunking, popularity scoring.
5. **Microservice-first ingestion** — Document processing (OCR, text extraction, layout analysis, chunking) runs as a dedicated Docling microservice. eagle-api stays lean (routing, workflow, auth). Each service scales independently.
6. **OpenShift-first, CPU-only** — Everything runs in OpenShift (free, no GPU). Local VLM (Granite-Docling-258M) handles document understanding on CPU. Azure ONLY for external AI model API calls (GPT-4.1-mini vision fallback for degraded docs, GPT-4.1-nano for conversational search). No Azure infrastructure.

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

### Standalone Master Registry & Search Architecture

To ensure project-document data integrity and establish a solid source of truth, DEMI operates as a standalone repository (`eagle-demi`) housing `demi-api` (the central master database) and its own Angular dashboard, rather than running inside `eagle-api`:

```
eagle-demi (Standalone Master Repository)
├── demi-api (Express/Node.js REST Server)
│   ├── MongoDB master directory (projects, documents, boundaries)
│   ├── Keycloak + Api-Key Dual-Layered Authentication
│   ├── Embedded Typesense Proxy (search and filtering)
│   └── Embedded Typesense Change Stream sync daemon
├── Frontend (Angular Ingestion Dashboard)
│   ├── Served directly by demi-api
│   ├── Interactive Map Explorer (geospatial centroids & static Mapshaper topological boundaries)
│   └── Searchable project intake dropdown (ObjectIDs & numbers)
└── eagle-demi-worker (Background Worker)
    ├── Splits PDFs into 10-page chunks (via pdf-lib)
    ├── Calls docling-serve for sync extraction
    └── Performs RAG-ready chunking into MongoDB DocumentChunks

eagle-api (Consuming / Local Read Replicas Cache)
├── Local MongoDB read-only cache collections (synced from DEMI)
└── Webhook sync routes (POST /api/document/sync, POST /api/project/sync)
```

### Why Standalone (Not Embedded in eagle-api)

1. **Singular Source of Truth** — Prevents "split-brain" data silos across Track (`epictrack-api`) and Submit (`epic.submit`). DEMI is the master repository.
2. **Decommissioned Admin Panel Writes** — Projects and documents cannot be modified via Eagle Admin (`eagle-admin`). Permitted writes are strictly restricted to news feeds (`RecentActivity`) and contacts (`Organization`).
3. **Decoupled Security & Webhook Sync** — Search, indexing, and ingestion remain 100% self-contained in `eagle-demi` with no changes or risk to the main `eagle-api` or legacy PCPs and comment flows.
4. **Clean Webhook Invalidation** — Changes to projects/documents in Track/Submit are pushed to `demi-api` and sync down to `eagle-api` read-caches instantly via simple webhook notifications.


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

### Advanced Search Capabilities (Built-in, $0)

These Typesense features solve additional DFL needs without custom code or external services:

| Feature | DFL Use Case | Implementation |
|---------|-------------|----------------|
| **JOINs** | "Docs where proponent is X" without denormalization | `join: [{ collection: "projects", on: "projectId" }]` |
| **Grouped Hits** | Group results by project or doc type in UI | `group_by: "projectId"`, `group_limit: 3` |
| **Federated Search** | One search bar → results from chunks + projects + activities | Multi-search with union across collections |
| **Analytics** | Track popular queries, zero-result queries, click counts | Built-in analytics rules, auto-generated |
| **Query Suggestions** | Auto-suggest from historical queries as staff types | Powered by analytics collection, zero custom code |
| **Curation/Overrides** | Pin active EA decisions to top, bury superseded docs | Override rules with includes/excludes |
| **Synonyms** | `EA` = `Environmental Assessment`, `proponent` = `applicant` | Synonym sets, domain vocabulary |
| **Stemming** | `assess/assessed/assessment` all match | `stem: true` on content field |
| **Stop Words** | Exclude `the/a/an/of` from index | Stop word set applied at collection level |
| **Update by Query** | Batch admit/retract all docs for a project | Filter + document update in one call |
| **Range Facets** | Dynamic date-range filters ("last 30 days / all time") | Runtime range bucketing, no pre-defined bins |

> Full API examples: [ADR-001: Typesense](ADR-001-Typesense-for-DFL-Search#additional-typesense-capabilities-for-dfl)

### Full-Text Content Search (document_chunks)

Docling outputs structured chunks → eagle-api transforms into Typesense-ready JSON → stored in MongoDB → synced to Typesense via Change Stream.

**Typesense `document_chunks` collection schema:**

```javascript
{
  name: 'document_chunks',
  fields: [
    { name: 'id', type: 'string' },
    { name: 'documentId', type: 'string', reference: 'documents.id' },  // JOIN to parent
    { name: 'content', type: 'string' },           // chunk text for full-text search
    { name: 'pageNumber', type: 'int32', facet: true },
    { name: 'chunkIndex', type: 'int32' },         // ordering within document
    { name: 'heading', type: 'string', optional: true },  // section heading from Docling
    { name: 'allowed_roles', type: 'string[]' },   // RBAC filter injection
    { name: 'embedding', type: 'float[]', embed: {
      from: ['content'],
      model_config: { model_name: 'ts/e5-small' }  // auto-embedding, $0
    }}
  ]
}
```

**Docling output → MongoDB document (per chunk):**

```javascript
// eagle-api transforms Docling HierarchicalChunker output:
{
  documentId: parentDoc._id,              // reference to parent Document
  content: chunk.text,                    // plain text (Typesense indexes this)
  pageNumber: chunk.meta.page,            // from Docling page metadata
  chunkIndex: idx,                        // sequential within document
  heading: chunk.meta.headings?.[0],      // top heading from hierarchy
  allowed_roles: parentDoc.allowed_roles, // inherited from parent visibility
  ocrMethod: chunk.meta.ocr_method,       // 'native' | 'tesseract' | 'granite-vlm' | 'gpt4-vlm'
  confidence: chunk.meta.confidence,      // per-chunk confidence score
}
```

Typesense auto-generates embeddings from `content` field — no external embedding API needed. JOINs via `documentId` reference let searches return parent document metadata (title, project, type) alongside chunk hits.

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

Typesense 30.x has **built-in Conversational Search (RAG)** — eliminates need for a separate RAG pipeline:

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

Response includes BOTH `conversation.answer` (LLM-generated, grounded in retrieved chunks) AND `results[].hits[]` (source documents for verification).

**Anti-hallucination by design**: system prompt constrains to context only; user always sees sources alongside AI answer; Typesense handles retrieval → context assembly → LLM call → history management.

**Cost model:**
- Base search (keyword + semantic): **$0** (local `ts/e5-small` embeddings)
- Conversational mode: **~$0.0005/query** (GPT-4.1-nano: ~4,250 input tokens + ~500 output tokens)
- At 100 queries/day: **~$0.63/month**. At 500 queries/day: **~$3.15/month**
- User controls when to invoke AI vs just browsing results

> GPT-4.1-nano pricing (May 2026): $0.10/1M input tokens, $0.40/1M output tokens. 1M context window.

**Configuration (one-time, stored in Typesense):**
```json
{
  "id": "dfl-conv-model",
  "model_name": "openai/gpt-4.1-nano",
  "api_key": "${AZURE_OPENAI_KEY}",
  "history_collection": "dfl_conversations",
  "system_prompt": "You are a document search assistant for BC Environmental Assessment Office. Answer ONLY from the provided document context. Always cite the document name and page number. If the context does not contain the answer, say so explicitly.",
  "max_bytes": 16384,
  "ttl": 3600
}
```

> Full API usage and configuration: [Technical Decisions](Technical-Decisions#decision-2-conversational-search-architecture)

**This replaces EPIC.search's entire 4-service RAG stack with ONE Typesense config object.**

---

## Document Ingestion Pipeline (Docling Microservice)

### Why Docling

[Docling](https://docling-project.github.io/docling/) (IBM / LF AI & Data Foundation, MIT license, v2.95) — a unified document processing library. Handles ALL formats, produces RAG-ready chunks, runs on CPU. Replaces 6+ Node.js extraction libraries with one ML-enhanced pipeline.

| Capability | Docling Feature | Reference |
|-----------|----------------|-----------|
| Multi-format parsing | PDF, DOCX, PPTX, XLSX, HTML, images, email, CSV | [Supported formats](https://docling-project.github.io/docling/usage/supported_formats/) |
| OCR (scanned PDFs) | RapidOCR (configured as default for stability and speed) | [Full page OCR](https://docling-project.github.io/docling/examples/full_page_ocr/) |
| Table extraction | ML-based TableFormer model (merged cells, spanning headers) | [Table export](https://docling-project.github.io/docling/examples/export_tables/) |
| Layout understanding | Reading order, multi-column, header hierarchy | [Architecture](https://docling-project.github.io/docling/concepts/architecture/) |
| Chunking | HierarchicalChunker, HybridChunker (RAG-optimized) | [Chunking concepts](https://docling-project.github.io/docling/concepts/chunking/) |
| Batching & Queues | Runs in RQ mode with Redis; eagle-api batches PDFs 10-pages at a time | - |
| Autoscaling | KEDA scales workers 0→N based on Redis queue depth | - |
| Structured extraction | Schema-based (dict or Pydantic template) | [Information extraction](https://docling-project.github.io/docling/examples/extraction/) |
| PII detection | GLiNER model enrichment | [PII obfuscation](https://docling-project.github.io/docling/examples/pii_obfuscate/) |
| CPU-only operation | `AcceleratorDevice.CPU`, `use_gpu=False` | [Accelerator options](https://docling-project.github.io/docling/examples/run_with_accelerator/) |

### Dual-Mode Pipeline

Docling runs two pipelines, both CPU-only on our OpenShift cluster:

| Mode | Pipeline | GPU? | Handles |
|------|----------|------|---------|
| **Standard** | `StandardPdfPipeline` — text layer extraction first, Tesseract CLI OCR only for pages without extractable text, TableFormer for tables | No (CPU) | ~90% of documents — born-digital, clean scans, typed text |
| **Local VLM** | `VlmPipeline` + Granite-Docling-258M (CPU, `granite_docling` preset) | No (CPU) | ~8% — complex layouts, multi-column, degraded scans |
| **Remote VLM fallback** | `VlmPipeline` → Azure OpenAI GPT-4.1-mini vision (remote) | Azure's GPU | ~2% — pages where local VLM confidence still below threshold |

**Extraction-first, OCR-only-when-needed**: The standard pipeline extracts text algorithmically from native PDFs/DOCX/XLSX/PPTX (no OCR cost for documents with embedded text layers). OCR (Tesseract CLI) only activates for pages where no text layer is detected (scanned documents, image-only PDFs). `force_full_page_ocr=False` ensures this.

**Two-tier confidence routing** (for OCR'd pages): Pages below confidence threshold first re-process through **Granite-Docling-258M** (258M parameter document VLM from IBM, runs on CPU — specifically trained for document understanding, outputs DocTags format). If Granite confidence is still below threshold, page routes to **Azure OpenAI GPT-4.1-mini** vision (remote, Azure's GPU). If confidence remains low after remote VLM, the document is flagged (`low_confidence: true`) for manual review — no silent data quality degradation. Our pod stays CPU-only throughout.

> **Upgrade path**: Azure Document Intelligence Layout ($10/1K pages) could replace GPT-4.1-mini as the remote fallback if purpose-built table/figure extraction accuracy is needed. It provides per-cell confidence, bounding polygons, and figure cropping — but costs ~3x more per page than GPT-4.1-mini.

```python
# Standard pipeline (CPU, no external calls)
standard_options = PdfPipelineOptions()
standard_options.accelerator_options = AcceleratorOptions(
    num_threads=8, device=AcceleratorDevice.CPU
)
standard_options.do_ocr = True  # Enable OCR capability
standard_options.ocr_options = TesseractCliOcrOptions(
    force_full_page_ocr=False  # Only OCR pages without extractable text layer
)
standard_options.do_table_structure = True

# VLM fallback (Azure OpenAI, for pages where Granite also fails)
vlm_opts = ApiVlmOptions(
    url=f"{AZURE_OPENAI_ENDPOINT}/openai/deployments/gpt-4.1-mini/chat/completions?api-version=2024-12-01-preview",
    params=dict(model="gpt-4.1-mini", max_tokens=4096),
    headers={"api-key": AZURE_OPENAI_API_KEY},
    response_format=ResponseFormat.DOCTAGS,
)
```

> Full configuration with imports: [Technical Decisions](Technical-Decisions#decision-7-document-processing-pipeline-docling)

### Architecture

```mermaid
flowchart TD
    UPLOAD[File Ingestion via Submit or Admin Dashboard] --> API[demi-api<br/>Uploads to S3 & Saves Document metadata]
    API --> CLAM[ClamAV scan]
    CLAM --> STORE[(S3 Object Storage<br/>OpenShift)]
    
    WORKER[eagle-demi-worker<br/>Nightly CronJob / Queue Worker] -->|Query unextracted docs| STORE
    WORKER --> SPLIT[Split into 10-page batches<br/>via pdf-lib]
    
    SPLIT --> POST[POST /v1/convert/file]
    POST --> DOC_API[docling-serve API<br/>Cluster-internal only]
    
    DOC_API --> NATIVE{Text layer present?}
    NATIVE -->|Yes| EXTRACT[Algorithmic extraction<br/>No OCR needed]
    NATIVE -->|No| STD[OCR: RapidOCR<br/>+ Layout + Tables + Chunk]
    
    EXTRACT --> OUT[Structured output:<br/>markdown]
    STD --> OUT
    
    OUT --> WORKER
    WORKER --> ASSEMBLE[Assemble batches &<br/>generate 4000-char chunks]
    ASSEMBLE --> MONGO[(MongoDB<br/>DocumentChunk + metadata)]
    MONGO --> |Change Stream Sync Daemon| TS[(Typesense<br/>document_chunks + embeddings)]
```

### Deployment (OpenShift)

```yaml
# docling-serve components
image: ghcr.io/docling-project/docling-serve-cpu:v1.21.0
components:
  api:
    replicas: 1
    resources: { requests: { cpu: 100m, memory: 512Mi } }
  worker:
    replicas: 0-5 (managed by KEDA)
    resources: 
      requests: { cpu: 250m, memory: 5Gi }
      limits: { cpu: 3000m, memory: 6Gi }
  redis:
    replicas: 1
env:
  - name: DOCLING_SERVE_ENG_KIND
    value: "rq"
  - name: DOCLING_SERVE_DEFAULT_OCR_ENGINE
    value: "rapidocr"
```

### What Docling Replaces

| Old Approach (Node.js in eagle-api) | Replaced By |
|----|-----|
| `pdf-parse` (PDF text) | Docling standard pipeline |
| `mammoth` (DOCX) | Docling DOCX backend |
| `xlsx` (Excel) | Docling XLSX backend |
| `mailparser` (email) | Docling email parsing |
| `pptx-parser` (PowerPoint) | Docling PPTX backend |
| `tesseract.js` (OCR) | Docling + Tesseract CLI backend |
| Custom `chunker.js` | Docling HierarchicalChunker |
| Azure Document Intelligence (OCR fallback) | Docling VLM pipeline → Azure OpenAI |

### Cost Estimate

| Corpus | Files | Standard Pipeline (CPU) | Remote VLM Fallback (~2% of pages) |
|--------|-------|------------------------|-------------------------------|
| Priority 1A (EPIC.eagle) | 65,000 | $0 | ~$15–75 one-time |
| Paper records (future) | 27,000 | $0 | ~$10–30 one-time |
| Daily operations | ~50/day | $0 | ~$0–0.10/day |

> VLM cost: Granite-Docling-258M is $0 (local CPU). Remote fallback ~$0.003/page via Azure OpenAI GPT-4.1-mini vision ($0.40/1M input + $1.60/1M output tokens). Only triggered for pages where BOTH standard pipeline AND local VLM fail.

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
        EDD[DEMI Ingest Dashboard<br/>Angular 19, inside eagle-demi]
        ES[EPIC.submit]
    end

    subgraph "eagle-demi Repository"
        DEMI[demi-api Express REST API<br/>Master Database Server]
        PROXY[Typesense Search Proxy<br/>Role injection + filter gating]
        SYNC[Typesense Sync Daemon<br/>Embedded Change Stream Indexer]
        WORKER[eagle-demi-worker<br/>Nightly Extraction Script]
    end

    subgraph "eagle-api Repository"
        API[Express REST API<br/>Read-only Local Cache]
        API_SYNC[Webhook Receivers<br/>POST /api/* /sync]
    end

    subgraph "docling-serve pod (Python)"
        DOCLING[docling-serve<br/>Parse → Layout → Tables]
    end

    subgraph "Data (All OpenShift)"
        MONGO[(MongoDB<br/>Master Documents & Projects,<br/>Read-only caches)]
        TS[(Typesense 30.1<br/>Search Index)]
        BLOB[(S3 Object Storage / MinIO<br/>File binaries)]
        CLAM[ClamAV]
    end

    EP --> PROXY
    EC --> PROXY
    EDD --> DEMI
    ES --> DEMI

    DEMI --> MONGO
    DEMI --> BLOB
    DEMI --> CLAM
    DEMI --> PROXY

    DEMI -->|Trigger Sync Webhook| API_SYNC
    API_SYNC --> API
    API --> MONGO

    WORKER -->|Query unextracted| MONGO
    WORKER -->|Download file| BLOB
    WORKER -->|POST /v1/convert/file| DOCLING
    DOCLING -->|Markdown| WORKER
    WORKER -->|Insert DocumentChunks| MONGO

    SYNC -->|MongoDB Change Stream| MONGO
    SYNC -->|Upsert Chunks| TS
    PROXY -->|Query| TS

    classDef existing fill:#2a4a2a,stroke:#1a3a1a,color:#fff
    classDef new fill:#4a3a1a,stroke:#3a2a0a,color:#fff
    classDef micro fill:#1a3a4a,stroke:#0a2a3a,color:#fff
    class PROXY,API,MONGO,TS,BLOB,CLAM,EP,EC,ES existing
    class DEMI,SYNC,WORKER,EDD,API_SYNC,EDD new
    class DOCLING micro
```


---

## Work Packages (Revised)

| WP | Description | Builds On |
|----|-------------|-----------|
| **WP1** | Extend Document model: DFL metadata fields, visibility enum, status enum, hold state, audit fields | Existing Mongoose schema |
| **WP2** | Deploy docling-service: Dockerfile, Helm chart, health checks, HTTP API (`POST /extract`), Tesseract CLI OCR, TableFormer tables, HierarchicalChunker | New Python microservice in OpenShift |
| **WP3** | Rule-based classifier: keyword scoring against controlled vocabularies, metadata extraction from Docling output | New module in eagle-api |
| **WP4** | DFL visibility enforcement: extend change stream sync to map visibility → allowed_roles, skip staged docs | Existing index.js change stream |
| **WP5** | EPIC.centre UI: search via Typesense proxy, upload with hold workflow, metadata review/confirm | Existing eagle-admin + Typesense proxy |
| **WP6** | Priority 1A ETL: batch ingestion of 65K docs via docling-service (scale replicas), store chunks in MongoDB | Existing full-sync.js pattern + docling-service |
| **WP7** | Audit logging + public publish path: append-only event log, visibility change events, 30s publish target | Existing MongoDB + change streams |
| **WP8** | Typesense schema update: add DFL fields (visibility, status, topics, orcs) + auto-embedding on document_chunks | Existing collections.js |
| **WP9** | VLM fallback: configure Azure OpenAI endpoint in docling-service for low-confidence pages, enable `enable_remote_services=True` | docling-service + Azure subscription |

---

## Cost Comparison

| Approach | Monthly Cost | One-Time ETL Cost |
|----------|-------------|-------------------|
| **This plan** (OpenShift + Docling + Typesense + rule-based) | **$0** (v1) / ~$1-3 (v2 with AI answers) | ~$15–75 (remote VLM fallback for truly degraded docs) |
| EPIC.search approach (pgvector + Azure OpenAI + Azure DI) | ~$500-2000/mo | ~$293 (Azure DI) |
| Full LLM AICT (GPT-4.1-nano per document) | ~$2/mo at 50 docs/day | ~$6.50 (65K docs × $0.0001) |

> **Pricing basis** (May 2026): GPT-4.1-nano: $0.10/1M input + $0.40/1M output tokens. GPT-4.1-mini: $0.40/1M input + $1.60/1M output tokens. Granite-Docling-258M: $0 (local CPU). OpenShift: $0. Docling: $0 (MIT license). Azure DI Layout (upgrade path): $10/1K pages.
