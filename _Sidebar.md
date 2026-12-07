## DEMI Wiki

**[Home](Home)**

### Current system

- [Environment Reality & Gotchas](Environment-Reality-and-Operational-Gotchas)
- [Architecture](Architecture)
- [Seeding](Seeding) — filling Cosmos from Track and Eagle
- [Frontend](Frontend) — React shell: screens, routes, sign-in gate
- [Workplans Screen](Workplans-Screen) — Overview, List, Pipeline, Lookahead and Record views of every work
- [Sources and Status](Sources-and-Status) — every source, one state
- [Search & Retrieval](Search-and-Retrieval) — overview
- [Search Index Reference](Search-Index-Reference)
- [Search Query Construction](Search-Query-Construction)
- [Deep Search Queries](Deep-Search-Queries) — passages, chunk filters, degraded modes
- [Native List Reads](Native-List-Reads) — native list endpoints and mirror list reads
- [Chunk Parent Fields](Chunk-Parent-Fields) — parent fields copied onto chunks
- [Chunk Parent-Field Backfill](Chunk-Parent-Field-Backfill) — roll the fields out, repair
- [Search Measurements](Search-Measurements)
- [Extraction Pipeline](Extraction-Pipeline)
- [Extraction Quality](Extraction-Quality) — coverage, word-joining, tiling
- [Identity Model](Identity-Model) — which id means what
- [Centre Access Model](Centre-Access-Model) — eagle-centre users, routes, access levels, service inventory
- [Attribute-Level Access](Attribute-Level-Access) — field-visibility levels, catalog
  - [Access Checks and Credentials](Access-Checks-and-Credentials) — simulate, `/api/me`, grants
- [Sync Architecture](Sync-Architecture) — how records get in
- [Eagle Mirror Reference](Eagle-Mirror-Reference) — mirrored kinds, refusals, drift classes
- [ENGAGE Rows Reference](ENGAGE-Rows-Reference) — ENGAGE-owned comment periods, reconcile
- [Public-Read Backfill](Public-Read-Backfill) — filling and repairing the mirror containers
- [Short Links](Short-Links) — `/s/{code}` redirect and `/api/links`
- [Recent Uploads](Recent-Uploads) — `/api/documents/recent-uploads`, eagle-public homepage panel
- [Reports](Reports) — comment export and BCGW CSV reads
- [User Data](User-Data) — saved map areas, preferences, `/me` routes
- [Bulk Download](Bulk-Download) — `/api/bulk-downloads`, zip jobs
- [Bulk Download: Operations](Bulk-Download-Operations) — enable, poison-queue runbook
- [Document Intake](Document-Intake) — upload link, malware scan, release
- [Connecting an Application to DEMI](Connecting-an-Application-to-DEMI)

### Azure

- [Azure Environments](Azure-Environments)
- [API Gateway](API-Gateway) — APIM, Front Door edge secret, caller IP
- [Document Backup](Document-Backup) — archive copy of originals, run and check
- [Document Backup: Revert and Drill](Document-Backup-Restore) — put documents back from the archive
- [PDF Titles](PDF-Titles) — public name written into stored PDFs, run, restore
- [Secret Sync](Secret-Sync) — Key Vault, secret-sync Function app, required names
- [Operating DEMI in Azure](Operating-DEMI-in-Azure) — deploy, verify
  - [Deploying DEMI Infrastructure](Deploying-DEMI-Infrastructure) — `infra.yaml`, layers, preflight
  - [Operating the DEMI Data Plane](Operating-DEMI-Data-Plane) — devbox access, probes, audit and cost reads
  - [Edge ban detector](Edge-Ban-Detector) — hourly timer, modes, kill switch, soak and promote
- [CI Workflows](CI-Workflows) — every GitHub Actions workflow, trigger, identity, roles
  - [CI Deploy Workflows](CI-Deploy-Workflows) — eagle-demi staging and production deploys
- [Release Process](Release-Process) — cutting, tagging, shipping and rolling back a version
- [Runbook: Search Outage](https://github.com/digitalspace/eagle-demi/blob/main/docs/runbook-search-outage.md) — index/app schema drift, diagnose, fix, roll back
- [Runbook: Re-seed Test from Prod](Runbook-Test-Reseed-from-Prod) — refill test DEMI for a demo, steps and rollback
- [Runbook: Re-seed Test, Manual Commands](Runbook-Test-Reseed-Manual-Commands) — the hand-run commands for each step
- [BC Gov Landing Zone](BC-Gov-Azure-Landing-Zone)

### Domain

- [Business Rules](Business-Rules)
- [EPIC.search Business Rules](EPIC-Search-Business-Rules) — where DEMI differs from EPIC.search

### ADRs

- [001: Typesense for DFL Search](ADR-001-Typesense-for-DFL-Search) — superseded
- [002: Async Processing (MongoDB Queue)](ADR-002-Async-Processing-MongoDB-Queue) — superseded
- [003: Rule-Based Classification](ADR-003-Rule-Based-Classification)
- [004: Read ACL Authorization Model](ADR-004-Read-ACL-Authorization-Model)
- [005: Cosmos Full-Text Search Ruled Out](ADR-005-Cosmos-Full-Text-Search-Ruled-Out) — rejected
- [006: AI Summarization over BM25](ADR-006-AI-Summarization-over-BM25)
- [007: Service-to-Service Credentials](ADR-007-Service-to-Service-Credentials)
- [008: Audit and Usage Analytics Store](ADR-008-Audit-and-Usage-Analytics-Store)
- [009: Track Feed](ADR-009-Track-Feed)
- [010: Attribute-Level Access Control](ADR-010-Attribute-Level-Access-Control)
- [011: Public Read Surface](ADR-011-Public-Read-Surface)
- [012: Public Config Surface](ADR-012-Public-Config-Surface)
- [013: Stored Project Summaries](ADR-013-Stored-Project-Summaries) — proposed
- [014: Sync-out to Eagle](ADR-014-Sync-Out)
- [015: Malware scanning on intake](ADR-015-Malware-Scanning-on-Intake)

### Reference (frozen)

- [Developer Brief: Digital File Library](Developer-Brief-Digital-File-Library)
- [Developer Brief: AI Classifier Tool](Developer-Brief-AI-Classifier-Tool)
- [Developer Brief: EPIC System Integration](Developer-Brief-EPIC-System-Integration)
- [Managing Government Information Policy 2022](Managing-Government-Information-Policy-2022)
- [Guidelines on Documenting Government Decisions 2019](Guidelines-on-Documenting-Government-Decisions-2019)
- [AICT Guidelines](AICT-Guidelines)
- [Per-Document Data Format](Per-Document-Data-Format)
- [Per-Document Generator](Per-Document-Generator)
- [Document Types Draft](Document-Types-Draft)
- [DFL Reference Metadata](DFL-Reference-Metadata)
- [Act and Legislation Full Text](Act-Legislation-Full-Text)
- [ORCS Filing Reference Sheet](ORCS-Filing-Reference-Sheet)

### Related

- [eagle-api](https://github.com/bcgov/eagle-api)
- [eagle-admin](https://github.com/bcgov/eagle-admin)
- [eagle-public](https://github.com/bcgov/eagle-public)
- [Eagle Dev Guides Wiki](https://github.com/bcgov/eagle-dev-guides/wiki)
