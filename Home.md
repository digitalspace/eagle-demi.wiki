# DEMI — Digital Ecosystem Modernization Initiative

Architecture documentation for BC EAO's Digital File Library (DFL) and AI Classifier Tool (AICT).

## Key Decision

**Standalone Master Registry & Search Architecture**: Establish `eagle-demi` as a standalone, central data hub housing **demi-api** (the master directory of truth for projects, documents, and boundaries) and an embedded Angular intake frontend. It runs its own background **Typesense sync stream daemon** and coordinates async document processing via **docling-serve** (Python extraction service) and **eagle-demi-worker**. Other EPIC frontends (like `eagle-public` and `eagle-admin`) consume cached, read-only read replicas via **eagle-api** synced through webhooks.

## Architecture Summary

```
OpenShift (free, CPU-only):
├── eagle-demi (Node.js/Express) — demi-api master database, admin upload dashboard, Typesense sync daemon
├── docling-serve (Python) — document parsing, OCR, tables, chunking (via RapidOCR)
├── eagle-demi-worker (nightly CronJob) — sequential 10-page document parsing worker
├── eagle-api (Node.js/Express) — read-only cache of projects/documents; syncs via webhooks
├── Typesense 30.x — standalone search indexing (keyword + semantic + faceted search + RAG)
├── MongoDB — central epic master collection & staging collection (Metadata Verification Hold)
├── S3 Object Storage (MinIO) — file binaries
└── ClamAV — virus scanning

Azure (pay-per-use API calls only):
├── GPT-4.1-mini vision — remote VLM fallback for degraded docs (~2%, after Granite/RapidOCR fails)
└── GPT-4.1-nano — conversational search answers (v2, user-triggered)
```


## Documentation

| Document | Purpose |
|----------|---------|
| [Project Plan](Project-Plan) | Business needs → work packages → delivery sequence |
| [Technical Decisions](Technical-Decisions) | Research-backed technology choices with evidence |
| [Architecture Overview](Architecture-Overview) | Master plan — Typesense-first, extend eagle-api |
| [OCR Pipeline](OCR-Pipeline) | OCR + text extraction detailed design |
| [Eagle vs EPIC.search](Eagle-vs-EPIC-Search) | Capability comparison — why Eagle is the better fit |
| [ADR-001: Typesense](ADR-001-Typesense-for-DFL-Search) | ADR: Typesense as unified search engine |
| [ADR-002: Async Processing](ADR-002-Async-Processing-MongoDB-Queue) | ADR: MongoDB-based async job queue |
| [ADR-003: Classification](ADR-003-Rule-Based-Classification) | ADR: No-LLM classification in v1 |
| [Implementation Proposal](Implementation-Proposal) | Costs, hosting, work packages |
| [Azure Environments](Azure-Environments) | Azure subscriptions & CLI login notes |

## Source Briefs

Converted Markdown (For AI parsing and online viewing) & Original Source:
- **Digital File Library**: [Developer-Brief-Digital-File-Library.md](briefs/Developer-Brief-Digital-File-Library.md) ([Original docx](briefs/Developer%20Brief%20-%20Digital%20File%20Library%20-%20APR%202026%202.docx))
- **AI Classifier Tool**: [Developer-Brief-AI-Classifier-Tool.md](briefs/Developer-Brief-AI-Classifier-Tool.md) ([Original docx](briefs/Developer%20Brief%20-%20AI%20Classifier%20Tool%20-%20APR%202026%203.docx))
- **EPIC System Integration**: [Developer-Brief-EPIC-System-Integration.md](briefs/Developer-Brief-EPIC-System-Integration.md) ([Original docx](briefs/Developer%20Brief%20-%20EPIC.system%20Integration%20-%20APR%202026%201.docx))
- **Context Based Tags**: [Context Based Tags in the DFL.vsdx](briefs/Context%20Based%20Tags%20in%20the%20DFL.vsdx)

## Policy Guidelines

Converted Markdown (For AI parsing and online viewing) & Original Source:
- **Documenting Decisions**: [Guidelines-on-Documenting-Government-Decisions-2019.md](policies/Guidelines-on-Documenting-Government-Decisions-2019.md) ([Original pdf](policies/Guidelines%20on%20Documenting%20Government%20Decisions%20-%202019.pdf))
- **Managing Information Policy**: [Managing-Government-Information-Policy-2022.md](policies/Managing-Government-Information-Policy-2022.md) ([Original pdf](policies/Managing%20Government%20Information%20Policy%20-%202022.pdf))

## Cost

| Component | Monthly | Notes |
|-----------|---------|-------|
| OpenShift (all infra) | $0 | Free — Typesense, MongoDB, ClamAV, S3, docling-service all run here |
| docling-service (CPU) | $0 | MIT license, CPU-only pod in OpenShift |
| VLM fallback (degraded docs) | ~$0–5 | Granite-Docling-258M local ($0) + GPT-4.1-mini remote (~2% of pages) |
| Conversational Search (optional v2) | ~$1-3 | GPT-4.1-nano at $0.0005/query, only when user triggers |
| Classification | $0 | Rule-based, no LLM |
| **Total** | **$0–3** (v1) / **$1–8** (v2) | vs $500-2000/mo for EPIC.search approach |

> **Pricing sources** (May 2026): GPT-4.1-nano: $0.10/1M input, $0.40/1M output. GPT-4.1-mini: $0.40/1M input, $1.60/1M output. Granite-Docling-258M: $0 (local CPU). Azure DI Layout (upgrade path): $10/1K pages. Docling: $0 (MIT). One-time ETL: ~$15–75.

## Related Repositories

| Repo | Role |
|------|------|
| [eagle-demi](https://github.com/digitalspace/eagle-demi) | Ingestion Registry — Dedicated upload interface & Central REST API |
| [eagle-api](https://github.com/bcgov/eagle-api) | Backend — Synchronizes read-only caches of projects/documents |
| [eagle-admin](https://github.com/bcgov/eagle-admin) | Staff UI — Internal EAO reviews (document upload functionality removed) |
| [eagle-public](https://github.com/bcgov/eagle-public) | Public UI — Citizen project and document search |
| [EPIC.search](/root/repos/EPIC.search) | Reference — OCR patterns salvageable, architecture not adopted |
