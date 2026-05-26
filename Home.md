# DEMI — Digital Ecosystem Modernization Initiative

Architecture documentation for BC EAO's Digital File Library (DFL) and AI Classifier Tool (AICT).

## Key Decision

**Extend the existing Eagle ecosystem** (eagle-api + Typesense) rather than adopting EPIC.search's multi-service architecture. Same capabilities, fewer moving parts.

## Architecture Summary

```
eagle-api (Node.js/Express) in OpenShift (free) — extended with:
├── OCR: Tesseract 5 (in-pod, free) + Azure Document Intelligence API (fallback)
├── Text extraction: pdf-parse + mammoth + xlsx + mailparser
├── Classification: Rule-based keyword scoring (no LLM)
├── Search: Typesense 30.x (keyword + semantic + faceted)
├── AI answers: Typesense built-in Conversational Search/RAG (user-triggered, Azure OpenAI)
├── Security: allowed_roles filter injection (already working)
└── Sync: MongoDB Change Streams → Typesense (already working)
```

## Documentation

| Document | Purpose |
|----------|---------|
| [[Architecture Overview|Architecture-Overview]] | Master plan — Typesense-first, extend eagle-api |
| [[OCR Pipeline|OCR-Pipeline]] | OCR + text extraction detailed design |
| [[Eagle vs EPIC.search|Eagle-vs-EPIC-Search]] | Capability comparison — why Eagle is the better fit |
| [[ADR-001: Typesense|ADR-001-Typesense-for-DFL-Search]] | ADR: Typesense as unified search engine |
| [[ADR-002: Async Processing|ADR-002-Async-Processing-MongoDB-Queue]] | ADR: MongoDB-based async job queue |
| [[ADR-003: Classification|ADR-003-Rule-Based-Classification]] | ADR: No-LLM classification in v1 |
| [[Implementation Proposal|Implementation-Proposal]] | Costs, hosting, work packages |

## Source Briefs

In `briefs/`:
- `Developer Brief - Digital File Library - APR 2026 2.docx`
- `Developer Brief - AI Classifier Tool - APR 2026 3.docx`
- `Developer Brief - EPIC.system Integration - APR 2026 1.docx`
- `Context Based Tags in the DFL.vsdx`

## Cost

| Component | Monthly | Notes |
|-----------|---------|-------|
| OpenShift (all infra) | $0 | Free for team — Typesense, MongoDB, ClamAV, S3, Tesseract all run here |
| Conversational Search (optional v2) | ~$2-11 | GPT-4o-mini at $0.001/query, only when user triggers |
| Azure Doc Intelligence (optional) | $0 | Only used if Tesseract fails on complex scans |
| Classification | $0 | Rule-based, no LLM |
| **Total** | **$0–11** | vs $500-2000/mo for EPIC.search approach |

> **Pricing sources** (May 2026): GPT-4o-mini: $0.15/1M input, $0.60/1M output tokens. Azure Document Intelligence Read: $1.50/1K pages.

## Related Repositories

| Repo | Role |
|------|------|
| [eagle-api](https://github.com/bcgov/eagle-api) | Backend — extends with DFL features |
| [eagle-admin](https://github.com/bcgov/eagle-admin) | Staff UI — search + upload + metadata review |
| [eagle-public](https://github.com/bcgov/eagle-public) | Public UI — document search |
| [EPIC.search](/root/repos/EPIC.search) | Reference — OCR patterns salvageable, architecture not adopted |
