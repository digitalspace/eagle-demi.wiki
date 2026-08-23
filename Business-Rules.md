# DEMI Framework — Core Business Rules & Constraints

This document defines the core business rules and architectural constraints that must govern all ongoing and future development of the **Digital File Library (DFL)** and the **AI Classifier Tool (AICT)**.

> **ASPIRATIONAL — not implemented in code, verified 2026-08-23.** These are requirements, not a
> description of DEMI as it runs. Do not cite a BR as evidence of current behaviour.
>
> The one exception is **BR-04**, which ships as the `read[]` ACL: a record is public only when its
> `read[]` contains `public` (`src/helpers/access-sql.js`, `src/controllers/search.js:508-510`), and
> chunk visibility is derived from the parent document at query time
> (`src/controllers/search.js:757-766`). See [[ADR-004-Read-ACL-Authorization-Model]].
>
> Not implemented: the Metadata Verification Hold (BR-01), Vein tagging (BR-02), the 0-4 sensitivity
> ladder (BR-03 — DEMI has three tiers, not five), the grazing pre-pass (BR-05), the ORCS mapping
> (BR-06 — `orcsClassification` at `src/seed/transform.js:129` is a passthrough of Eagle's field,
> not a derivation), the explainability mandate (BR-07), and Act-transition assembly (BR-08/09 —
> `legislation` is likewise mirrored, not computed). Each was searched for by name in `src/`.

---

## 1. Document Lifecycle & Admission Rules

### BR-01: Metadata Verification Hold
- **Rule**: All newly uploaded or migrated documents (via `EPIC.submit` or automated EDRMS pipelines) must immediately enter a **Metadata Verification Hold** state.
- **Constraint**: During this hold, the file is physically staged in S3 storage but is **not** admitted as an official DFL file-of-record. It must remain invisible and unsearchable except by the uploader or a SuperUser.
- **Admission Trigger**: A document is formally "admitted" (becoming a file-of-record) only when an authorized operator or SuperUser reviews, corrects, and confirms its metadata.

### BR-02: Coarse-Grain Vein Tagging
- **Rule**: Upon upload, every file must immediately receive a coarse, reversible two-letter "Vein" classification handle appended as a filename suffix (e.g., `<original name> -[VV] -P.json` where `-P` stands for Pending Verification).
- **Vein Spectrum**:
  - `PT` — Project Technical Detail (bulk studies, baseline reports, plans)
  - `CP` — Certificate Proper (the core legally issued certificate itself)
  - `PE` — Public Engagement (public comments, PCP advertisements)
  - `AT` — Act Transition (requests, cross-Act notifications)
  - `OA` — Official EA Artifacts (orders, amendments, evaluations)
  - `CM` — Communication (general correspondence, letters)

---

## 2. Security & Visibility Gating Rules

### BR-03: Geoff's Sensitivity Ladder (0–4 Scale)
Document security and authorization levels must strictly align with the `0–4` sensitivity scale:

| Level | Classification Name | Access Rights / Audience Restriction |
|-------|---------------------|--------------------------------------|
| **`0`** | **Uploader Only** | Strictly restricted to the uploading account/service. |
| **`1`** | **Project Team** | Restricted to the designated EAO project team list. |
| **`2`** | **EAO-Wide** | Visible to all internal EAO staff (IDIR holders). |
| **`3`** | **TAC / Working Group** | Visible to Technical Advisory Committee and working groups. |
| **`4`** | **Government-Wide** | Visible to all BC government staff with a valid IDIR. |

### BR-04: Public Visibility Double-Gating
- **Rule**: For a DFL document to be searchable or viewable by the general public (citizens), it must pass a dual status check:
  1. The document's publishing flag must be active: `isPublished: true`.
  2. The associated parent project's publishing flag must also be active: `projectIsPublished: true`.
- **Enforcement**: Any search query from an unauthenticated public session must automatically append these filters to the Azure AI Search search execution.

---

## 3. Ingestion & Classification Rules (AICT Heuristics)

### BR-05: The Grazing Pre-pass (Volume Exclusion)
- **Rule**: High-volume, technical project documentation (e.g., baseline studies, raw appendices, environmental chapters, which constitute ~76% of files) must be identified and set aside during a preliminary "grazing" pre-pass.
- **Action**: These documents are flagged with `Project Content = YES` and bypassed from deep, detailed taxonomy and keyword-frequency analysis.
- **Objective**: Preserves system throughput and prevents resource exhaustion during bulk ETL ingestions.

### BR-06: Deterministic Document Type to ORCS Mapping
- **Rule**: Official records-management fields must use a deterministic mapping model to guarantee auditability and explainability:
  1. AICT uses keyword score thresholds to suggest a **Document Type** (e.g., "environmental assessment certificate" $\to$ Type: `EAC`).
  2. The confirmed Document Type maps 1-to-1 to an official **ORCS Classification Code** (defined by GIMO).
  3. The ORCS Code automatically dictates the **Retention Class** and disposal schedule.
- **Mapping Specifications**:
  - `EAC` (Certificate) $\to$ ORCS `15400-30` $\to$ **Permanent Archiving**
  - `AR` (Assessment Report) $\to$ ORCS `15400-20` $\to$ **7 Years Semi-Active Retention, then Archive**
  - `Process Order` $\to$ ORCS `15400-40` $\to$ **Active Life of Project**

### BR-07: AI Explainability Mandate
- **Rule**: The AICT interface must always present the rule, score weights, or keyword hits (e.g., *"Matched term 'environmental assessment certificate' 4 times"*) alongside any suggestion.
- **Consent Rule**: Autonomous final assignment of ORCS codes is strictly forbidden. Human supervisor confirmation is required before committing records-management tags.

---

## 4. Multi-Act Compliance & Timeline Rules

### BR-08: Operative Act Recovery
- **Rule**: The system must evaluate a document's creation or publication date against regulatory transition milestones to assign the correct **Operative Act** (1996, 2002, or 2018 EAA).
- **Transition Threshold**: Documents on or after the Process Order milestone (e.g., `2021-04-16` for Cariboo Gold) default to the **2018 Act**, while earlier documents operate under the **2002 Act**.

### BR-09: Project-Level Act Transition Assembly
- **Rule**: Individual documents must remain tagged under a single Operative Act. 
- **Action**: If a project spans multiple Acts (detected via transition documents like "Section 10 Order" matching with "Section 19 Order" pairs), the AICT compiles a project-level transition timeline block rather than duplicating act fields at the document level.

---

## Related

[[EPIC-Search-Business-Rules]] catalogues the ~250 business rules read out of the `EPIC.search`
codebase. **It is a validation worksheet, not adopted policy** — it carries a blank Status column
for business to mark each rule Valid / Invalid / Modify / Defer. Rules marked Valid get promoted
into this page as new `BR-` entries, keeping their `ES-` number as provenance.
