# Business rules

The business sets these rules for the Digital File Library (DFL) and the AI Classifier Tool (AICT).
The page is a requirements catalogue, not a description of how DEMI runs. Do not cite a rule here as
evidence of how the code behaves.

## What the code enforces

Only BR-04 has a counterpart in `src/`: the `read[]` ACL. A record is public only when its `read[]`
holds `public`, and chunk visibility derives from the parent document at query time. Mechanism and
decision: [[Architecture]], [[ADR-004-Read-ACL-Authorization-Model]].

Every other rule is unimplemented. `orcsClassification` and `legislation` (`src/seed/transform.js`)
are copied verbatim from Eagle, not derived. DEMI has three access tiers (privileged, scoped, public),
not the five levels of BR-03.

---

## 1. Document lifecycle and admission

### BR-01: Metadata verification hold
- **Rule**: All newly uploaded or migrated documents, from `EPIC.submit` or an automated EDRMS
  pipeline, must immediately enter a **metadata verification hold** state.
- **Constraint**: During the hold the file is staged in object storage but is **not** admitted as an
  official DFL file-of-record. It stays invisible and unsearchable except to the uploader or a
  SuperUser.
- **Admission trigger**: A document is admitted, becoming a file-of-record, only when an authorized
  operator or SuperUser reviews, corrects and confirms its metadata.

### BR-02: Coarse-grain vein tagging
- **Rule**: On upload, every file must receive a coarse, reversible two-letter "vein" classification
  handle appended as a filename suffix, for example `<original name> -[VV] -P.json`, where `-P`
  means pending verification.
- **Vein spectrum**:
  - `PT` — project technical detail (bulk studies, baseline reports, plans)
  - `CP` — certificate proper (the legally issued certificate itself)
  - `PE` — public engagement (public comments, PCP advertisements)
  - `AT` — Act transition (requests, cross-Act notifications)
  - `OA` — official EA artifacts (orders, amendments, evaluations)
  - `CM` — communication (general correspondence, letters)

---

## 2. Security and visibility gating

### BR-03: Sensitivity ladder (0–4)
Document security and authorization levels must align with a 0–4 sensitivity scale:

| Level | Classification | Audience |
|-------|----------------|----------|
| `0` | Uploader only | The uploading account or service alone |
| `1` | Project team | The designated EAO project team list |
| `2` | EAO-wide | All internal EAO staff (IDIR holders) |
| `3` | TAC / working group | Technical Advisory Committee and working groups |
| `4` | Government-wide | All BC government staff with a valid IDIR |

### BR-04: Public visibility double-gating
- **Rule**: For a DFL document to be searchable or viewable by the public it must pass two checks:
  the document itself is published, and its parent project is published.
- **Enforcement**:
  - The document's `read[]` must contain `public`.
  - A project visibility change cascades into its documents' `read[]` by intersection, so a document
    cannot out-rank its parent. Publishing a document under an unpublished project is refused with 409.
  - Every search carries the caller's `read[]` predicate, which Azure AI Search evaluates with the
    match. Chunks are gated by their parent document at query time.
  - A project `PUT` ignores `read` and `isPublished`: `PUT /api/projects/:id/level` is the only
    staff route that moves a project's visibility. A re-publish restores only the documents whose
    own ACL was public.
  - A document `PUT` ignores `read`, `ownRead`, `isPublished`, `isDeleted`, `eaglePushedAt`,
    `sealedAt`, `fileSize` and the Cosmos system keys. `ownRead` is the ACL before any cascade, so
    setting it by hand would widen the document on the next cascade. Only an eagle-api push writes
    `isDeleted`.
  - A comment's `author` is level 2 with the `commentAttributed` predicate. Staff always see it, and
    the public sees it only on a comment not submitted anonymously. The Eagle Comment model has no
    email, so DEMI stores none.
  - The search index feeds the document and project lists and its indexer runs every 5 minutes on
    a `_ts` high-water mark. A visibility change is therefore written into the index directly, and
    an unpublish rewrites the document's chunks.

---

## 3. Ingestion and classification (AICT heuristics)

### BR-05: The grazing pre-pass (volume exclusion)
- **Rule**: High-volume technical project documentation — baseline studies, raw appendices,
  environmental chapters, about 76% of files — must be identified and set aside in a preliminary
  "grazing" pre-pass.
- **Action**: These documents are flagged `Project Content = YES` and skip deep taxonomy and
  keyword-frequency analysis.
- **Objective**: Preserve throughput and prevent resource exhaustion during bulk ingestion.

### BR-06: Deterministic document type to ORCS mapping
- **Rule**: Records-management fields must use a deterministic mapping so the result is auditable
  and explainable:
  1. AICT uses keyword score thresholds to suggest a **document type** — "environmental assessment
     certificate" suggests `EAC`.
  2. The confirmed document type maps one-to-one to an official **ORCS classification code**,
     defined by GIMO.
  3. The ORCS code dictates the **retention class** and disposal schedule.
- **Mapping**:
  - `EAC` (certificate) → ORCS `15400-30` → permanent archiving
  - `AR` (assessment report) → ORCS `15400-20` → 7 years semi-active retention, then archive
  - `Process Order` → ORCS `15400-40` → active life of project

### BR-07: AI explainability mandate
- **Rule**: The AICT interface must present the rule, score weights or keyword hits — for example
  "matched term 'environmental assessment certificate' 4 times" — alongside any suggestion.
- **Consent rule**: Autonomous final assignment of ORCS codes is forbidden. A human supervisor must
  confirm before records-management tags are committed.

---

## 4. Multi-Act compliance and timelines

### BR-08: Operative Act recovery
- **Rule**: The system must evaluate a document's creation or publication date against regulatory
  transition milestones to assign the correct **operative Act** — the 1996, 2002 or 2018 EAA.
- **Transition threshold**: Documents on or after the Process Order milestone — `2021-04-16` for
  Cariboo Gold — default to the 2018 Act; earlier documents operate under the 2002 Act.

### BR-09: Project-level Act transition assembly
- **Rule**: An individual document stays tagged under a single operative Act.
- **Action**: Where a project spans multiple Acts, detected through transition documents such as a
  "Section 10 Order" paired with a "Section 19 Order", AICT compiles a project-level transition
  timeline block rather than duplicating Act fields on every document.

---

## Related

[[EPIC-Search-Business-Rules]] lists where DEMI's rules differ from `EPIC.search`.
