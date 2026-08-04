# DEMI — Document Extraction & Machine Intelligence

Documentation for BC EAO's Digital File Library (DFL) and AI Classifier Tool (AICT), built in the
`eagle-demi` repository.

Dev only. There is no test or prod environment. Last reconciled against the live system 2026-08-04.

## What it is

`eagle-demi` is a standalone central data hub. `demi-api` is the master directory for projects,
documents, chunks and administrative boundaries, with an Angular intake and search frontend alongside
it. It holds a merged model across `epic.track` (authoritative for projects), `eagle` (richer
EA-process data) and NRPTI, and eventually `epic.submit`.

It runs on Azure: App Service, Cosmos DB for NoSQL, and Azure AI Search, all private-endpoint only.

## Why

Three developer briefs from April 2026 define the scope. They are the requirements source and are kept
frozen under `briefs/`.

**Digital File Library.** Staff cannot efficiently find, file or retrieve EA documents. 65,000+
documents in EPIC have limited metadata, no full-text search and no structured filing system. The
outcome wanted: documents findable in seconds, classified by type, topic and ORCS code, with
visibility controls that enforce who sees what, and a digital path forward for a 27,000-record paper
backlog.

**AI Classifier Tool.** Manual metadata entry for every upload is slow and inconsistent — staff skip
fields, use wrong categories, or leave documents untagged. The outcome wanted: automatic metadata
suggestions that staff review and confirm rather than replace, consistent across the whole corpus.

**EPIC integration.** DFL and AICT have to work with the existing EPIC platform. Note that the
original brief assumed they would live *inside* `eagle-api` on a single MongoDB; the architecture that
was actually built is a standalone service with its own database, which other EPIC frontends consume
as a read-only cache.

## Start here

| Page | What it covers |
|---|---|
| [[Environment-Reality-and-Operational-Gotchas]] | What exists in Azure right now, and the traps. Read this before trusting anything else |
| [[Architecture]] | Containers, the merge model, authorization, deletion semantics, storage |
| [[Search-and-Retrieval]] | Azure AI Search config, query construction, and the retrieval measurements |
| [[Extraction-Pipeline]] | How a PDF becomes searchable chunks |
| [[Azure-Environments]] | Subscriptions, Bicep, and what it costs |
| [[BC-Gov-Azure-Landing-Zone]] | The platform rules that block deploys |
| [[Business-Rules]] | BR-01…BR-09 — hold states, sensitivity ladder, ORCS mapping |

## Decisions

| ADR | Status |
|---|---|
| [[ADR-001-Typesense-for-DFL-Search]] | Superseded 2026-07-31 by Azure AI Search |
| [[ADR-002-Async-Processing-MongoDB-Queue]] | Superseded. Never implemented; change streams do not exist on the Cosmos Mongo API |
| [[ADR-003-Rule-Based-Classification]] | Accepted |
| [[ADR-004-Read-ACL-Authorization-Model]] | Accepted. Mechanics restated for the NoSQL API |
| [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]] | Rejected 2026-07-31 — fuzzy is a silent no-op |

## History

[[Cosmos-Migration-Record]] — the move off the MongoDB API, the Typesense removal, and the Phase 8
teardown. Closed 2026-08-04.

## Cost

Roughly 200 CAD/month against a 100 CAD budget. AI Search Basic (~74) and Defender for Cloud (~48) are
the two largest lines, and only the first is ours to control. Full breakdown in
[[Azure-Environments]].

## A note on older pages

Several pages here were written between May and July 2026 to make the case for funding DEMI, and
described a planned OpenShift, Typesense and MongoDB system rather than a built one. They were removed
on 2026-08-04 rather than corrected, since none described anything that exists. Wiki history has them
if the funding-era argument is ever needed.

Where two pages disagree, check the live system. That is what produced most of the corrections above.
