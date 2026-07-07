# DFL Phase 1 - Business Case and Roadmap

## Executive Summary
The Digital File Library (DFL) Phase 1 simplifies how British Columbia manages environmental assessment documents. Currently, project registries and documents are split across multiple tools (Eagle and Track), causing system discrepancies and lookup delays.

This plan establishes DEMI as the central authoritative data hub for projects, documents, and metadata, enabling a unified digital library strategy that other EPIC products can leverage and align with.

---

## Centralized Architecture & Enabling a Single Source of Truth

We are establishing the foundational architecture for a centralized data flow and single source of truth. This strategy enables all ecosystem services to eventually integrate with a centralized registry:

```mermaid
flowchart TD
    subgraph GoldCluster["OpenShift Gold Cluster (c72cba / met namespaces)"]
        Track["Track (epictrack-api)<br/>Project Master Registry"]
        Conditions["Condition Repository (epic.conditions)<br/>EAC Conditions Master Library"]
        Submit["Submit (epic.submit)<br/>Proponent Ingest Portal"]
        Engage["ENGAGE (epic-engage)<br/>Public Engagement & Survey Platform"]
    end

    subgraph SilverCluster["OpenShift Silver Cluster (6cdc9e namespaces)"]
        DEMI["DEMI API (eagle-demi)<br/>Central Master DB (Mongo/S3)"]
        Typesense["Typesense Search v30.2<br/>In-Memory Keyword & Vector Index"]
        Eagle["Eagle API (eagle-api)<br/>Read-Only Cached Public Platform"]
    end

    %% Ingestion & Metadata Flows (Future Strategic Integration Target State)
    Track -.->|Future Sync Projects| DEMI
    Conditions -->|Independent Condition Mapping| Submit
    Submit -.->|Future Upload Docs & Metadata| DEMI
    Engage -->|Push Comment Periods| Eagle
    
    %% Processing & Querying Flows (Phase 1 Enablers)
    DEMI -->|Index Chunks & Geopoints| Typesense
    DEMI -->|Webhook Sync| Eagle
    Eagle -.->|Proxy Search| Typesense
```

---

## Core Technical Components of Phase 1 DEMI

The primary focus of Phase 1 is the delivery of the following five core technical components, establishing the central registry infrastructure and aligning Eagle:

### 1. Central Authoritative API (`demi-api`)
* **Purpose**: Centralized storage of project records, document files, and metadata.
* **Technology**: Node.js/Express, MongoDB, and MinIO (S3-compatible) object storage running in OpenShift Silver.
* **Mechanism**: Exposes REST endpoints (`/api/projects`, `/api/documents`) for creation, editing, and retrieval. Prevents "split-brain" data silos by acting as the singular authoritative repository. Consuming services sync from this master API.

### 2. Eagle Schema Evolution & Local Cache Sync (`eagle-api`)
* **Purpose**: Align Eagle's database with the centralized registry without impacting current lookup speeds or uptime.
* **Technology**: Mongoose schemas and event-driven webhook sync.
* **Mechanism**:
  * **Schema Updates**: Adds `trackProjectId` (sparse, indexed, unique `Number`) to the `Project` model and makes `project` a required `ObjectId` reference in the `Document` model.
  * **Local Read Cache**: Eagle maintains a local read-only copy of projects in its MongoDB to support fast `.populate('project')` operations and ensure 100% uptime if `demi-api` is offline.
  * **Synchronization**: Syncs the local cache on startup and via a real-time webhook endpoint (`POST /api/project/sync`) triggered by DEMI when project records change.

### 3. Backward-Compatible Smart URL Redirection (`eagle-api` middleware)
* **Purpose**: Seamlessly translate old URL formats using legacy 24-character hexadecimal MongoDB ObjectIds to standard URLs using Track Project IDs, preventing broken links.
* **Technology**: Express request interception middleware inserted in `app.js` prior to Swagger router wiring.
* **Mechanism**: Matches requests against a 24-character hexadecimal regex pattern. Resolves the old ID to the standard Track Project ID via database lookup. Performs an HTTP 301 Permanent Redirect for `GET` requests (updating bookmarks and SEO), and an internal, transparent `req.url` rewrite for state-changing requests (`POST`, `PUT`, `DELETE`).

### 4. Typesense Sync Engine, Regional Shapefiles & Geospatial Coordinate Alignment (`eagle-typesense`)
* **Purpose**: Keep search collections up to date with visibility facets, administrative regions, spatial shapefiles, and map coordinate formats.
* **Technology**: Node.js Typesense client, MongoDB change streams, and Typesense collection schemas.
* **Mechanism**:
  * **Facet Support**: Updates the Typesense schema to index visibility and classification facets (`visibility`, `holdState`, `documentType`, `topics`, `orcsCode`).
  * **Administrative Region Mapping**: Stores administrative `region` (e.g., 'Skeena') as a string facet on both project and document records. During document synchronization, parent project regions are resolved and indexed on child documents, enabling instant region-wide faceted queries (`filter_by: "region: 'Skeena'"`).
  * **Centroid Inheritance**: Avoids duplicate storage of coordinates in MongoDB documents. When a document is indexed, it inherits its parent project's geographic centroid on-the-fly.
  * **Geospatial Order Translation**: MongoDB standard GeoJSON order is `[longitude, latitude]`, whereas Typesense geopoints require `[latitude, longitude]`. The sync pipeline (`transform.js`) automatically swaps the coordinates array order before indexing.
  * **Regional Shapefile Support**: Adds a `geopolygon` type field to store region and project spatial boundary polygons. Extracted GeoJSON coordinates from incoming shapefiles are flattened and converted to the standard `[latitude, longitude]` flat-array layout before indexing, enabling instant spatial containment queries (searching for points located inside region shapefiles).
  * **Query Execution**: Leverages Typesense's in-memory engine to run fuzzy, bounding-box, region-based, and polygon containment queries.

### 5. Metadata Verification Hold Workflow (`eagle-admin` & `eagle-api`)
* **Purpose**: Enforce a human-in-the-loop review queue so that documents uploaded are verified before they become public or searchable.
* **Technology**: Angular signals (`eagle-admin`) and schema-level synchronization gating.
* **Mechanism**:
  * **Staged Upload**: Newly uploaded documents default to `holdState: 'staged'`, making them invisible to standard public search queries.
  * **Metadata Verification Screen**: An administrative dashboard inside `eagle-admin` displays staged records, allowing staff to review automatically extracted or manually entered metadata.
  * **Admission/Gating**: Upon staff approval, a request updates the document to `holdState: 'admitted'`, which triggers a MongoDB change stream event to sync the document to Typesense, instantly making it visible and searchable.

---

## Ecosystem Strategy and Future Integration Points

Establishing these five core components in Phase 1 directly enables the long-term strategy for the other ecosystem products without disrupting their current development plans:

* **Track (`epictrack-api`)**: The master registry creator for EA projects. The Phase 1 strategy enables Track to push or sync project records directly to DEMI's endpoints in future phases, establishing a unified database without demanding immediate development resources from the Track team.
* **Condition Repository (`epic.conditions`)**: Central tracking platform for EAC conditions. Establishing DEMI as the central document repository enables subsequent phases to connect condition tracking with the central document records seamlessly.
* **Submit (`epic.submit`)**: The secure proponent-facing portal. Phase 1 builds the foundational APIs so that, in a future phase, `epic.submit` can transition to leveraging DEMI's unified ingestion pipeline for uploads and metadata tagging with zero changes to DEMI's backend.
* **ENGAGE (`epic-engage`)**: Public comment and survey platform. ENGAGE continues to push active comment periods to Eagle API; the underlying schema changes in Phase 1 keep this existing flow completely stable and unaffected.

---

## Technical Value (Why Typesense and MinIO?)

We are selecting lightweight, high-performance, cost-efficient technology:

* **Typesense (Fuzzy, Map, and AI Search)**:
  * **Speed**: Search queries occur in-memory, returning results in milliseconds.
  * **Fuzzy Match**: Typo-tolerant matching accommodates misspelled words or acronyms instantly.
  * **Map Integration**: Built-in support for "geopoints" allows immediate document search based on map boundaries.
  * **AI Search Ready**: Built-in native support for vector search. Enables semantic AI searches (understanding conceptual user intent) and hybrid searches in Phase 2 with zero new database engines. Reference: [Typesense Vector & Semantic Search Documentation](https://typesense.org/docs/30.2/api/vector-search.html).
  * **Zero Cost**: Already integrated into our ecosystem. No new licensing or hosting costs.
* **MinIO (Secure Document Storage)**:
  * **Compatibility**: Industry-standard, S3-compatible secure object storage.
  * **Silver Deployment**: Highly reliable storage that deploys natively inside OpenShift Silver.
  * **Security**: Files are retrieved securely using expiring presigned URLs (expires after 5 minutes), preventing unauthorized file scraping. Reference: [MinIO JavaScript Client API Reference](https://min.io/docs/minio/linux/developers/javascript/API.html).

---

## Future-Proofing: EDRMS, Automated Tagging, and AI Search

To keep Phase 1 simple, direct integration of EDRMS (Electronic Document and Records Management System) documents, automated AI tagging, and semantic vector search is deferred to Phase 2. However, our architecture is fully future-proofed:

1. **Reserved Metadata Space**: We are adding empty, indexed placeholders for `edrmsRecordNumber` and `orcsClassification` inside our document database schemas today.
2. **Upgrade Path**: When automated AI classification is launched in Phase 2, files extracted from EDRMS can be immediately fed into DEMI. Because the slots are reserved now, we avoid expensive future database upgrades or downtime.
3. **Zero-Migration AI Search**: Because Typesense contains native vector capabilities, launching semantic search in Phase 2 requires no database migrations, index rebuilds, or additional technology layers. We simply add embeddings to the existing collection.

---

## Project Lifecycle and Security Gating (Future Track Alignment)

To support Track as the master authority for project creation and state, the central schema and API design are built to enable seamless lifecycle gating:

* **Lifecycle API Capability**: The DEMI schema is designed with an `isPublished` visibility flag for projects. Phase 1 establishes the API endpoints so that external systems like Track can register projects with `isPublished: false` during pre-public or draft stages.
* **Cascading Status Gating**: When a project's status transitions to public (e.g., via a simple update payload to DEMI's API), all documents under that project automatically inherit this public status, making them searchable for public roles.
* **Access Enforcement**: Public searches enforce strict permission gating. Unauthenticated citizens only see documents where both the document and its associated project are published. Only authenticated staff can view draft or pre-public records, fully secured via standard Keycloak roles.

---

## Scaling to Full-Text Body Search

Searching the entire text content of large files (e.g., hundreds of pages of assessment reports) presents substantial scaling challenges. The platform uses a proven architecture to scale effortlessly:

* **Background Processing**: We run heavy text extraction and Optical Character Recognition (OCR) solely as a background process inside isolated containers. This prevents uploads during the day from slowing down or crashing the portal. This is orchestrated via KEDA (Kubernetes Event-driven Autoscaling) workers scaling based on Redis queue length, calling our isolated Docling-powered parsing service. Reference: [Docling Serve GitHub Repository](https://github.com/docling-project/docling-serve) and [KEDA Concepts & Scaling Deployments](https://keda.sh/docs/latest/concepts/scaling-deployments/).
* **Smart Page-Level Chunking**: Instead of indexing entire multi-megabyte files as single blocks, the system breaks pages down into small "text chunks" of up to 4,000 characters. 
* **RAM-Based Search Power**: Chunks are loaded directly into the RAM memory of Typesense. This guarantees that full-text body search remains instantaneous (under 10 milliseconds) even as the document archive grows.
* **Intelligent Results**: Search results automatically collapse page-level hits. Users see a single document search card that highlights the top matching page snippets, allowing them to click and open the PDF at the exact page number (e.g., `#page=12`). Reference: [Typesense Search Parameters and Grouping](https://typesense.org/docs/30.2/api/vector-search.html).

---

## Phase 1 Sequential Deliverables

The implementation is structured into sequential technical deliverables:

1. **Schema Extensions & Data Mapping**: Extend local database structures in `eagle-api` and map PostgreSQL keys to MongoDB. (Status: Completed)
2. **Backward-Compatible Middleware**: Implement redirection middleware to translate legacy hex keys. (Status: Completed)
3. **Typesense Search Index Updates**: Configure metadata facets and implement coordinate translation for regional search. (Status: Completed)
4. **DEMI Express API & Spatial Query Routing**: Set up boundary polygon and centroid storage for Geospatial `$geoWithin` containment checking. (Status: Planned)
5. **Gated Integration Testing**: Validate permission gates, draft project constraints, and search restrictions. (Status: Planned)
