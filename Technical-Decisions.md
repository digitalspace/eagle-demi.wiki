# Technical Decisions

Research-backed decisions for DEMI implementation. Each decision includes evidence, options analysis, and a recommendation.

---

## Decision 1: OCR Strategy

### Context

~30% of the 65,000 legacy EPIC documents are scanned (image-only PDFs). Text must be extracted to make them searchable.

### Research Findings

**Tesseract.js (v5, WASM)**:
- Provides per-word `confidence` scores (0–100)
- Configurable: `--oem 3 --psm 1` (LSTM engine + auto page segmentation)
- Runs in Node.js worker threads (no external binary needed with tesseract.js)
- OR install `tesseract-ocr` system package (~50MB) and shell out — faster for batch
- Handles: typed text on clean backgrounds, standard layouts
- Struggles with: handwriting, multi-column, degraded/faded, tables, rotated text
- **Free, local, no network calls**

**Azure Document Intelligence v4.0 (Read model)**:
- Per-word `confidence` scores in response
- Detects handwriting (`isHandwritten: true` with confidence)
- Extracts paragraphs with bounding polygons
- Can produce **searchable PDFs** (text overlay) at no extra cost
- Supports: PDF, DOCX, XLSX, PPTX, HTML, images (up to 2000 pages per call)
- Input limits: 500MB (paid tier), min 50×50px, min 12px text height at 1024×768
- **$1.50/1,000 pages** (Read model, pay-as-you-go)
- Free tier: 500 pages/month

### Decision

**Tesseract-first with confidence-based fallback to Azure DI.**

```
Tesseract OCR → confidence score per page
  ├── confidence ≥ 70% → accept text, done
  └── confidence < 70% → route to Azure DI
```

### Rationale

1. Tesseract handles ~90% of typed documents adequately (clean scans, single column)
2. Tesseract.js returns confidence — we can detect when it fails without human review
3. Azure DI only called for genuinely difficult pages — keeps costs near zero
4. Azure DI's searchable PDF feature could be used to permanently upgrade scanned PDFs

### Cost Estimate (ETL of 65K docs)

| Scenario | Pages Through Azure DI | One-Time Cost |
|----------|----------------------|---------------|
| Only low-confidence pages (~10%) | ~19,500 | ~$29 |
| All scanned pages (no Tesseract) | ~195,000 | ~$293 |
| Tesseract-only (no fallback) | 0 | $0 |

**Recommendation**: Start with Tesseract-only for ETL. Track confidence scores. If >5% of pages have confidence <50%, enable Azure DI fallback for those specific pages.

> **Note**: Decision 7 (Docling) supersedes the OCR strategy for production. Docling uses **RapidOCR** internally (configurable via `DOCLING_SERVE_DEFAULT_OCR_ENGINE`) + VLM fallback for degraded pages. Azure DI Read remains a potential upgrade path but is not the primary fallback.

### Implementation Notes

- Docling uses `rapidocr` backend (faster than Tesseract for our workloads and less prone to hanging).
- Store confidence scores in document metadata for quality auditing.
- VLM fallback (Granite-Docling → GPT-4.1-mini) replaces Azure DI Read as primary degraded-page strategy.
- Documents still below confidence threshold after remote VLM are flagged (`low_confidence: true`) for manual review.

---

## Decision 2: Conversational Search Architecture

### Context

Users want to ask natural-language questions about documents and get sourced answers. This is a v2 feature — not blocking DFL launch.

### Research Findings

**Typesense Conversational Search (v30.x)**:
- Built into Typesense — one API call to configure
- Supports: OpenAI, Azure OpenAI, Google Gemini, vLLM, Cloudflare
- `max_bytes`: controls how much retrieved context goes to LLM (default 16384 = ~4000 tokens)
- `system_prompt`: constrains LLM to only answer from provided context
- `history_collection`: stores conversation history in a Typesense collection (auto-managed)
- `ttl`: auto-deletes conversations after N seconds (default 86400 = 24h)
- Search query + conversation model = Typesense handles retrieval → context assembly → LLM call → response

**What this means**: Zero custom RAG code needed. No Python. No vector database. No orchestration service. Just configure and query.

### Decision

**Use Typesense built-in Conversational Search with Azure OpenAI (GPT-4.1-nano).**

### Configuration (entire implementation)

```json
POST /conversations/models
{
  "id": "dfl-assistant",
  "model_name": "azure/gpt-4.1-nano",
  "api_key": "${AZURE_OPENAI_API_KEY}",
  "url": "https://${RESOURCE}.openai.azure.com/openai/deployments/${DEPLOYMENT}/chat/completions?api-version=2024-02-15-preview",
  "history_collection": "dfl_conversations",
  "system_prompt": "You are a document assistant for BC Environmental Assessment Office. Answer ONLY using the provided context from official EA documents. If the context does not contain the answer, say so explicitly. Always cite the document name and page number.",
  "max_bytes": 16384,
  "ttl": 86400
}
```

Then search with conversation:
```json
POST /multi_search
{
  "searches": [{
    "collection": "document_chunks",
    "q": "what are the fish habitat requirements for the Ajax mine?",
    "query_by": "content",
    "conversation": true,
    "conversation_model_id": "dfl-assistant"
  }]
}
```

### Cost Model

| Usage Level | Queries/Day | Monthly Cost |
|-------------|-------------|--------------|
| Light (early adoption) | 20 | ~$0.13 |
| Moderate (staff daily use) | 100 | ~$0.63 |
| Heavy (power users + public) | 500 | ~$3.15 |

Per-query cost: ~$0.0005 (4,250 input tokens × $0.10/1M + 500 output tokens × $0.40/1M)

### Rationale

1. Zero custom code — Typesense manages the entire RAG pipeline
2. Anti-hallucination by design — system prompt + source documents always returned
3. History auto-managed with TTL — no cleanup code needed
4. Azure OpenAI (not raw OpenAI) — keeps data in compliant Azure region
5. Can swap model later (vLLM self-hosted, Gemini, etc.) by updating one config object

### Timing Recommendation

Ship as v2 AFTER core DFL (search + upload + classify) is proven. Conversational search is 1 config call — it can be enabled any time after `document_chunks` collection has embeddings.

---

## Decision 3: Embedding Strategy for Semantic Search

### Context

Keyword search works for known terms. Staff also need "find documents like this one" and "search by meaning not exact words."

### Research Findings

**Typesense `ts/e5-small`**:
- Built-in embedding model, runs inside Typesense process
- ~33M parameters, 384 dimensions
- Embeddings generated automatically on document index/update
- No external API calls, no GPU needed
- Quality: good for English document similarity (not SOTA but adequate for retrieval)

**Configuration** (schema-level, one-time):
```json
{
  "name": "embedding",
  "type": "float[]",
  "embed": {
    "from": ["content"],
    "model_config": {
      "model_name": "ts/e5-small"
    }
  }
}
```

### Decision

**Enable `ts/e5-small` auto-embedding on `document_chunks.content`.**

### Rationale

1. $0/query, $0/document — embeddings computed locally
2. Zero infrastructure — no separate embedding service
3. Enables semantic search, "more like this", and provides retrieval for conversational search
4. If quality insufficient: can upgrade to larger model (`ts/all-MiniLM-L6-v2`) or external embeddings later — schema change only

### Trade-offs

| Factor | `ts/e5-small` | External (Azure OpenAI embeddings) |
|--------|---------------|-------------------------------------|
| Cost | $0 | ~$0.0001/chunk |
| Latency | Local (fast) | Network round-trip |
| Quality | Good (adequate for retrieval) | Better (text-embedding-3-small) |
| Dependencies | None | Azure API key + network |
| Indexing speed | Limited by CPU | Limited by API rate limits |

For 65K documents × ~10 chunks = 650K embeddings. With `ts/e5-small`: computed during indexing at ~100 chunks/sec on 2 CPU cores = ~2 hours total. Acceptable for a one-time ETL.

---

## Decision 4: Document Model Extension

### Context

The existing eagle-api `Document` model has: filename, URL, extension, size, mime, read/write/delete arrays, project reference, type, description, keywords, dates.

DFL needs: visibility levels, classification metadata, hold workflow state, AICT suggestions.

### Decision

**Extend existing model with new fields. Do NOT create a new collection.**

### Fields to Add

```javascript
// DFL workflow
holdState:           { type: String, enum: ['staged', 'admitted'], default: 'admitted' },
holdCompletedBy:     { type: ObjectId, ref: 'User' },
holdCompletedDate:   Date,
visibility:          { type: String, enum: ['team', 'eao', 'idir', 'public'], default: 'team' },

// Classification (confirmed by human)
classification: {
  documentType:      { type: String, default: '' },
  topics:           [{ type: String }],
  orcsCode:          { type: String, default: '' },
  retentionClass:    { type: String, default: '' },
},

// AICT suggestions (auto-generated)
aictSuggestions: {
  documentType:     [{ name: String, confidence: Number }],
  topics:           [{ name: String, confidence: Number }],
  orcsCode:         [{ code: String, confidence: Number }],
},
aictProcessedDate:   Date,

// Content extraction status
contentExtracted:    { type: Boolean, default: false },
contentPageCount:    { type: Number },
contentExtractionError: { type: String },
ocrConfidence:       { type: Number },  // Average confidence (0-100)
ocrMethod:           { type: String, enum: ['native', 'tesseract', 'granite-vlm', 'gpt4-vlm', 'none'] },
lowConfidence:       { type: Boolean, default: false },  // True if confidence still low after all fallbacks
```

### Rationale

1. Existing documents get `holdState: 'admitted'` by default — backward compatible
2. `contentExtracted` and `ocrConfidence` already partially exist in current schema (from typesense-sync)
3. `visibility` maps cleanly to existing `allowed_roles` proxy logic
4. No migration needed — MongoDB is schemaless; new fields appear on new/updated documents

---

## Decision 5: Classification Approach

### Context

Documents need metadata: type, topics, ORCS code. Must suggest values automatically so staff don't start from blank.

### Decision

**Rule-based keyword scoring (v1). Typesense embedding similarity as upgrade path (v1.5). LLM only if both fail (v2+).**

### Scoring Algorithm

```
For each vocabulary entry:
  score = Σ (keyword matches × weight)
  where: high-confidence keywords = ×10, medium = ×3, low = ×1

Return top-3 entries sorted by score.
Confidence = top_score / (top_score + second_score) [normalized 0-1]
```

### Upgrade Path

| Stage | Method | Cost | When |
|-------|--------|------|------|
| v1 | Keyword scoring against YAML vocabularies | $0 | Launch |
| v1.5 | Typesense `ts/e5-small` embedding centroids | $0 | If keyword accuracy <60% |
| v2 | GPT-4.1-nano for low-confidence docs only | ~$0.0001/doc | If embedding accuracy <70% |

### Rationale

1. Human reviews ALL classifications anyway (Metadata Hold) — 70% accuracy is fine for suggestions
2. Keyword scoring is deterministic, explainable, debuggable
3. Embedding similarity is the natural next step since embeddings are already computed for search
4. LLM classification is cheap ($0.0004/doc) but introduces external dependency — defer until proven needed

---

## ~~Decision 6: Text Extraction Libraries~~ (Superseded by Decision 7)

Original plan was multiple Node.js libraries (pdf-parse, mammoth, xlsx, mailparser, tesseract.js). **Replaced by Docling microservice** which handles all formats in one unified pipeline with better quality (ML table extraction, layout understanding, built-in chunking).

Kept as historical context — do not implement.

---

## Decision 7: Document Processing Pipeline (Docling)

### Context

Decision 6 uses multiple Node.js libraries (pdf-parse, mammoth, xlsx, mailparser, tesseract.js) — each handling one format with varying quality. Table extraction is weak. Chunking for search indexing must be built custom. Layout understanding (reading order, columns, headers) is nonexistent.

### Research Findings

**Docling (IBM / LF AI & Data Foundation, MIT license, v2.95, 60k+ stars)**:
- Python library that parses documents into a unified `DoclingDocument` structured format
- Runs entirely local — no external API calls, air-gap capable
- **Supported formats**: PDF, DOCX, PPTX, XLSX, HTML, images (PNG/TIFF/JPEG), LaTeX, CSV, plain text, email, audio (ASR), XBRL
- **PDF layout understanding**: reading order, multi-column detection, table structure, code blocks, formulas, image classification
- **Table extraction**: ML-based TableFormer model — dramatically better than any Node.js library
- **OCR backends**: Pluggable — Tesseract CLI, EasyOCR, RapidOCR, SuryaOCR (choose per deployment)
- **Confidence scores**: Per-element confidence built into pipeline
- **Chunking**: Built-in `HierarchicalChunker` and `HybridChunker` — produces RAG-optimized chunks ready for Typesense indexing
- **Export**: Markdown, JSON, HTML, YAML, DocTags
- **Enrichments**: PII detection/obfuscation, formula understanding, image annotation
- **Vision Language Model support**: GraniteDocling (258M param) for complex layouts
- **MCP server**: Built-in, for agentic integration
- **Integrations**: LangChain, LlamaIndex, Haystack, CrewAI, spaCy

**Deployment model**: Runs as a microservice in OpenShift. We use the **RQ (Redis Queue)** execution mode to decouple the API from the heavy extraction tasks. `eagle-api` splits large PDFs into **10-page batches** and POSTs them to the Docling API. The API enqueues the batches into Redis. A pool of `docling-serve-worker` pods picks them up. **KEDA** autoscales the workers based on the Redis queue length. This prevents timeouts on massive legacy documents and ensures stable memory usage.

**Dual-mode operation (no GPU required on OpenShift)**:

| Mode | Runs Where | GPU? | Use Case |
|------|-----------|------|----------|
| Standard pipeline | OpenShift pod (CPU-only) | No | 90% of documents — born-digital PDF, DOCX, XLSX, scans with clear text |
| Local VLM (Granite-Docling-258M) | OpenShift pod (CPU-only) | No | 8% — complex layouts, multi-column, degraded scans |
| Remote VLM fallback via Azure OpenAI | Azure cloud (remote) | Azure's GPU | 2% — pages where local VLM confidence still below threshold |

The standard pipeline handles layout, OCR (Tesseract CLI), and TableFormer entirely on CPU. Docling explicitly supports `AcceleratorDevice.CPU` and `use_gpu=False`. For the rare documents where standard pipeline confidence is low, Docling first routes to **Granite-Docling-258M** (IBM's purpose-built document VLM, 258M parameters, runs on CPU via the `granite_docling` preset). If Granite confidence remains below threshold, Docling's `ApiVlmOptions` calls **Azure OpenAI GPT-4.1-mini** vision as a remote fallback — GPU computation happens in Azure, not on our cluster.

> **Upgrade path**: Azure Document Intelligence Layout ($10/1K pages) could replace GPT-4.1-mini as the remote fallback if purpose-built table/figure extraction accuracy is needed. It provides per-cell confidence, bounding polygons, Markdown output with HTML tables, and automatic figure cropping.

**Resource requirements**:
- Base: ~512MB RAM, ~1GB disk (models)
- With TableFormer: ~1–2GB RAM
- CPU-only — no GPU needed at all (Azure handles vision when needed)
- Scales horizontally — multiple replicas for ETL burst

### Decision

**Deploy Docling as a dedicated microservice in OpenShift. Replaces the multi-library Node.js approach (Decision 6).**

### Architecture

```
eagle-api (Node.js)                    docling-service (Python, CPU-only)
    │                                       │
    │  POST /extract                        │
    │  Content-Type: multipart/form-data    │
    ├──────────────────────────────────────►│
    │                                       │ ← Standard pipeline (CPU):
    │                                       │   layout → OCR → tables → chunk
    │                                       │
    │                                       │   confidence < threshold?
    │                                       │     ├─► Granite-Docling-258M (local, CPU)
    │                                       │     │   confidence still low?
    │                                       │     └─► Remote VLM fallback
    │                                       │         POST to Azure GPT-4.1-mini vision
    │                                       │         GPU is Azure's problem
    │  200 OK                               │
    │  { chunks: [...], metadata: {...} }   │
    │◄──────────────────────────────────────┤
    │                                       │
    ▼                                       │
 Typesense (index chunks)                   │
```

### API Contract (docling-service)

```
POST /extract
  Body: multipart/form-data (file binary)
  Query: ?chunking=hierarchical&ocr=tesseract&vlm_fallback=true

Response:
{
  "metadata": {
    "format": "pdf",
    "pages": 42,
    "confidence": 0.87,
    "tables_detected": 3,
    "has_handwriting": false,
    "pipeline_used": "standard",       // or "vlm" if fallback triggered
    "vlm_pages": []                    // page numbers processed by VLM
  },
  "chunks": [
    { "text": "...", "heading": "Section 1.2", "page": 3, "type": "paragraph" },
    { "text": "...", "heading": "Table 4", "page": 7, "type": "table" }
  ],
  "full_text": "...",
  "markdown": "..."
}
```

### Dual-Mode Configuration (Python)

```python
from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import (
    PdfPipelineOptions,
    TesseractCliOcrOptions,
    VlmPipelineOptions,
)
from docling.datamodel.pipeline_options_vlm_model import ApiVlmOptions, ResponseFormat
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.pipeline.vlm_pipeline import VlmPipeline

# Mode 1: Standard pipeline (CPU, no external calls)
standard_options = PdfPipelineOptions()
standard_options.accelerator_options = AcceleratorOptions(
    num_threads=8, device=AcceleratorDevice.CPU
)
standard_options.do_ocr = True
standard_options.ocr_options = TesseractCliOcrOptions(force_full_page_ocr=False)
standard_options.do_table_structure = True

standard_converter = DocumentConverter(
    format_options={
        InputFormat.PDF: PdfFormatOption(pipeline_options=standard_options)
    }
)

# Mode 2: VLM fallback via Azure OpenAI (for low-confidence pages)
vlm_opts = ApiVlmOptions(
    url=f"{AZURE_OPENAI_ENDPOINT}/openai/deployments/gpt-4.1-mini/chat/completions?api-version=2024-12-01-preview",
    params=dict(model="gpt-4.1-mini", max_tokens=4096),
    headers={"api-key": AZURE_OPENAI_API_KEY},
    prompt="Convert this page to docling.",
    response_format=ResponseFormat.DOCTAGS,
    timeout=120,
)
vlm_pipeline_options = VlmPipelineOptions(
    vlm_options=vlm_opts,
    generate_page_images=True,
    enable_remote_services=True,
)

vlm_converter = DocumentConverter(
    format_options={
        InputFormat.PDF: PdfFormatOption(
            pipeline_cls=VlmPipeline,
            pipeline_options=vlm_pipeline_options,
        )
    }
)
```

### Rationale

1. **Single tool replaces 6 libraries** — pdf-parse, mammoth, xlsx, mailparser, pptx-parser, tesseract.js all superseded
2. **ML-quality extraction** — TableFormer handles merged cells/spanning headers; layout analysis provides reading order and multi-column detection
3. **Built-in RAG chunking** — HierarchicalChunker segments by document structure, no custom code
4. **$0 cost, CPU-only** — MIT license, runs in OpenShift; VLM offloads GPU to Azure only when needed (~2% of pages)
5. **Confidence routing** — per-element scores enable automatic two-tier VLM fallback (Granite local → GPT-4.1-mini remote)
6. **Independent scaling** — microservice deploys/scales separately from eagle-api

### Deployment (OpenShift)

```yaml
# helm values (docling-service)
image: ghcr.io/docling-project/docling-serve:latest  # or custom Dockerfile
resources:
  requests:
    cpu: 500m
    memory: 1Gi
  limits:
    cpu: 2000m
    memory: 2Gi
replicas: 1        # scale to 3+ during ETL batch
service:
  port: 8080
healthCheck:
  path: /health
```

### Migration from Decision 6

Decision 6 (Node.js libraries) is **superseded**. Phased approach:

1. Deploy docling-service pod, validate against sample documents
2. eagle-api calls docling-service instead of in-process extraction
3. Remove pdf-parse, mammoth, xlsx, mailparser, tesseract.js from eagle-api
4. ETL batch: scale docling replicas, process 65K legacy docs

### Cost Estimate

| Item | Cost |
|------|------|
| Software | $0 (MIT license) |
| OpenShift resources | $0 (existing cluster, CPU-only) |
| Standard + local VLM (~98% of docs) | $0 (fully local) |
| Remote VLM fallback via Azure OpenAI (~2% of docs) | ~$0.003/page (GPT-4.1-mini vision) |
| ETL one-time (65K docs, ~2% remote VLM) | ~$15–75 |

**Daily operation**: Standard pipeline + Granite-Docling-258M handle ~98% at $0. Remote VLM only triggers for pages where both local methods fail — expected ~2% of new uploads.

---

## Decision 8: GIS Static Asset Architecture & Topological Simplification

### Context

Loading 160 Municipalities, 28 Regional Districts, and 93 Electoral District shapefiles dynamically from live B.C. OpenMaps WFS endpoints created latency overhead (3–8s per layer download) and hit severe Azure App Service / WFS rate limits. Initial naive downsampling caused polygon decoupling, resulting in overlapping shapes and missing slivers/gaps on the Leaflet map.

### Research Findings & GIS Best Practices

1. **Topological Arc Network vs. Individual Polygon Downsampling**:
   - Downsampling coordinate points on individual polygons independently breaks shared boundaries because neighboring polygons store shared edges in reverse vertex order.
   - **Mapshaper (Visvalingam-Whyatt algorithm)** converts GeoJSON features into a shared topological arc graph (`-clean -simplify visvalingam keep-shapes`).
   - Shared borders are simplified **once** along shared arcs, guaranteeing **zero overlaps, zero gaps (slivers), and 100% coincident borders**.

2. **Static Asset Pre-Generation**:
   - Serving pre-simplified GeoJSON assets (`regional_districts.geojson`, `municipalities.geojson`, `electoral_districts.geojson`) directly from Angular `frontend/public/assets/geojson/` reduces load times from 5,000ms to < 30ms.
   - Asset sizes are optimized: Municipalities (552 KB), Regional Districts (1.1 MB), Electoral Districts (1.3 MB).

3. **UX & Zoom Independence**:
   - Environmental Regions (`'regions'`) are set active by default (`activeBoundaryLayers = ['regions']`).
   - Artificial zoom gating (previously hiding municipalities at zoom ≤ 6) was removed. Canvas-rendered static topological shapes render smoothly across all zoom levels.

### Decision

**Use Mapshaper topological simplification script (`scripts/export-topological-boundaries.js`) to generate static frontend GeoJSON boundary assets.**

---

## Summary Table

| # | Decision | Choice | Cost | Risk Level |
|---|----------|--------|------|------------|
| 1 | OCR Strategy | Tesseract-first, Azure DI fallback on low confidence | $0–29 one-time | Low |
| 2 | Conversational Search | Typesense built-in + Azure OpenAI GPT-4.1-nano | $0–3/mo | Low (v2, optional) |
| 3 | Embeddings | Typesense `ts/e5-small` auto-embed | $0 | Low |
| 4 | Document Model | Extend existing with new fields | $0 | Low (backward compatible) |
| 5 | Classification | Rule-based → embedding → LLM (tiered) | $0 (v1) | Medium (accuracy TBD) |
| 6 | ~~Text Extraction~~ | ~~Pure JS libraries~~ — superseded by Decision 7 | — | — |
| 7 | Document Processing | Docling microservice (CPU standard + Granite-Docling-258M local VLM + Azure OpenAI GPT-4.1-mini remote fallback) | $0 daily / ~$15–75 ETL | Low |
| 8 | GIS Boundary Layers | Static pre-rendered Mapshaper topological GeoJSON assets with zero overlaps/gaps | $0 | Low |

**Total risk**: Low. Every decision has a fallback path. No irreversible choices.
