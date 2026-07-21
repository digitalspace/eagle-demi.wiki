# D - Per-Document Data Format — Schema Blueprint

## Metadata
- **File**: G - Per-Document Data Format
- **Version**: v0.9 — 2026-06-04
- **Status**: HAIRCUT IN PROGRESS 2026-06-04 — structure under revision rounds (was LOCKED 2026-06-02).

## Section: SYSTEM

### Field: File extension (internalExt) 🟡
- **Template / Sample Value**: `🔸pdf🔸 · 🔒 ETL (EPIC)`

### Field: MIME type (internalMime) 🟡
- **Template / Sample Value**: `🔸application/pdf🔸 · 🔒 ETL (EPIC)`

### Field: File size (internalSize)
- **Template / Sample Value**: `🔸13.81 MB🔸 · 🔒 ETL (EPIC)`

### Field: Original File Name (internalOriginalName)
- **Template / Sample Value**: `🔸Cariboo Gold Project Description MASTER 191024.pdf🔸 · 🔒 ETL (EPIC)`

### Field: Storage path/URL (internalURL)
- **Template / Sample Value**: `🔸/dfl/cariboo-gold/documents/0001.pdf🔸 · 🔒 ETL (EPIC)`

### Field: Source System (source_system) 🟡
- **Template / Sample Value**: `🔸EDRMS🔸 · 🔒 ETL`

### Field: Migration Note (migration_note)
- **Template / Sample Value**: `🔸Migrated on 2026-06-04 by DFLadmin from /EDRMS/EAO/Cariboo-Gold/🔸 · ✍️ OPERATOR`

### Field: Passed AV Check (passedAVCheck)
- **Template / Sample Value**: `🔸true🔸 · 🔒 ETL (EPIC)`

### Field: Uploaded (dateUploaded)
- **Template / Sample Value**: `🔸2019-10-26🔸 · 🔒 ETL (EPIC)`

### Field: Created (created_date)
- **Template / Sample Value**: `🔸2019-10-24🔸 · 🔒 ETL (EPIC)`

## Section: DFL STORAGE

### Field: DFL Document ID (dfl_document_id) 🟢
- **Template / Sample Value**: `🔸DFL-000124🔸 · 🔒 System (DFL)`

### Field: Document File Name (documentFileName)
- **Template / Sample Value**: `🔸001 - OCTOBER 26 2019 - Cariboo Gold Project Description MASTER 191024.pdf🔸 · 🔒 ETL (EPIC)`

### Field: Posted (datePosted)
- **Template / Sample Value**: `🔸2019-10-26🔸 · 🔒 ETL (EPIC)`

### Field: Updated (_updatedDate)
- **Template / Sample Value**: `🔸2019-10-26🔸 · 🔒 ETL (EPIC)`

### Field: Ingestion Date (dfl_ingestion_date) 🟢
- **Template / Sample Value**: `🔸2026-06-04🔸 · 🔒 System (DFL)`

## Section: PROJECT (EPIC.project)

### Field: Display Name (displayName)
- **Template / Sample Value**: `🔸Cariboo Gold Project Description🔸 · 🔒 ETL (EPIC)`

### Field: Description (description)
- **Template / Sample Value**: `🔸Initial Project Description for the Cariboo Gold Project, submitted by Barkerville Gold Mines Ltd.🔸 · 🔒 ETL (EPIC)`

### Field: Phase (Project Phase) 🟡
- **Template / Sample Value**: `🔸Early Engagement🔸 · 🔒 ETL (EPIC)`

### Field: Milestone (Milestone) 🟡
- **Template / Sample Value**: `🔸Initial Project Description🔸 · 🔒 ETL (EPIC)`

### Field: Document Date (document_date)
- **Template / Sample Value**: `🔸2019-10-26🔸 · 🔒 ETL (EPIC)`

### Field: Author (documentAuthor)
- **Template / Sample Value**: `🔸Barkerville Gold Mines Ltd.🔸 · 🔒 ETL (EPIC)`

### Field: Author Type (documentAuthorType) 🟡
- **Template / Sample Value**: `🔸Proponent🔸 · 🔒 ETL (EPIC)`

## Section: EAO

### Field: 🤖✨ EAO Filename 🟢
```json
{
  "Value": "\ud83d\udd38[2019-10-26] - [CARIBOO GOLD PROJECT DESCRIPTION] - [EARLY ENGAGEMENT] - [IPD/EP APPROVAL] - [00032549]\ud83d\udd38",
  "EAO NAMING CONVENTION COMPONENTS": {
    "Date": "\ud83d\udd38[2019-10-26]\ud83d\udd38",
    "Title": "\ud83d\udd38[Cariboo Gold Project Description]\ud83d\udd38",
    "Phase": "\ud83d\udd38[Early Engagement]\ud83d\udd38",
    "Milestone": "\ud83d\udd38[IPD/EP approval]\ud83d\udd38",
    "DFL Record ID": "\ud83d\udd38[00032549]\ud83d\udd38"
  }
}
```

### Field: 🤖✨ EAO Summary 🟢
```json
{
  "Summary \u00b7 OUT": {
    "Author & Role": "\ud83d\udd38Authored by Barkerville Gold Mines Ltd. \u2014 the proponent; the project's originator, describing its own proposed undertaking.\ud83d\udd38 \u00b7 \ud83d\udd38placeholder \u2014 to be redone at real run\ud83d\udd38",
    "What it is": "\ud83d\udd38Proponent's description of an underground gold mine proposed near Wells.\ud83d\udd38 \u00b7 \ud83d\udd38placeholder \u2014 to be redone at real run\ud83d\udd38",
    "Intended Audience": "\ud83d\udd38Project-focused \u2014 submitted to the EAO and engaged parties as the basis for assessment. [broad categories: EAO \u00b7 Public \u00b7 Project-focused]\ud83d\udd38 \u00b7 \ud83d\udd38placeholder \u2014 to be redone at real run\ud83d\udd38"
  },
  "AICT Sources \u00b7 IN  \ud83d\udd38draft\ud83d\udd38": {
    "_method": "Three points, each read from its own source \u2014 (1) Author & Role \u27f5 the PROJECT (Author / Author Type) + the DOCUMENT; (2) What it is \u27f5 the DOCUMENT (primary) + the PROJECT and its DESCRIPTION; (3) Intended Audience \u27f5 the DOCUMENT + the DOCUMENT TYPE. The document's actual text is the primary source; the metadata dimensions corroborate. Dimension notation so the generator can address each directly. Values are placeholders, redone at the real run.",
    "0": "the DOCUMENT \u2014 primary (the document's actual paired text, read at the real run)",
    "1": "the PROJECT \u2014 its DESCRIPTION, Author & Author Type",
    "2": "the DOCUMENT TYPE \u2014 audience reads off type; PHASE and MILESTONE against ACT-LEGISLATION"
  }
}
```

### Field: 🤖✨📢 Document Type (document_type) 🟡
```json
{
  "Value (declared)": "\ud83d\udd38Initial Project Description\ud83d\udd38 \u00b7 \ud83d\udd12 ETL (EPIC)",
  "AICT Assessment \u00b7 OUT": {
    "Level 1 \u2014 Act (year)": "\ud83d\udd382018 Act\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT (DTL)",
    "Level 2 \u2014 Work": "\ud83d\udd38EAC Work\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT (DTL)",
    "Level 3 \u2014 Phase": "\ud83d\udd38Early Engagement\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT (DTL)",
    "Level 4 \u2014 Milestone": "\ud83d\udd38IPD/EP approval\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT (DTL)",
    "Level 5 \u2014 Document type (artifact)": "\ud83d\udd38Initial Project Description\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT (DTL)"
  },
  "Suggested Match": "\ud83d\udd38Initial Project Description\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT (DTL) \u2014 agrees with declared \u2713",
  "Complete tree location": "\ud83d\udd382018 Act \u203a EAC Work \u203a Early Engagement \u203a IPD/EP approval \u203a Initial Project Description\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT (DTL)",
  "AICT Sources \u00b7 IN  \ud83d\udce5": {
    "Matrix (D)": "D \u2014 DOCUMENT TYPES \u00b7 the Act \u2192 Work \u2192 Phase \u2192 Milestone \u2192 artifact tree (the structure assessed against)",
    "Act-Legislation (B)": "B \u2014 ACT-LEGISLATION \u00b7 the Act-named artifact vocabulary (the Level-5 leaf must trace here)"
  }
}
```

## Section: DIMENSION

### Field: PROJECT
```json
{
  "Project ID (project_id) \ud83d\udfe2": "\ud83d\udd38001\ud83d\udd38 \u00b7 \ud83d\udd12 \u2192 DFL reference (C \u00b7 REFERENCE TABLES)",
  "Project Snapshot (details)": {
    "Type": "\ud83d\udd38Mines\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)",
    "Project Code": "\ud83d\udd38cariboo-gold\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)",
    "Project Display Name": "\ud83d\udd38Cariboo Gold Project\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)",
    "Project Category": "\ud83d\udd38Mining\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)",
    "Milestone": "\ud83d\udd38Amendment\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)",
    "Phase": "\ud83d\udd38Post Decision - Amendment\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)",
    "Project Comment": "\ud83d\udd38First project fully assessed under the 2018 EAA\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)",
    "Status": "\ud83d\udd38In Progress\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)"
  },
  "\ud83e\udd16\u2728 AICT": {
    "Outputs \u2014 Insights (draft)": {
      "\ud83e\udd16\u2728 Impact": {
        "Profile \u00b7 OUT": {
          "Summary": "\ud83d\udd38Cariboo Gold \u2014 an underground gold mining project in the Wells\u2013Barkerville area of central-interior British Columbia.\ud83d\udd38",
          "\ud83c\udf32 Environment \ud83c\udf32": "\ud83d\udd38Water, fish and aquatic habitat, wildlife and air are the foremost considerations \u2014 centred on the surrounding ecosystem and downstream waters.\ud83d\udd38",
          "\u2764\ufe0f Health \u2764\ufe0f": "\ud83d\udd38Human health bears on water, air and country-foods pathways \u2014 including the wellbeing of nearby residents and Indigenous communities who rely on the land.\ud83d\udd38",
          "\ud83e\udded Cultural / heritage \ud83e\udded": "\ud83d\udd38The historic gold-rush landscape and First Nations cultural heritage are engaged \u2014 archaeological sites and areas of ongoing significance to Indigenous nations.\ud83d\udd38",
          "\ud83d\udc65 Social \ud83d\udc65": "\ud83d\udd38A small host community (Wells) absorbs workforce influx, housing pressure and service demand.\ud83d\udd38",
          "\ud83d\udcb0 Economic \ud83d\udcb0": "\ud83d\udd38Regional employment, contracting and economic activity follow \u2014 largely a benefit.\ud83d\udd38",
          "Proponent's role \u2192": "\ud83d\udd38The proponent has committed to measures to avoid, minimize, restore or offset effects across these areas \u2014 mitigation and management plans to be detailed in its Application (project description \u00a77.2).\ud83d\udd38",
          "Reference \u2192": "Cariboo Gold Project Description (2019); the formal Valued-Component effects assessment in the EAC Application governs."
        },
        "AICT Sources \u00b7 IN  \ud83d\udd38draft\ud83d\udd38": {
          "_method": "Voice: the province's \u2014 authoritative, practical and sharp, declarative not hedged; never narrate the mechanism ('read from the IPD'). State what the project is and its key considerations, then lead to an actual reference \u2014 the real document(s) in the system. Foundation: the project's documents (project description first) + the file's naming convention; one look tells the reader what the document is about and where to go next. Most-significant-first. Where relevant, close with the proponent's role \u2014 the other side of the story, stated factually (from their own documents) \u2014 so the audience weighs both and decides where to go. The formal VC effects assessment (EAC Application) governs.",
          "_internal (not for audience)": "Most-significant-first; do not surface as 'prioritised'.",
          "0": "Project documents [foundation] \u2014 currently the Project Description (IPD MASTER, 2019-10-24); other project documents added here as they are assessed",
          "1": "File naming convention (EAO Naming Convention) \u2014 what the document itself declares it is about [foundation]",
          "2": "Impact Areas CVL \u2014 C \u00b7 DFLREFERENCE (the 5; EAO standard) [static]",
          "3": "Domain knowledge \u2014 typical effects for a project of this class (platform; light depth) [user-configurable]"
        }
      },
      "Proponent Profile": {
        "\ud83e\udd16\u2728 Profile \u00b7 OUT": "AI-researched corporate & capability profile of the proponent (not a project description; the proponent supplies those). Gate: publicly-traded \u2192 financial capability \u2192 track record \u2192 ownership/structure.\n\n\ud83d\udd38Osisko Development Corp (NYSE & TSXV: ODV), a Montreal-based precious-metals developer, is the parent of Barkerville Gold Mines Ltd. \u2014 the Cariboo Gold proponent [0]. As a publicly traded company it carries full continuous disclosure; it closed US$225M in 4.125% convertible notes (due 2031) earmarked for Cariboo Gold [0] \u2014 a strong capability signal for a feasibility-stage project of this scale. Corporate existence and BC registration are independently verifiable via the provincial registry [1].\ud83d\udd38",
        "AICT Sources \u00b7 IN  \ud83d\udd38draft\ud83d\udd38": {
          "0": "Stock exchange \u2014 Osisko Development Corp (NYSE & TSXV: ODV) \u00b7 precious-metals developer, HQ Montreal; Cariboo Gold its 100%-owned flagship; closed US$225M 4.125% convertible notes (due 2031) toward it",
          "1": "OrgBook BC \u2014 BC's own verifiable registry of organizations"
        }
      },
      "Location": {
        "\ud83e\udd16\u2728 Profile \u00b7 OUT": {
          "\ud83d\udccd Site \ud83d\udccd": "\ud83d\udd38Wells\u2013Barkerville area of the Cariboo region, central-interior British Columbia \u2014 historic gold-rush country near the District of Wells.\ud83d\udd38",
          "Setting": "\ud83d\udd38Mountainous Cariboo interior; ~192,000 ha of mineral and placer tenure across the historic mining camp.\ud83d\udd38",
          "Reference \u2192": "Cariboo Gold Project Description (2019); spatial detail from the project's location / GIS attributes (to come)."
        },
        "AICT Sources \u00b7 IN  \ud83d\udd38draft\ud83d\udd38": {
          "_method": "Province's voice \u2014 a short, practical background on the actual site (region, setting, scale), grounded in the project's documents and leading to the spatial reference. Filler for now; the fuller Location Profile lives in C \u00b7 AICT.PROJECT.",
          "0": "Project documents [foundation] \u2014 Project Description (IPD MASTER, 2019-10-24)",
          "1": "Location / spatial (GIS) references [static] \u2014 to come"
        }
      },
      "EAC History": "(pending)",
      "VC Profile": "(pending)"
    },
    "VC Insights (funnel-up) \u00b7 BACK": "document-level VC findings funnel UP to the project AICT and terminate there (mtg 007)"
  }
}
```

### Field: ACT-LEGISLATION
```json
{
  "\ud83e\udd16\u2728 Act-Legislation Summary \ud83d\udfe2": {
    "EA Certificate Status \ud83e\udd16\u2728 \ud83d\udfe1": "\ud83d\udd38Issued\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT \u2014 the core process status, determined from the documents (often not declared) \u00b7 CVL \u2192 C [\ud83d\udd34 candidates: In Progress \u00b7 Issued \u00b7 Closed \u00b7 Cancelled]",
    "At a glance \ud83e\udd16\u2728": "\ud83d\udd38A long-standing, post-certification project \u2014 certified and actively administered over years, spanning an Act transition.\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT \u2014 inferred from the status, key-item counts and Act span below",
    "Key items \ud83e\udd16\u2728 (stream \u00b7 count)": {
      "Amendments": "yes \u00b7 9",
      "Orders": "yes \u00b7 38",
      "Decisions": "yes \u00b7 29",
      "Act Transition Request": "yes \u00b7 1"
    },
    "Multi-Act \ud83e\udd16\u2728": "\ud83d\udd38true\ud83d\udd38 \u00b7 boolean \u2014 the project may span an Act transition (2002 \u2192 2018)"
  },
  "Legislation Year (legislation)": "TBD \u00b7 via ETL",
  "Legislation Vetted (legislationYearVetted) \ud83d\udfe1": "TBD \u00b7 via ETL \u2014 QA event more than fact; may migrate (GOVERNANCE/audit) later.",
  "AICT": {
    "Operative Act (recovered)": "OUT \u00b7 the Act actually governing this document at its date \u2014 recovers what EPIC flattens to 2018 (004/003 overlay) \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT",
    "Act-transition signal": "OUT \u00b7 which transition event this doc fires, if any (Act Transition Request/Decision \u00b7 New Act Notification \u00b7 Cross-Act Consolidation \u00b7 Cross-Act Narrative); else none \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT"
  }
}
```

### Field: VALUE COMPONENTS
```json
{
  "_status": "Lean per-document VC capture (2026-06-10). Three actions: \u2460 present? \u00b7 \u2461 which (multi-value) \u00b7 \u2462 role. Values bound to the C dictionary. Rolls up to PROJECT.AICT.Impact \u2014 count+timing of hits = traction (emergent). Replaces the heavy scaffold; project level unchanged.",
  "\ud83e\udd16\u2728\ud83d\udce2 Value Components (this document) \u00b7 OUT": {
    "\u2460 VC present?": "\ud83d\udd38yes\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT   \u2014 flag \u00b7 the highest-level sort (no = skip, zero overhead; illustrative values below)",
    "\u2461 Value Components engaged (multi-value)": [
      {
        "Impact \u00b7 VC": "\ud83d\udd38Environment \u00b7 Freshwater Fish & Fish Habitat\ud83d\udd38 \u00b7 \ud83d\udfe1 \u2192 C \u00b7 VALUE_COMPONENTS",
        "\u2462 Role": "\ud83d\udd38receptor\ud83d\udd38"
      },
      {
        "Impact \u00b7 VC": "\ud83d\udd38Environment \u00b7 Surface Water\ud83d\udd38 \u00b7 \ud83d\udfe1 \u2192 C \u00b7 VALUE_COMPONENTS",
        "\u2462 Role": "\ud83d\udd38pathway\ud83d\udd38"
      },
      {
        "Impact \u00b7 VC": "\ud83d\udd38Health \u00b7 Human Health\ud83d\udd38 \u00b7 \ud83d\udfe1 \u2192 C \u00b7 VALUE_COMPONENTS",
        "\u2462 Role": "\ud83d\udd38pathway (drinking water)\ud83d\udd38"
      }
    ],
    "AICT Sources \u00b7 IN  \ud83d\udce5": {
      "the DOCUMENT (primary)": "which VCs the document assesses (receptor) or routes through (pathway)",
      "C \u00b7 VALUE_COMPONENTS (the dictionary)": "propose ONLY in-scheme Impact \u00b7 VC values \u2014 guarantees comparability",
      "AIR \u2014 Process Order \u00b7 Schedule C": "the ESTABLISHED VC scope (Process Planning) \u2014 the expected set to check coverage against",
      "Chapter 5 \u2014 Valued Components Selection": "the proponent's articulated selection (Table 5.3-1)"
    }
  },
  "Roll-up \u2192 PROJECT.AICT.Impact": "multi-value hits accumulate under the Impact pillars; traction = count + timing across the corpus (read through the BC/EAO lens)"
}
```

### Field: SUBMISSION
```json
{
  "Submission Name (submission_name)": "\ud83d\udd38Heritage Management Plan \u2014 Condition 23\ud83d\udd38 \u00b7 \ud83d\udd12\ud83d\udc64 (EPIC.submit)",
  "Submission Status (submission_status) \ud83d\udfe1": "\ud83d\udd38Under Review\ud83d\udd38 \u00b7 \ud83d\udd12 System (EPIC.submit) \u2014 values from Submission Status CVL (C), 019 \u00a76.1",
  "Submission Version (submission_version)": "\ud83d\udd381.1\ud83d\udd38 \u00b7 \ud83d\udd12 System (EPIC.submit) \u2014 DERIVED <major>.<minor>; distinct from Record Version ID (record lineage vs submission package)",
  "Version Major (submission_version_major)": "\ud83d\udd381\ud83d\udd38 \u00b7 \ud83d\udd12 System (EPIC.submit) \u2014 increments on resubmission/new package",
  "Version Minor (submission_version_minor)": "\ud83d\udd381\ud83d\udd38 \u00b7 \ud83d\udd12 System (EPIC.submit) \u2014 increments on update/revision response (019 \u00a77)",
  "Update Request Status (update_request_status) \ud83d\udfe1": "\ud83d\udd38Update Resubmitted\ud83d\udd38 \u00b7 \ud83d\udd12 System (EPIC.submit) \u2014 same-package thread; Update Resubmitted \u2192 Version Minor increment",
  "Revision Request Status (revision_request_status) \ud83d\udfe1": "\ud83d\udd38(not triggered)\ud83d\udd38 \u00b7 \ud83d\udd12 System (EPIC.submit) \u2014 new-package thread; Revision Package Created \u2192 Version Major increment",
  "AICT": {
    "Work Type (work_type) \ud83d\udfe1": "IN \u00b7 \ud83d\udd38Certification\ud83d\udd38 \u00b7 \ud83d\udd12\ud83d\udc64 (EPIC.submit) \u2014 values from Submission Type CVL (C)",
    "Submitter Name (submitter_name)": "IN \u00b7 \ud83d\udd38R. Johnson, Barkerville Gold Mines Ltd.\ud83d\udd38 \u00b7 \ud83d\udd12\ud83d\udc64 (EPIC.submit)",
    "Submitter Role (submitter_role)": "IN \u00b7 \ud83d\udd38Project Administrator\ud83d\udd38 \u00b7 \ud83d\udd12\ud83d\udc64 (EPIC.submit) \u2014 only Project Administrators can submit (019 \u00a75.6)",
    "Uploader-entered Metadata (uploader_metadata)": "IN \u00b7 \ud83d\udd38Plan addresses Condition 23; concordance table attached\ud83d\udd38 \u00b7 \ud83d\udd12\ud83d\udc64 (EPIC.submit) \u2014 high-confidence; AICT must not override"
  }
}
```

### Field: RECORDS MANAGEMENT
```json
{
  "Record ID (record_id) \ud83d\udfe2": "\ud83d\udd38000124\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)",
  "Record Version ID (version_id) \ud83d\udfe2": "\ud83d\udd381.0\ud83d\udd38 \u00b7 \ud83d\udd12 System (DFL)",
  "Record Version Status (version_status) \ud83d\udfe1\ud83d\udfe2": "\ud83d\udd38(NEED VALUE)\ud83d\udd38 \u00b7 \ud83d\udd12\u2728\ud83e\udd16\u2728 AICT \u2014 CVL \ud83d\udd34 in C; candidates (015): current / superseded / duplicate / retracted",
  "Retention Class (retention_class) \ud83d\udfe2": "\ud83d\udd38(NEED VALUE)\ud83d\udd38 \u00b7 \ud83d\udd12\ud83c\udfdb\ufe0f GIMO (ORCS) \u2014 follows from ORCS classification",
  "ORCS Classification (orcs_classification) \ud83d\udfe1": "(added when the ORCS standard is handed down) \u00b7 \ud83d\udd12\ud83c\udfdb\ufe0f GIMO (ORCS) \u2014 schedule / primary / secondary / disposition / flags arrive as one government-issued set"
}
```

### Field: GOVERNANCE
```json
{
  "Visibility (visibility) \ud83d\udfe1": "Mandatory \u00b7 via USER",
  "Checksum (checksum)": "Optional-rec \u00b7 via TBD",
  "Public flag (public_flag)": "Optional-rec \u00b7 via USER",
  "Redaction flag (redaction_flag)": "Optional-rec \u00b7 via USER"
}
```

