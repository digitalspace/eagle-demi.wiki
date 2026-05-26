# EPIC.search vs Eagle Ecosystem — Capability Mapping

## What EPIC.search Does (6 Components)

| Component | Function | Cost/Dependency |
|-----------|----------|-----------------|
| **search-web** | React search UI (MUI, Keycloak OIDC) | React 18, separate from Angular apps |
| **search-api** | RAG orchestrator — mode routing, LLM synthesis, S3 proxy | Flask, Azure OpenAI / Ollama |
| **search-vector-api** | Hybrid retrieval — keyword pre-filter + cosine + cross-encoder re-rank | Flask, pgvector, sentence-transformers |
| **search-model** | Self-hosted LLM (Ollama, qwen2.5:0.5b) | GPU/RAM-hungry |
| **tools/embedder** | Batch processor: S3→text→chunks→embeddings→pgvector | sentence-transformers, PyMuPDF, Tesseract, Azure DI |
| **infra/** | Azure Bicep IaC | Azure-specific |

**Total unique services**: 4 runtime + 1 batch tool + 1 IaC = separate Python stack

---

## What Eagle Ecosystem Already Has

| EPIC.search Feature | Eagle Equivalent | Status | Gap |
|---------------------|------------------|--------|-----|
| Full-text keyword search | Typesense `document_chunks.content` (indexed) | ✅ Working | None |
| Faceted search (type, project, date) | Typesense facets on `documents` + `projects` | ✅ Working | None |
| Role-based search security | `typesenseProxy.js` — `allowed_roles` filter injection | ✅ Working | None |
| PDF text extraction | `content-extract.js` + `pdf-parse` | ✅ Working | None |
| Text chunking | `chunker.js` (page-based, 4000 chars, 200 overlap) | ✅ Working | None |
| Real-time index updates | Change Stream sync (`index.js`) | ✅ Working | None |
| Full re-index (zero-downtime) | `full-sync.js` with alias swap | ✅ Working | None |
| Popularity/relevance boosting | `popularity-sync.js` (30-day clicks) | ✅ Working | None |
| Frontend search UI | eagle-public `typesense-instantsearch-adapter` | ✅ Working | None |
| Keycloak auth | eagle-api JWT validation | ✅ Working | None |
| Vector/semantic search | Typesense built-in `ts/e5-small` (commented out) | 🟡 Ready | Uncomment + enable |
| OCR (scanned PDFs) | — | ❌ Missing | Add Tesseract |
| Word/Office extraction | — | ❌ Missing | Add mammoth/xlsx |
| Tag/keyword extraction | — | ❌ Missing | Rule-based (no ML needed) |
| Cross-encoder re-ranking | — | ❌ Missing | Typesense relevance scoring sufficient |
| LLM synthesis (RAG answers) | — | ❌ Missing | **Not needed for DFL** |
| LLM mode routing (auto/agent) | — | ❌ Missing | **Not needed for DFL** |

---

## Gap Analysis: What's Actually Needed

### The One Hard Requirement: OCR

Everything else (search, facets, security, sync, chunking) already works. The **single capability gap** is extracting text from scanned documents and non-PDF formats. Once text is extracted and in Typesense, everything else follows automatically.

| What | Why It's Needed | Solution |
|------|-----------------|----------|
| **Scanned PDF → text** | ~30% of legacy docs are image-only PDFs | Tesseract 5 (free, local, add to Docker) |
| **Office formats → text** | .docx/.xlsx/.pptx in file corpus | mammoth + xlsx npm packages |
| **Email → text** | .msg files in EDRMS backlog | mailparser npm package |
| **Complex/degraded scans** | Handwriting, multi-column, tables | Azure Document Intelligence fallback (~$1.50/1K pages) |

**Total: 3-5 days of Node.js work + 50MB Docker image increase.**

### Must Have (DFL v1)

| Gap | Solution | Effort | Cost |
|-----|----------|--------|------|
| OCR for scanned PDFs | Tesseract 5 in Docker (50MB) | 2-3 days | $0 |
| Office format extraction | mammoth + xlsx + mailparser npm packages | 1-2 days | $0 |
| Semantic search | Enable `ts/e5-small` on `document_chunks.content` | 1 day | $0 |
| DFL metadata fields | Extend Document model + Typesense schema | 2-3 days | $0 |
| Document type classification | Rule-based keyword scoring against vocabulary | 3-5 days | $0 |
| Metadata Verification Hold | `holdState` field on Document + sync skip | 1-2 days | $0 |
| DFL visibility mapping | Map visibility enum → `allowed_roles` array | 1 day | $0 |

**Total new work**: ~12-17 dev days. All within eagle-api. No new services.

### Nice to Have (v2+)

| Gap | Solution | Effort | When |
|-----|----------|--------|------|
| Better OCR for complex layouts | Azure Document Intelligence fallback | 1 day | When Tesseract quality insufficient |
| Higher-quality embeddings | Upgrade to `ts/e5-base` or external model | 1 day | When search relevance metrics warrant |
| Cross-encoder re-ranking | Custom middleware in typesenseProxy.js | 3-5 days | When users report relevance issues |
| LLM-assisted search | Add query expansion via LLM before Typesense | 2-3 days | When budget allows and use case proves |

### Not Needed (EPIC.search overkill)

| Feature | Why Not Needed |
|---------|---------------|
| Separate search-web React app | eagle-public already has Typesense instant search |
| Flask API layer (search-api) | eagle-api Express handles search proxy already |
| pgvector PostgreSQL | Typesense built-in vectors. No extra DB. |
| sentence-transformers Python | Typesense `ts/e5-small` handles embedding internally |
| Ollama/LLM service | Typesense built-in Conversational Search (RAG) handles this — one config object |
| ProcessPoolExecutor batch | eagle-api's content-extract.js already handles concurrent extraction |
| Azure Bicep IaC | OpenShift Helm charts already deployed |
| Cross-encoder re-ranking | Typesense relevance scoring + popularity boosting sufficient |
| Custom RAG pipeline code | Typesense 30.x does RAG natively: retrieval → context → LLM → answer with sources |

### What Typesense Built-In RAG Gives Us (For Free*)

Typesense 30.x Conversational Search replaces EPIC.search's entire `search-api` + `search-vector-api` + `search-model` stack:

```
POST /multi_search?conversation=true&conversation_model_id=dfl-conv-model

→ Typesense retrieves relevant chunks (keyword + semantic)
→ Assembles context from top hits
→ Sends to configured LLM (Azure OpenAI / Ollama / vLLM)
→ Returns: { answer: "...", source_hits: [...] }
```

**Anti-hallucination**: System prompt constrains LLM to only answer from retrieved context. Response always includes source documents alongside AI answer. User verifies.

**Cost**: *Only when user explicitly triggers conversational mode.* Normal searches = $0. AI answers = **~$0.001/query** (GPT-4o-mini: $0.15/1M input + $0.60/1M output tokens). At 100 queries/day = ~$2.20/month.

---

## Architecture Comparison

### EPIC.search Stack (6 services, multi-language)

```mermaid
graph TB
    subgraph "EPIC.search — 6 services, 2 languages, 3 databases, ~$500-2000/mo"
        SW[search-web<br/>React]
        SA[search-api<br/>Flask + OpenAI/Ollama]
        SVA[search-vector-api<br/>Flask + pgvector]
        SM[search-model<br/>Ollama]
    end

    subgraph "Infrastructure"
        PG[(PostgreSQL + pgvector)]
        S3[(S3)]
        KC[Keycloak]
        AOAI[Azure OpenAI billing]
    end

    SW --> SA
    SA --> SVA
    SA --> SM
    SVA --> PG
    SA --> S3
    SW --> KC
```

### Eagle Stack (What to Build)

```mermaid
graph TB
    subgraph "eagle-api — 1 service extended, 1 language, ~$50/mo"
        direction TB
        subgraph "Existing"
            PROXY[Typesense Proxy + RBAC]
            SYNC[Change Stream<br/>Real-time sync]
        end
        subgraph "New"
            EXTRACT[content-extract.js extended<br/>+ Tesseract + mammoth + xlsx<br/>+ rule-based classifier]
        end
    end

    subgraph "Frontends"
        EP[eagle-public<br/>Angular]
        EA[eagle-admin<br/>Angular]
    end

    EP --> PROXY
    EA --> PROXY

    PROXY --> TS[(Typesense<br/>search)]
    SYNC --> TS
    SYNC --> MONGO[(MongoDB<br/>source)]
    EXTRACT --> MONGO
```

---

## EPIC.search Code Worth Salvaging

Despite not using EPIC.search as infrastructure, some code patterns are referenceable:

| Component | Salvageable Pattern | Where to Apply |
|-----------|--------------------|----|
| `tools/embedder/src/services/ocr/ocr_factory.py` | Factory pattern for OCR provider switching | New `ocr-factory.js` in eagle-api |
| `tools/embedder/src/services/ocr/tesseract_ocr_processor.py` | Page rendering + Tesseract per-page logic | Translate to Node.js in content-extract.js |
| `tools/embedder/src/services/tags/tags_list.py` | Predefined tag vocabulary for BC EA | Convert to YAML vocabulary file |
| `tools/embedder/src/services/data_formatter.py` | Metadata normalization patterns | Reference for transform.js extension |
| `tools/embedder/src/config/document_types.py` | Document type classification rules | Convert to YAML controlled vocabulary |

**Key difference**: We take the PATTERNS (factory, vocabulary-based classification, page-level OCR) but implement in Node.js within eagle-api. No Python service. No pgvector. No embedding model deployment.

---

## Migration Path

### Phase 1: Enable What's Already There (Week 1-2)
1. Uncomment embedding field in `collections.js` → enable `ts/e5-small` auto-embedding
2. Add DFL metadata fields to Document model
3. Extend `collections.js` Typesense schema with new facets
4. Update `transform.js` to index new fields

### Phase 2: Extend Content Extraction (Week 3-4)
1. Add Tesseract to Docker image
2. Add scanned-PDF detection heuristic to `content-extract.js`
3. Add mammoth/xlsx/mailparser extractors
4. Test against sample corpus

### Phase 3: Classification + Hold (Week 5-6)
1. Create controlled vocabulary YAML (document types, topics)
2. Implement keyword scoring classifier
3. Add `holdState` to Document model
4. Update Change Stream sync to skip staged docs
5. Wire classifier into content extraction pipeline

### Phase 4: UI + ETL (Week 7-10)
1. eagle-admin: search UI using typesense-instantsearch-adapter
2. eagle-admin: upload with hold workflow
3. eagle-admin: metadata review/confirm screen
4. Priority 1A ETL: S3 → Azure Blob migration script
5. Batch content extraction of 65K existing docs

---

## Bottom Line

**EPIC.search is a custom-built RAG platform solving a problem Typesense now solves natively.**

The only hard requirement EPIC.search has that eagle-api doesn't: **OCR for scanned PDFs** (Tesseract, 3 days of work, $0 ongoing cost).

Everything else:
- **Document retrieval** → Typesense full-text + semantic search (already working)
- **AI-powered answers** → Typesense built-in Conversational Search/RAG (one config)
- **Anti-hallucination** → Typesense returns source hits alongside AI answers; system prompt constrains LLM to context only
- **Categorization** → Typesense facets + rule-based keyword scoring
- **Security** → `allowed_roles` filter injection (already working)

Once documents are OCR'd and indexed, Typesense handles ALL search modes — keyword, semantic, faceted, and conversational AI — from a single service that's already deployed.
