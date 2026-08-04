# EPIC.search — business rules catalogue (for business validation)

**This page is a worksheet, not adopted policy.** Every rule below was read out of the
`EPIC.search` codebase (`/root/repos/EPIC.search`, harvested 2026-08-04). Nothing here governs DEMI
yet. The `Status` column is blank on purpose — business fills it in, and only the rules marked
**Valid** get promoted into [[Business-Rules]] as new `BR-` entries in a later pass.

EPIC.search is a separate EAO product: React web + Flask `search-api` (orchestration + LLM) + Flask
`search-vector-api` (retrieval) + a Postgres/pgvector `embedder`. It is **test environment only;
prod is "Planned"** (`documentation/INFRASTRUCTURE.md:65`). Its value to DEMI is the accumulated
policy layer — what an EAO document search is allowed to answer, how it infers projects and document
types, what it admits at ingest, what it shows a user — not the retrieval implementation, which DEMI
has already settled differently (Azure AI Search, lexical BM25, no vectors, AI as final summarizer
only — see [[Search-and-Retrieval]] and [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]]).

## How to read this

| Column | Meaning |
|---|---|
| **ID** | `ES-nnn`. Stable. Reference these numbers when commenting. |
| **Rule** | The policy as the code actually enforces it. Values and prompt text quoted verbatim. |
| **Source** | Path relative to `/root/repos/EPIC.search`. Re-readable. |
| **Fit** | My engineering read only, not a decision: `direct` = works as-is in DEMI · `translate` = the intent carries over, the mechanism must change · `engine-specific` = tied to vectors/cross-encoder, DEMI has no equivalent · `gap` = a defect or missing rule, listed so DEMI does not repeat it |
| **Status** | **Business fills in**: Valid / Invalid / Modify / Defer |

Verbatim quotes are marked with quotation marks. Everything else is a paraphrase of enforced
behaviour.

---

## 1. Scope and refusal — what the product will and will not answer

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-001 | The product declares an explicit mandate scope and refuses outside it. Scope, verbatim: "Environmental assessments of major projects in BC · Mining projects, LNG facilities, pipelines, infrastructure · Environmental reviews and regulatory processes · Wildlife and habitat assessments · Indigenous consultation and engagement · Environmental certificates and approvals · Project compliance and monitoring". | `search-api/src/search_api/services/generation/implementations/openai/openai_query_validator.py:120-129` | direct | |
| ES-002 | Relevance is assessed **before any search runs**, not after. An out-of-scope query costs zero retrieval. | `.../search_handlers/ai_handler.py:52-84` | direct | |
| ES-003 | Bias rule, verbatim: **"IMPORTANT: When in doubt, err on the side of RELEVANT. Many queries that seem general might find useful information in EAO documents."** | `openai_query_validator.py:147` | direct | |
| ES-004 | The refusal decision is a closed vocabulary: `proceed_with_search` or `inform_user_out_of_scope`, plus a `confidence` in 0.0–1.0. | `openai_query_validator.py:69-79` | direct | |
| ES-005 | Out-of-scope response text, verbatim: "This query appears to be outside the scope of EAO's mandate." (agent mode appends "Please ask about environmental assessments, projects, or regulatory processes in British Columbia.") | `ai_handler.py:68-84`, `agent_handler.py:82-103` | direct | |
| ES-006 | **Fail-open**: if the relevance check itself errors, the query proceeds. An unavailable validator never blocks a user. | `ai_handler.py:86-89` | direct | |
| ES-007 | Keyword fallback when the validator is down. In-scope vocabulary (`eao_terms`): environmental assessment, eao, environmental, mining, project, assessment, environmental review, lng, pipeline, wildlife, habitat, consultation, certificate, approval, british columbia. | `openai_query_validator.py:167-172` | direct | |
| ES-008 | Document/process vocabulary (`rag_terms`): certificate, correspondence, report, document, letter, application, submission, consultation, band, nation, indigenous, first nations, permit, monitoring. | `openai_query_validator.py:175-179` | direct | |
| ES-009 | Out-of-scope stop list (`non_eao_terms`): soccer, football, world cup, movie, music, recipe, shopping, celebrity, iphone, restaurant, vacation, gaming, netflix, instagram, facebook. | `openai_query_validator.py:182-186` | direct | |
| ES-010 | Rejection fires **only** when: an out-of-scope term matched, **and** zero in-scope terms matched, **and** zero document terms matched, **and** the query is longer than 3 words. Confidence 0.8. | `openai_query_validator.py:196-203` | direct | |
| ES-011 | Confidence ladder for the fallback: in-scope hit → `min(0.8, 0.5 + 0.1×matches)`; document term → 0.7; short query (≤3 words) → 0.6 if it contains capitals else 0.5; everything else → relevant at 0.4. | `openai_query_validator.py:204-227` | translate | |
| ES-012 | Short queries (≤3 words) are treated as likely proper nouns and always allowed through — the rationale in code is "Short queries may reference specific content in EAO documents". | `openai_query_validator.py:216-222` | direct | |

## 2. Query routing — complexity tiers

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-013 | Every query is classified into exactly three tiers: `simple`, `complex`, `agent_required`. The tier decides how much AI processing the query is worth. | `.../generation/implementations/base_query_complexity_analyzer.py:120-194` | translate | |
| ES-014 | **Simple** = the retrieval engine alone can answer it: user already supplied project or document-type filters; or one specific project named and no time/comparison element; or a plain content search ("documents mentioning X"). | `base_query_complexity_analyzer.py:134-141` | translate | |
| ES-015 | **Complex** = needs interpretation before search: vague phrases mapped to real document types ("environmental docs"), or a colloquial project name resolved to an ID ("the big pipeline project"). | `base_query_complexity_analyzer.py:142-148` | translate | |
| ES-016 | **Agent required** = any of: dates or time periods; comparison words; trend analysis; conditional logic; location analysis ("near me", "within 10 miles"); impact analysis; boolean AND/OR/NOT/BUT-NOT; multiple or vague project names; cross-references; broad "anything related to"; multi-faceted location+entity+impact. | `base_query_complexity_analyzer.py:150-161` | translate | |
| ES-017 | Disambiguation rule, verbatim intent: `"Show me Project X"` treats the entity as a **project**; `"documents mentioning X"` treats it as **content**. Content searches must not escalate to agent tier unless a temporal or comparison element is present. | `base_query_complexity_analyzer.py:172-175` | direct | |
| ES-018 | Hardcoded regex lists **override the classifier upward** — never downward. Escalate-to-agent triggers include: compare, versus, trend, over time, before, after, since, evolution, pattern, similar projects, across projects, but not, and not, all projects, anything related, multiple projects, near me, nearby, local, in my area, impact on, effect on, influence on. | `base_query_complexity_analyzer.py:265-282` | translate | |
| ES-019 | Escalate-to-complex triggers: "environmental docs", "the … project", "pipeline project", "big … project", "near …", "show me … project", "environmental … for", "reports for the". | `base_query_complexity_analyzer.py:285-295` | translate | |
| ES-020 | **When uncertain, escalate.** Any classifier failure (empty response, response under 10 chars, unparseable JSON, missing or invalid tier, exception) defaults to `complex` with confidence 0.0 — never to the cheap tier. | `base_query_complexity_analyzer.py:216-233, 254-256, 315-323` | direct | |
| ES-021 | The full project list and full document-type list are injected into the classifier prompt with **no truncation** — code comment: "NO TRUNCATION - send all projects". Truncating would silently make some projects unfindable. | `base_query_complexity_analyzer.py:101, 115` | direct | |
| ES-022 | Project and document-type reference lists are cached **24 hours** (`ttl_seconds=86400`). | `base_query_complexity_analyzer.py:16` | translate | |

## 3. Processing modes

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-023 | Five modes exist and nothing else validates: `rag` (schema default), `summary`, `ai`, `agent`, `auto`. | `search-api/src/search_api/schemas/search.py:196-203` | translate | |
| ES-024 | `rag` = retrieval only, **no LLM invoked at all**. Response is a fixed string: "Found {N} documents / sections matching your query: '{query}'". A user can always get an AI-free answer. | `services/search_handlers/rag_handler.py:118-144` | direct | |
| ES-025 | `summary` = retrieval + LLM summary. No AI parameter extraction, no relevance gate. | `search_handlers/rag_summary_handler.py:26-32` | translate | |
| ES-026 | `ai` = relevance gate → AI parameter extraction → retrieval → LLM summary. | `search_handlers/ai_handler.py:52-273` | translate | |
| ES-027 | `agent` = relevance gate → extraction → multiple search variations → consolidate → summarize. | `search_handlers/agent/agent_stub.py:2762-3152` | translate | |
| ES-028 | `auto` = the classifier picks the tier: `simple → summary`, `complex → ai`, `agent_required → agent`; unknown tier → `ai`. | `services/search_service.py:97-101, 229-244` | translate | |
| ES-029 | Mode fallback ladder: auto-mode failure → `ai` ("safe fallback that handles most queries well"); agent failure with `agent_fallback` set → the whole request re-runs in `ai` mode. Degradation is always toward a cheaper working mode, never toward an error page. | `search_service.py:107-118, 248-251` | direct | |
| ES-030 | Agent mode **requires** an LLM client; without one it errors rather than silently degrading. | `agent_stub.py:2748-2758` | direct | |
| ES-031 | Agent mode runs a fixed 5-step pipeline: validate → extract → search → consolidate → summarize. Steps are skippable but not reorderable. | `agent_stub.py:3135` | translate | |
| ES-032 | Agent search breadth: config allows 1–3 search variations (`AGENT_MIN_SEARCHES` 1, `AGENT_MAX_SEARCHES` 3); runtime hardcodes 3. | `agent_stub.py:168-180, 2871` | translate | |
| ES-033 | Search-variation constraint, verbatim: **"Do not invent or change any project names, geographic locations, species, or entities"** — all proper nouns are fixed. Abbreviations may be expanded (EA → Environmental Assessment, AIR → Application Information Requirements). Each variation 3–10 words. | `agent_stub.py:1359-1371` | direct | |

## 4. Project inference

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-034 | An inferred project filter is applied only above **confidence > 0.8**. Below that the search stays unscoped rather than guessing. | `services/inference/inference_pipeline.py:32, 191` | direct | |
| ES-035 | Candidate project names are 1-to-5-word n-grams from the query, kept only if at least one word appears in a known project name. | `services/inference/project_inference.py:165-184` | translate | |
| ES-036 | Single generic words are never treated as project names. Blocklist: project, development, pipeline, mine, dam, terminal, facility, energy, gas, oil, hydro, south, north, east, west, mountain, river, creek, island, point, road, bridge, resort, park, extension, expansion, phase. | `project_inference.py:179` | direct | |
| ES-037 | Domain phrases that are never project names: aboriginal groups, indigenous groups, first nations, environmental assessment, british columbia, environmental protection, climate change, all correspondence, please find, that refer, lheidli t enneh. | `project_inference.py:204-208` | direct | |
| ES-038 | Conversational openers are stripped before matching: "i am", "i have", "looking for", "please find", "that refer". | `project_inference.py:175` | direct | |
| ES-039 | Match boosts: query entity contained in project name → at least 0.8; project name contained in entity → at least 0.9; all entity words present in the project name → at least 0.85. Candidate survives above 0.5. | `project_inference.py:304-322` | translate | |
| ES-040 | Matches at **≥ 0.95** are "excellent" — take at most **2**, and stop immediately at **≥ 0.98**. This is the over-inference brake. | `project_inference.py:376-390` | translate | |
| ES-041 | Without an excellent match, the acceptance threshold scales with entity length: 4+ words ≥ 0.90, 3 words ≥ 0.93, 2 words ≥ 0.95, **single words rejected outright**. At most **1** project accepted. Longer names are trusted more. | `project_inference.py:400-421` | direct | |
| ES-042 | The LLM extraction path caps results at **3 projects** — "Limit to 3 for more focused results" — and only accepts matches at confidence ≥ 0.7 whose ID exists in the live project list. Up to 3 attempts. | `.../generation/implementations/base_parameter_extractor.py:412, 589-607` | direct | |
| ES-043 | Project-type synonym table given to the model, verbatim: 'marine port facilities' → port, terminal, jetty, wharf, dock · 'hydroelectric' → run-of-river, power plant, generating station · 'energy storage' → LNG, gas storage, tank, facility · 'tourist destination' → resort, hotel, marina, golf, recreation. | `base_parameter_extractor.py:498-506` | direct | |
| ES-044 | Ranking preference when several projects match: exact/partial name, type, sector, description match first, then region, then proponent mention — and **"prioritize operational, post-decision, or under-construction projects"**. | `base_parameter_extractor.py:498-506` | direct | |
| ES-045 | Metadata fallback when name matching fails, with field weights: type 2.0, region 2.0, sector 2.0, status 2.0, proponent 1.5, description 1.0, location 1.0. Normalized score must still reach 0.8. | `project_inference.py:535-665` | translate | |
| ES-046 | The project reference list is cached in-process for **300 seconds** and sourced as `DISTINCT project_id, project_name` excluding blanks. Matching is name-only by design. | `project_inference.py:44, 251-259` | translate | |

## 5. Document-type inference

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-047 | An inferred document-type filter is applied only above **confidence > 0.7** — a lower bar than projects, because a wrong type filter is less damaging than a wrong project filter. | `inference_pipeline.py:33, 246` | direct | |
| ES-048 | Exact alias match (word boundary) scores 1.0. Aliases shorter than 4 characters are excluded from exact matching unless they contain a space — protects against acronym collisions. | `services/inference/document_type_inference.py:86` | direct | |
| ES-049 | Fuzzy matching requires similarity ≥ 0.95 **and** both the query word and the alias at least 6 characters. Tokens under 4 characters are skipped entirely. Substring match between two ≥5-character tokens scores 0.85. | `document_type_inference.py:128-129` | translate | |
| ES-050 | **Cross-Act expansion**: when a document type is inferred, *every* type ID sharing that display name is included, so a search for "Letter" covers both the 2002 Act and 2018 Act variants. A user should never have to know which Act a document was filed under. | `document_type_inference.py:166-183` | direct | |
| ES-051 | LLM extraction is deliberately inclusive, verbatim: **"Be inclusive — if the query even *suggests* a document type or related term, include the most relevant types."** No cap on the number of types ("No artificial limit"). | `base_parameter_extractor.py:677, 840-854` | direct | |
| ES-052 | **Return no type filter (search everything) when** the query is general or factual ("who is the proponent?", "project location", "status"), asks about processes/events/outcomes, or asks for "all documents"/"everything related to X". Filtering a general question is worse than not filtering. | `base_parameter_extractor.py:681-687` | direct | |
| ES-053 | Document-type synonym table, verbatim: letter/correspondence/email → Letter · comments/feedback/submissions → Comment/Submission, Comment Period · meeting/minutes/notes → Meeting Notes · decision/approval/determination → Decision Materials, Order · application/form → Application Materials, AIR · plan/management plan/mitigation plan → Plan, Management Plan · report/study/technical paper → Report/Study, Scientific Memo, Independent Memo · certificate/EA certificate/permit → Certificate Package, Order · notification/announcement/advertisement → Notification, Ad/News Release · inspection → Inspection Record · agreement/MOU → Agreement · amendment/revision/exception → Amendment Package, Amendment Information, Exception Package · project description → Project Description(s) · presentation/slides → Presentation · tracking/index → Tracking Table. | `base_parameter_extractor.py:691-707` | direct | |
| ES-054 | Fallback gate 1: return no type filter if the query contains any general-information indicator — "who is", "what is", "when was", "where is", "how much", "how many", "main proponent", "project status", "tell me about", "information on", "what are the impacts", "what consultation", "all documents". | `base_parameter_extractor.py:1051-1067` | direct | |
| ES-055 | Fallback gate 2: return no type filter unless the query literally mentions one of letter, report, memo, correspondence, transcript, assessment, presentation. | `base_parameter_extractor.py:1051-1067` | direct | |
| ES-056 | Act-grouping rule for the agent: a document type named **without** an Act → include all variations across Acts; named **with** an Act → only that combination. Act keywords: environmental assessment act, water act, mines act, forest act, wildlife act, fisheries act, species at risk act, impact assessment act. | `agent_stub.py:1879-1998` | direct | |
| ES-057 | Every extracted document-type ID must exist in the live list or it is dropped. The model cannot invent a filter value. | `base_parameter_extractor.py:840-854` | direct | |

## 6. Filter precedence

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-058 | **User-supplied filters always beat inference.** Any supplied project IDs, document-type IDs, search strategy, project status or years skips the corresponding inference step entirely. | `base_parameter_extractor.py:156-194, 274-305`; `agent_stub.py:1481-1484` | direct | |
| ES-059 | Supplying project IDs disables project inference; supplying document-type IDs disables document-type inference. Recorded as `skip_reason: "explicit_ids_provided"` so the behaviour is auditable. | `inference_pipeline.py:89, 110`; `search_service.py:346` | direct | |
| ES-060 | An **empty filter list means "no filter"**, not "match nothing". Empty lists are explicitly skipped when building the query. | `services/vector_store.py:651-662` | direct | |
| ES-061 | If inference is not requested at all, both project and document-type inference run by default (`USE_DEFAULT_INFERENCE=true`). If the caller passes an inference list — even an empty one — it is honoured exactly. Explicit beats default. | `search_service.py:191-205`; `utils/config.py:360` | direct | |
| ES-062 | Two distinct location concepts, never conflated: `location` is a geographic **search filter** and is only ever AI-inferred, never user-provided; `user_location` is the browser's position and is passed through in all modes. | `clients/vector_search_client.py:10-45`; `services/search_handlers/base_handler.py:72-77` | direct | |
| ES-063 | Extracted filter values must be the right shape (project IDs a list of strings, type IDs a list of strings, strategy a non-empty string) or they are discarded rather than passed downstream. | `ai_handler.py:159-182` | direct | |

## 7. Query rewriting and cleaning

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-064 | Once a project or document type has been matched, **its terms are stripped from the search text** — otherwise results skew toward documents that merely mention the project name rather than documents about the topic. | `project_inference.py:449-533`; `document_type_inference.py:212-245` | direct | |
| ES-065 | Project terms are only stripped when similarity ≥ 0.85 and the entity is at least 5 characters. | `project_inference.py:449-533` | translate | |
| ES-066 | **Safety brakes on cleaning**: project cleaning is reverted if it removes more than 80% of the query or leaves under 5 characters; semantic cleaning is reverted above 85% removal or under 3 characters. Cleaning must never destroy the query. | `project_inference.py:519-528`; `inference_pipeline.py:406-413` | direct | |
| ES-067 | Cleaning is skipped entirely for generic requests ("show me all letters"), where the generic words *are* the query. | `inference_pipeline.py:195, 250` | direct | |
| ES-068 | **Quoted content wins outright**: if the query contains a quoted phrase of 3+ characters, that phrase becomes the search text and all other cleaning stops. | `inference_pipeline.py:321-460` | direct | |
| ES-069 | Action phrases stripped: "look for", "search for", "find", "show me", "get me", "reference of/to", "information about", "details about", "any information on". Orphaned prepositions and articles are then removed. | `inference_pipeline.py:321-460` | direct | |
| ES-070 | Words under 3 characters are dropped, except capitalised 2-letter tokens and the allowlist `ai, ml, it, bc, ab, on, qc, pe, ns, nb, nt, nu, yt` (province/territory codes). | `inference_pipeline.py:321-460` | direct | |
| ES-071 | An AI rewrite is **rejected and the original query used** if the rewrite is empty or at least 1.5× the length of the original. A rewrite that grows the query has failed. | `base_parameter_extractor.py:989-996` | direct | |
| ES-072 | Rewrites must preserve project names, proponents, locations, environmental terms, regulatory terms (Schedule B, condition 1, certificate, permit, approval) and condition/schedule numbers; and must keep 2–10 key terms. Generic words like "document"/"report" are dropped unless part of an entity name. | `base_parameter_extractor.py:940-970` | direct | |
| ES-073 | Location extraction is **skipped** when the query targets a named project — triggers: "for the", "about the", "regarding the", "concerning the", "project i want", "project that", "project,", "in the project". A named project already answers "where". | `base_parameter_extractor.py:1132-1141` | direct | |
| ES-074 | Location must be a string ("City, Region" or "Region"), never a structured object. Prompt states `DO NOT return location as a JSON object`. | `base_parameter_extractor.py:1165-1170` | translate | |

## 8. Temporal and status vocabulary

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-075 | "recently" / "lately" = the last 3 years including the current year. | `rag_handler.py:182-270`; `base_parameter_extractor.py:1179-1185` | direct | |
| ES-076 | "last N years" / "past N years" = the computed range. "last few / couple of / several years" = the last 4 years. | `rag_handler.py:182-270` | direct | |
| ES-077 | "this year" = the current year only. "past year" = `[current-1, current]`. | `base_parameter_extractor.py:1179-1185` | direct | |
| ES-078 | "since YYYY" = YYYY through the current year. "YYYY to YYYY" and "between YYYY and YYYY" = inclusive range. | `rag_handler.py:182-270` | direct | |
| ES-079 | **Any bare 4-digit number in a query is treated as a year.** Worth a decision — it is a source of false filters on document numbers and section references. | `rag_handler.py:182-270` | translate | |
| ES-080 | Project status taxonomy with trigger words: `active` ← active, ongoing, current · `completed` ← completed, finished, done · `planned` ← planned, future, upcoming · `cancelled` ← cancelled, canceled, terminated · `on_hold` ← on hold, paused, suspended. First match wins. | `rag_handler.py:182-270` | direct | |
| ES-081 | Pattern-based temporal and status extraction runs **only if the user supplied neither** a status nor years — user input is never overwritten. | `rag_handler.py:89` | direct | |
| ES-082 | There is **no date-range filter** at retrieval time. Date is used only as an ordering rule in the metadata-only mode (`document_date DESC`, newest first). Business should decide whether DEMI needs a real date filter. | `services/vector_search.py:1066, 1139-1140` | gap | |

## 9. Ranking, limits and thresholds

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-083 | Default result count is **10**; a caller may request 1–100. 100 is the hard ceiling. | `utils/config.py:358`; `resources/search.py:98` | direct | |
| ES-084 | User-facing result-count scale with verbatim labels: `FEW` 5 "Few - 5 results (fastest)" · `MEDIUM` 15 "Medium - 15 results (balanced)" · `MANY` 50 "Many - 50 results (comprehensive)" · `MAXIMUM` 100 "Maximum - 100 results (exhaustive)". Default `MEDIUM`. | `search-web/src/utils/searchConfig.ts:22-27`; `SearchConfigModal.tsx:220-223` | direct | |
| ES-085 | User-facing relevance scale with verbatim labels: `STRICT` "Only highly relevant results" · `MODERATE` "Good balance of relevance" · `FLEXIBLE` "Include more diverse results" · `VERY_FLEXIBLE` "Cast a wide net". Default `FLEXIBLE`. The named scale is the rule; the numbers behind it (0 / -3 / -6 / -12) are engine-specific. | `searchConfig.ts:14-19` | translate | |
| ES-086 | Minimum relevance default is **-8.0** on the cross-encoder scale (negative scores are normal for this model). Documented bands: highly relevant -2.0…+5.0 · moderate -6.0…-2.0 · less relevant -10.0…-6.0 · likely irrelevant below -10.0. | `utils/config.py:374`; `services/re_ranker.py:50-68` | engine-specific | |
| ES-087 | **No single document may dominate the result set** — at most **10** chunks per document, and the cap is applied *before* scoring so a long document cannot crowd out a short relevant one. Chunks with no document ID are always kept. | `utils/config.py:354`; `vector_search.py:468-531` | direct | |
| ES-088 | Fixed ranking pipeline order: per-document cap → score → sort descending → drop below minimum → take top N. If everything is filtered out, return empty rather than relaxing the threshold. | `vector_search.py:486-531`; `re_ranker.py:161` | direct | |
| ES-089 | **Low-confidence flag**: if the best score across all candidates is below -9.0, every result is flagged `low_confidence`, the response carries `search_quality: "low_confidence"` and an advisory note is attached. The system tells the user when it thinks it did badly. | `re_ranker.py:109-113, 222`; `search_service.py:311-316` | direct | |
| ES-090 | Candidate fetch depth is 100 documents and 100 chunks before ranking — retrieval is deliberately wide, filtering is late. | `utils/config.py:352-353` | translate | |
| ES-091 | Deduplication key for chunks is document + page + content hash; for documents it is the document ID. **On collision the higher-scoring copy wins.** | `agent_stub.py:2341-2394` | direct | |
| ES-092 | In parallel hybrid search the semantic result wins ties against the keyword result for the same chunk. | `search_strategies/hybrid_parallel.py:330-336` | engine-specific | |
| ES-093 | Merge strategy is a closed vocabulary: `deduplicate` (default), `preserve_all`, `highest_score`. Anything else is a validation error. | `agent_stub.py:1760-1762` | translate | |
| ES-094 | Similar-document lookup excludes the source document itself, and offers exactly two scopes: within this project, or across all projects. Fixed limit of 5. | `vector_search.py:846`; `search-web/src/components/App/Search/SearchResult.tsx:53-57` | direct | |

## 10. Retrieval strategies *(engine-specific — recorded for completeness)*

DEMI has no vector index and no cross-encoder, so most of this section cannot transfer literally.
Two ideas underneath it do: **two-stage document-then-chunk retrieval**, and **an explicit fallback
chain rather than a single failing query**.

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-095 | Six named strategies, closed set: `HYBRID_SEMANTIC_FALLBACK` (default), `HYBRID_KEYWORD_FALLBACK`, `SEMANTIC_ONLY`, `KEYWORD_ONLY`, `HYBRID_PARALLEL`, `DOCUMENT_ONLY`. An invalid name coerces to the default rather than erroring. | `services/search_service.py:174-185`; `utils/config.py:361` | translate | |
| ES-096 | Default strategy is two-stage: find candidate **documents** by pre-computed keywords/tags/headings, then search **chunks within those documents only**. Document-level metadata narrows before content is examined. | `search_strategies/hybrid_semantic_fallback.py:137-183` | translate | |
| ES-097 | Three-tier fallback: if the document stage returns nothing → search all chunks; if that returns nothing → keyword search as last resort. A query never dead-ends on the first miss. | `hybrid_semantic_fallback.py:137-183` | direct | |
| ES-098 | Parallel mode runs both searches simultaneously with a 60s per-branch timeout and a 5s result-collection window; if both fail, retry sequentially. | `hybrid_parallel.py:210-237`; `utils/config.py:355-356` | translate | |
| ES-099 | `DOCUMENT_ONLY` (metadata only, no content, no ranking, newest first, every result scored 1.0) is entered **only on explicit request** — the system no longer auto-routes generic queries into it. | `vector_search.py:250, 1066` | translate | |
| ES-100 | Semantic operations use the rewritten query; keyword operations always use the raw user query. The user's literal words are never lost. | `hybrid_semantic_fallback.py:123`; `hybrid_parallel.py:83, 128` | direct | |
| ES-101 | The response shape switches on what was found: `documents` for metadata-only results, `document_chunks` otherwise. | `search_service.py:318-325`; `base_handler.py:158-176` | translate | |
| ES-102 | Generic-request detection: queries under 2 characters, or of ≤2 words drawn only from the list packages, documents, files, letters, correspondence, reports, studies, assessments, certificates, permits, licenses, orders, agreements, contracts, submissions, comments, responses. | `vector_search.py:941-1038` | direct | |
| ES-103 | **Content-specific override beats generic detection**: a query is never generic if it mentions complaints/concerns/issues/problems/violations/incidents, "about/regarding/related to/concerning", "contain/with/include", "mention/discuss/address", "refers to", environmental/safety/health/regulatory/compliance, impact/effect/consequence, nation/first nation/indigenous/aboriginal/métis/inuit, band/tribe/tribal, or a quoted or "named X"/"called X" proper noun. | `vector_search.py:941-1038` | direct | |

## 11. Ingestion admission

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-104 | Accepted file types: `pdf`; images `jpg, jpeg, png, bmp, tiff, tif, gif`; word `docx` **only**; text `txt, text, log, md, markdown, csv, tsv, rtf`. | `tools/embedder/src/services/file_type_filter.py:8-35` | direct | |
| ES-105 | Explicitly rejected, with reasons on record: `doc` (legacy Word — "use DOCX instead"), `xls`, `xlsx`, `ppt`, `pptx`, archives `zip, rar, 7z, tar, gz`, media `mp4, avi, mov, mp3, wav`, `odt, ods, odp`, CAD `dwg, dxf`, Access `mdb, accdb`. Unknown extensions and files with no extension are also skipped. Spreadsheets and presentations being unsupported is a **business decision worth revisiting for DEMI**. | `file_type_filter.py:37-73` | direct | |
| ES-106 | The extension is checked **from the storage key before download** — an unsupported file costs no bandwidth and no processing slot. | `file_type_filter.py:113-156` | direct | |
| ES-107 | A 0-byte download is skipped with the reason recorded as possible "S3 corruption or access issues" — an infrastructure problem is never silently recorded as a bad document. | `services/loader.py:417-423` | direct | |
| ES-108 | A PDF that cannot be opened, has 0 pages, or does not actually carry a `.pdf` extension fails pre-check and is skipped. | `services/file_validation.py:59-76` | direct | |
| ES-109 | Optional page-count ceiling (`--max-pages N`): documents above it are skipped "to avoid memory/threading issues". There is **no file size limit**. | `file_validation.py:78-83` | translate | |
| ES-110 | Minimum content rules: a Word document with under 10 characters, or a text file with under 10 characters, is skipped as `insufficient_text_content`. PDF markdown extraction yielding under 10 meaningful characters falls back to raw text extraction before giving up. | `file_validation.py:770, 862`; `readers/markdown_reader.py:36-52` | direct | |
| ES-111 | Text encoding ladder, in order: `utf-8, utf-8-sig, latin-1, cp1252, ascii`. All failing → `text_encoding_failed`. | `file_validation.py:827-843` | direct | |
| ES-112 | A document is only queued for ingestion if it carries a storage key; otherwise it is silently skipped. | `main.py` (normal-mode branch) | direct | |

## 12. OCR triggers

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-113 | Scanner fingerprints in PDF creator/producer metadata: `hp digital sending device, scanner, scan, xerox, canon, epson, ricoh`. | `file_validation.py:98-121` | direct | |
| ES-114 | Image-PDF fingerprints: `adobe photoshop, photoshop, image converter, img2pdf, pil, imagick, gimp, paint, snagit, screenshot`. | `file_validation.py:108-121` | direct | |
| ES-115 | Trigger A — first page text is empty or literally `""` / `"-----"` / `"-----\n\n"` → OCR (or image analysis if an image-PDF fingerprint matched). | `file_validation.py:126-135` | direct | |
| ES-116 | Trigger B — scanner fingerprint **and** first-page text under **200 characters** → OCR. | `file_validation.py:98-337` | direct | |
| ES-117 | Trigger C — image-PDF fingerprint **and** first-page text under **500 characters** → convert pages to images and run vision analysis. | `file_validation.py:98-337` | direct | |
| ES-118 | Trigger D — scanner fingerprint even with plenty of text → OCR anyway "for better quality", falling back to standard extraction if OCR fails. Scanner-origin text is distrusted on principle. | `file_validation.py:98-337` | direct | |
| ES-119 | **OCR unavailable + document looks scanned → `skipped`, not `failure`.** A missing capability is not a bad document, and the record stays eligible for reprocessing when OCR is available. | `file_validation.py:98-337`; `loader.py:903-936` | direct | |
| ES-120 | OCR that runs and produces nothing → image-analysis fallback → only then `failure`. | `file_validation.py:170-200` | direct | |
| ES-121 | OCR settings on record: enabled by default, provider `tesseract` or `azure`, 300 DPI, language `eng`. Image analysis: enabled, confidence threshold 0.5, 150 DPI ("avoids Azure 4MB limit"). **English-only OCR is a business decision worth confirming.** | `config/settings.py:166-170, 210-213` | direct | |

## 13. Processing status taxonomy

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-122 | Exactly three outcomes are recorded per document: `success`, `skipped`, `failure`. | `models/vector_models.py:81` | direct | |
| ES-123 | Assignment rule: unsupported format, scanned-without-OCR, over the page limit, and empty files are **`skipped`**. OCR/image-processing errors and extraction errors are **`failure`**. Skipped means "we chose not to"; failure means "we tried and could not". | `loader.py:903-936` | direct | |
| ES-124 | **An exception never downgrades an existing `skipped` to `failure`.** The deliberate decision is preserved and the exception is recorded in the metrics payload instead. | `loader.py:1094-1106` | direct | |
| ES-125 | Zero pages extracted, no readable text on any page, or zero chunks produced all count as `failure`. | `loader.py:982-1063` | direct | |
| ES-126 | **Idempotency**: any document with an existing processing-log row of *any* status is skipped on a normal run. Reprocessing is an explicit act, never a side effect. | `main.py:51-76` | direct | |
| ES-127 | Retry modes are opt-in and status-scoped: `--retry-failed` covers only `failed`, `--retry-skipped` only `skipped`, both flags cover either. | `main.py` | direct | |
| ES-128 | **Retry cleans up before requeueing** — chunks, document row and processing-log row are deleted first, then the document is processed from scratch. Chunks are inserted and never deduplicated, so reprocessing without cleanup would silently duplicate content. | `services/repair_service.py:122-170`; `loader.py:609-628` | direct | |
| ES-129 | Documents upsert by document ID: update in place if present, insert otherwise. | `loader.py:609-628` | direct | |
| ES-130 | A time-boxed run (`--timed N` minutes) submits no new work after the limit, lets in-flight work finish, cancels what is pending, and allows a 30-second grace. | `main.py`; `services/processor.py:249-275` | direct | |
| ES-131 | A crashed worker marks that one document `failure` and processing continues, unless one or fewer workers remain. One bad document never stops a run. | `processor.py:216-236` | direct | |
| ES-132 | **No retention, TTL or versioning rules exist anywhere in EPIC.search.** DEMI has ORCS retention via [[Business-Rules]] BR-06, so this is a gap in EPIC.search, not in DEMI. | — | gap | |
| ES-133 | The database-reset flag is guarded and documented as dev/test only. | `config/settings.py:61` | direct | |

## 14. Chunking

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-134 | PDF chunk size **1000 characters**, overlap **200 characters**. | `config/settings.py:71-72` | direct | |
| ES-135 | Content is split on markdown headers (levels 1–6) **first**, then by size. Headers are retained in the chunk text rather than stripped — the heading is part of the retrievable content. | `services/markdown_splitter.py:42-58` | direct | |
| ES-136 | **Chunking is per page.** Each page is chunked independently, so every chunk has an unambiguous page number. Blank pages are skipped and recorded as 0 chunks. | `loader.py:209-219` | direct | |
| ES-137 | Every chunk carries `page_number` (1-based), its heading path, the storage key, and a denormalised copy of document type and document date — explicitly "for performance (avoid joins)". | `loader.py:236-251` | direct | |
| ES-138 | Word documents use a different rule: paragraph accumulation up to **2000 characters**, **no overlap**. Plain text files use a third: **4000 characters**, no overlap. Three different chunkers is an inconsistency worth a decision, not a rule to copy. | `readers/word_reader.py:240-254`; `file_validation.py:868-889` | gap | |
| ES-139 | Chunk text has markdown stripped and is dropped if empty afterwards. Null bytes are stripped from content and recursively from metadata before storage. | `loader.py:87-129, 227-229` | direct | |
| ES-140 | **No header/footer/table-of-contents stripping rule exists** — only blank-page and empty-chunk skipping. Repeated page furniture enters the index as content. | `loader.py:209-251` | gap | |

## 15. Tagging and keywords

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-141 | A fixed controlled vocabulary of **111 environmental-assessment tags** classifies every chunk. Full list: AboriginalInterests, AccessRoute, AccidentsMalfunctions, Acoustics, AirQuality, Amphibians, AquaticResources, AquaticUse, Address, BenthicInvertebrates, Birds, BorderDistance, ClimateChange, Coaxial, Communities, CommunityWellbeing, Conditions, ContactDetails, Corridors, Culture, CulturalEffects, CulturalSites, Dates, DisturbanceArea, Diversity, DrinkingWater, EconEffects, Economy, Ecosystems, EmployeePrograms, Employment, EmploymentIncome, EnvEffects, EnvOnProject, FNAgreements, FNCommunities, FNInterests, FNTerritories, Finance, FishHabitat, FreshwaterFish, GHG, Geologic, GovEngagement, GreenhouseGas, GWQuality, GWQuantity, Harvesting, Health, HealthEffects, Heritage, HeritageResources, HousingAccommodation, HumanHealth, Income, Infrastructure, L&RUTradPurposes, Labour, LabourForce, LandResourceUse, LandUse, Landmarks, Licenses, Location, Mammals, MarineMammals, MarineResources, MarineSediment, MarineTransportUse, MarineUse, MarineWater, Noise, Objective, OverheadCable, Parks, PersonalInfo, PowerLine, ProjectType, ProponentAddress, ProponentContact, ProponentName, PropertyValues, ProtectedAreas, PublicEngagement, RarePlants, Recreation, RecreationSites, ReserveLands, ResourceUse, Risks, Roads, SensitiveAreas, ServicesInfrastructure, SocialEffects, SoilQuality, SoilQuantity, SurfWaterQuality, SurfWaterQuantity, Telecommunication, TelephoneLine, Terrain, TransmissionLine, TransmissionTower, TransportationAccess, TreatyLands, Vegetation, Vibration, VisualQuality, Waterbodies, Wildlife, WildlifeHabitat, WorkforceDev. | `tools/embedder/src/services/tags/tags_list.py:18-131` | direct | |
| ES-142 | A tag is assigned if **either** the tag string appears literally in the chunk (case-insensitive) **or** it is semantically similar above **0.6**. Literal-OR-semantic, not literal-only. | `services/tags/tag_extractor.py:73-127` | translate | |
| ES-143 | Document-level tags are the union of all its chunk tags, plus any tags produced by image analysis. | `loader.py:264-287, 320-328` | direct | |
| ES-144 | `PersonalInfo` is in the tag vocabulary but nothing acts on it — there is **no PII handling, redaction or gating rule** anywhere. For DEMI this intersects [[Business-Rules]] BR-03/BR-04 and needs a decision. | `tags_list.py:18-131` | gap | |
| ES-145 | Keyword extraction is capped at **5 keywords per chunk** in all three extraction modes, and **15 per document** after dropping near-duplicates above 0.85 similarity. | `services/keywords/keyword_extractor_standard.py:113-212` | translate | |
| ES-146 | Keyword acceptance filters: minimum score 0.15 (standard) or 0.1 (TF-IDF), word length over 2 and under 50, at most 3 words per phrase, not purely numeric, not a URL prefix (`www/http/https/ftp`). | `keyword_extractor_standard.py:113-145` | direct | |
| ES-147 | Domain stopwords excluded from keywords: project, projects, document, documents, assessment, report, section, sections, page, pages, table, figure, appendix, chapter, part, item, items, will, may, shall, would, could, should, must, can, also, however, therefore, furthermore, additionally, respectively, including, such, etc, eg, ie, see, refer, shown, described, noted, within, during, following, according, regarding, concerning. Words that appear in every EA document carry no signal. | `keyword_extractor_standard.py:98-107` | direct | |
| ES-148 | Ingestion-side and query-side keyword extraction **must use the same method** — a mismatch silently degrades recall. The two sample configs currently disagree (`fast` vs `standard`), which is a live defect. | `tools/embedder/sample.env:67` vs `search-vector-api/sample.env:21` | gap | |
| ES-149 | Document-level matching ORs across three fields — tags, headings, keywords — so a hit on any one qualifies the document. Field priority order differs by extraction mode. | `services/vector_store.py:588-632` | translate | |

## 16. Document type taxonomy

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-150 | **2002 Act types (20)**: Request, Letter, Meeting Notes, Comment Period, Plan, Report/Study, Decision Materials, Order, Project Descriptions, Application Information Requirement, Application Materials, Certificate Package, Exception Package, Amendment Package, Inspection Record, Other, Comment/Submission, Tracking Table, Scientific Memo, Agreement. | `tools/embedder/src/config/document_types.py:9-30` | direct | |
| ES-151 | **2018 Act types (23)**: Project Description, Letter, Order, Independent Memo, Report/Study, Management Plan, Plan, Tracking Table, Ad/News Release, Comment/Submission, Comment Period, Notification, Application Materials, Inspection Record, Agreement, Certificate Package, Decision Materials, Amendment Information, Amendment Package, Other, Presentation, Meeting Notes, Process Order Materials. | `config/document_types.py:32-56` | direct | |
| ES-152 | A 44th value, `Unclassified` (`0000000000000000000000000`), is the terminal fallback. Every document gets a type; none is left null. | `config/document_types.py:58-59` | direct | |
| ES-153 | Act membership is derived from the ID prefix: `5cf00c03` / `5d0d212c` → 2002 Act; `5df79dd7` / `5dfc209b` → 2018 Act; anything else → `unknown_act`. | `search-vector-api/src/services/tools_service.py:43-49` | translate | |
| ES-154 | Type resolution order on ingest: treat the value as an ID → else reverse-lookup by human-readable name (case-insensitive) → else `Unclassified`. Source fields tried in order: `type`, `document_type`, `documentType`, `doc_type`, then `documentSource`. | `config/document_types.py:140-166`; `loader.py:648-663` | direct | |
| ES-155 | Type resolution at search time has its own strict priority: chunk metadata type → chunk legacy type → document type → ID lookup → raw ID as last resort. A type is never displayed as blank. | `services/vector_search.py:59-109` | direct | |
| ES-156 | User-facing relabelling, verbatim: `Report/Study` → "Report / Study" · `Decision Materials` → "Decision" · `Application Information Requirement` → **"AIR"** · `Application Materials` → "Application" · `Certificate Package` → "Certificate" · `Amendment Package` → "Amendment" · `Ad/News Release` → "News" · `Process Order Materials` → "Process Order". | `search-web/src/components/Shared/DocumentTypeChip.tsx:55-308` | direct | |
| ES-157 | The frontend chip list is a hardcoded 27 entries and any type not on it renders as **"Unknown"** rather than passing the real name through — a new EPIC document type is silently mislabelled. | `DocumentTypeChip.tsx:313-321` | gap | |
| ES-158 | `documentSource` special mappings on ingest: `COMMENT` → Comment/Submission, `APPLICATION` → Application, `DECISION` → Decision Material, `REPORT` → Report, `CORRESPONDENCE` → Correspondence. The last four map to names that do not exist in the lookup, so they resolve to nothing. | `config/document_types.py:112-118` | gap | |
| ES-159 | The embedder and the search API keep **separate copies** of the type lookup and they have drifted — the API's copy lacks `Unclassified`, so unclassified documents surface as a raw ID at search time. One taxonomy, one owner. | `tools/embedder/src/config/document_types.py` vs `search-vector-api/src/utils/document_types.py` | gap | |

## 17. Access and roles

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-160 | The landing page is the only public route. **Search and statistics require authentication** — there is no anonymous search at all. | `search-web/README.md:3, 16-19` | translate | |
| ES-161 | Login is **BC Gov IDIR only** (`kc_idp_hint: "idir"` is hardcoded). No BCeID, no public account path. | `search-web/src/utils/config.ts:464` | translate | |
| ES-162 | Exactly two roles exist: `viewer` and `admin`, read from the token at `resource_access[clientId].roles`. | `src/models/Role.tsx:1-10` | translate | |
| ES-163 | Authenticated with **zero roles** → `/unauthorized`, not to search. Authentication alone grants nothing. | `src/routes/_authenticated.tsx:33-35` | direct | |
| ES-164 | The no-access message names an owner and a contact channel, verbatim: "If you believe you should have access to AI Search, please contact the Environmental Assessment Office at EAO.ManagementPlanSupport@gov.bc.ca". | `src/components/Unauthorized.tsx:51-58` | direct | |
| ES-165 | An unauthenticated hit on a protected route saves the intended destination and restores it after login. | `_authenticated.tsx:17-23` | direct | |
| ES-166 | **Viewers cannot tune the search.** Their mode is forced to `agent`, strategy to `HYBRID_PARALLEL`, relevance to `FLEXIBLE` and count to `MEDIUM`, regardless of any stored preference. Tuning controls render for admins only. | `src/routes/_authenticated/search.tsx:81-90, 354, 501, 585` | direct | |
| ES-167 | **Documents are never linked directly.** Every file fetch is proxied through the authenticated API and returned as a blob — no storage URL ever reaches the browser. | `src/components/Shared/FileLink.tsx:113-120` | direct | |
| ES-168 | Inline display is restricted to `application/pdf, image/jpeg, image/png, image/gif, text/plain`; everything else is forced to `attachment`. | `search-api/src/search_api/resources/document.py:197-204` | direct | |
| ES-169 | Every search, tools and stats endpoint requires a valid token **and** one of `viewer`/`admin`; 401 unauthenticated, 403 without a role. Health, readiness, version and cache-status endpoints are intentionally public. | `auth.py:69-96`; `resources/ops.py:24-117` | direct | |
| ES-170 | A session expiry is treated as expired 30 seconds early; a 401 triggers one silent renewal, then one retry, then a redirect home. Sign-out revokes tokens and the session is not persisted across browser sessions. | `src/utils/axiosUtils.ts:55-142`; `config.ts:469-470` | direct | |
| ES-171 | **The statistics dashboard is gated on "has any role", not on admin** — a viewer can read per-document processing failures and raw PDF metadata including author and encryption state. | `src/routes/_authenticated/stats.tsx:4-5` | gap | |
| ES-172 | The feedback endpoints (`POST` and `PATCH /search/feedback`) carry **no auth decorator at all** — anyone can submit or overwrite feedback for any session ID. | `resources/search.py:174-293` | gap | |
| ES-173 | `document_status = 'published'` is stored and indexed at ingest but **never used as a search filter**. There is no published/unpublished gating in EPIC.search. DEMI's [[Business-Rules]] BR-04 double-gate is the correct behaviour and EPIC.search does not have it. | `services/vector_db_utils.py:187-190` | gap | |

## 18. Result presentation

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-174 | The AI summary is **always rendered first**, above any documents, in every mode — including the pure-retrieval mode where the "summary" is a canned count string. | `SearchResult.tsx:104-139` | direct | |
| ES-175 | Results are grouped **project → document → chunk**. Chunk results render first, then a divider, then whole-document results. | `SearchResult.tsx:142-313` | direct | |
| ES-176 | **A page number is mandatory on every chunk result**, rendered as a `Page N` chip. | `SearchDocumentChunkCard.tsx:143-157` | direct | |
| ES-177 | Every chunk deep-links to its source document **at the exact page** ("Open document at this page"). | `SearchDocumentChunkCard.tsx:118`; `FileLink.tsx:139-141` | direct | |
| ES-178 | Query terms are highlighted in the chunk text, clamped to 5 lines with an explicit Read More / Read Less above 150px. | `SearchDocumentChunkCard.tsx:72-101` | direct | |
| ES-179 | Every document shows its display name, its raw filename, and a colour-coded type chip. | `SearchDocumentGroupHeader.tsx:259-288` | direct | |
| ES-180 | Ordering is whatever the API returned. **There is no sort control and no client-side re-sorting anywhere.** | `SearchResult.tsx:145-265` | translate | |
| ES-181 | **There is no pagination.** Everything returned renders at once; the only limiter is the result-count setting (ES-084). | `SearchResult.tsx` | translate | |
| ES-182 | PDFs, images, text, CSV and HTML open in a new tab; everything else is force-downloaded. | `FileLink.tsx:16-27, 129-175` | direct | |
| ES-183 | **A relevance score is computed and formatted but never shown to a user** — the component that renders "Relevance: X.XX" is not on any live path. Business should decide whether users see scores. | `SearchPageGroupHeader.tsx:481-490` | gap | |
| ES-184 | The similar-documents view **replaces** the result list and requires an explicit Back action, with the scope named in the header ("Similar Documents (All Projects)" / "(This Project)"). | `SimilarSearchResult.tsx:398-404` | direct | |

## 19. Empty states, errors and timeouts

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-185 | No documents found, in any mode → "No relevant information found." with an empty result set and **HTTP 200**. An empty answer is a valid answer, not an error. | `rag_handler.py:129-141`; `ai_handler.py:256-269` | direct | |
| ES-186 | **Summary generation failure still returns the documents**, with "An error occurred while generating the summary. Please try again later." The retrieval result is never discarded because the AI layer failed. | `base_handler.py:262-265` | direct | |
| ES-187 | If the retrieval service is unreachable, the caller receives empty results with an error status — **not a 5xx**. The user sees "no results", not a crash. Business should confirm this is the right trade-off: it makes an outage indistinguishable from an empty corpus. | `clients/vector_search_client.py:188-232` | translate | |
| ES-188 | Every reference-data call (projects, document types, strategies, stats) swallows its error and returns an empty list; inference then proceeds unscoped. | `vector_search_client.py:302-397` | translate | |
| ES-189 | Unhandled errors return a generic `{"error": "Internal server error occurred"}` — internal detail is never leaked to the client. | `resources/search.py:118-127` | direct | |
| ES-190 | Client HTTP timeout is **330 seconds**, deliberately set "slightly longer than nginx proxy_read_timeout" (300s), so the proxy times out first and the user gets a real message rather than a dead socket. | `axiosUtils.ts:12`; `nginx/nginx.conf.template:100-102` | direct | |
| ES-191 | A running search is **cancellable** by the user. | `search.tsx:514-529` | direct | |
| ES-192 | Loading state is explicit: "please wait while we search for your documents..." plus a skeleton of one summary block and three result cards. | `SearchSkelton.tsx:210-229` | direct | |
| ES-193 | An empty or whitespace-only query is rejected silently — no request is sent. | `search.tsx:242` | direct | |
| ES-194 | Search error copy, verbatim: heading "Search Error", body the error message or "An error occurred while searching. Please try again.", footer "If the problem persists, please contact support." | `search.tsx:615-623` | direct | |
| ES-195 | A malformed response is treated as an error rather than an empty result; a missing document array is coerced to empty with a warning. | `search.tsx:194-221` | direct | |
| ES-196 | If the project list **or** the document-type list fails to load, the whole search page redirects to an error page — search is unavailable without its taxonomy. | `search.tsx:274` | direct | |
| ES-197 | Reference lists (projects, types, strategies) are cached client-side for **60 minutes**, with stale-cache fallback if the API fails and an empty-list fallback if there is no cache. | `hooks/useProjects.tsx:13-59` | translate | |
| ES-198 | **There is no zero-results empty state on the main search path** — when nothing matches, the summary box renders alone with no "no results" message and no suggestion to broaden filters. | `SearchResult.tsx:102-139` | gap | |
| ES-199 | The generic error page tells the user to "contact our support team at" and then renders **an empty link** — no channel is actually given. | `ErrorPageContent/index.tsx:380-392` | gap | |

## 20. Feedback and telemetry

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-200 | **A feedback session is created for every single query** and its ID returned to the client; the full result is stored server-side against it. Feedback is always possible without the user re-describing what they searched. | `resources/search.py:106-113` | direct | |
| ES-201 | The feedback prompt is always visible on the search page, even before any search has run: "Please provide us your feedback on this search." | `FeedbackControl.tsx:203` | direct | |
| ES-202 | Entry is a thumbs up / thumbs down; either opens the same full modal. Overall feedback vocabulary is exactly `up` / `down`. | `FeedbackControl.tsx:207-230`; `schemas/search.py:282-320` | direct | |
| ES-203 | Four 1–5 ratings, all defaulting to 3, verbatim questions: "Did you find the AI summary helpful?" · "Did you find the AI summary accurate?" · "Did you find the AI document search results helpful?" · "Did you find the AI document search accurate?" Helpfulness and accuracy are measured **separately**, and summary is measured separately from retrieval. | `FeedbackModal.tsx:36-49` | direct | |
| ES-204 | Two free-text prompts, verbatim: "What can we do to improve this AI summary? What information would you find more helpful than what was provided?" and "What can we do to improve this AI document search? What documents should have been included? What documents included in the results should not have been included?" | `FeedbackModal.tsx:193, 290` | direct | |
| ES-205 | **No feedback field is required.** Submit works with nothing filled in. | `FeedbackModal.tsx:68-87` | direct | |
| ES-206 | Confirmation copy, verbatim: "Thank you for your feedback!" / "Your input helps us improve the AI summary experience for everyone." | `FeedbackModal.tsx:333-336` | direct | |
| ES-207 | Every extracted parameter records **where it came from**: `supplied` · `llm_extracted` · `llm_sequential` · `llm_parallel` · `pattern_extracted` · `fallback`. Only the `llm_*` values count as "AI extracted" in metrics. Provenance is auditable per query. | `ai_handler.py:208-225` | direct | |
| ES-208 | `search_quality` is a reported label with a closed vocabulary: `not_applicable` (out of scope), `low_confidence`, `agent_processed`, `error`, `unknown`. | `ai_handler.py:78`; `search_service.py:311-316` | direct | |
| ES-209 | Processing-log status vocabulary surfaced in the stats dashboard is exactly `success` / `failure` / `skipped`, with per-project success rates to one decimal. | `src/models/Stats.ts:213` | direct | |

## 21. Location and consent

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-210 | Location sharing is **opt-in only and off by default**. | `LocationContext.tsx:39-46` | direct | |
| ES-211 | Consent copy, verbatim: "Use my location for nearby results" / **"Your location is only used for search and not stored"**. | `LocationControl.tsx:66, 75` | direct | |
| ES-212 | Documented policy: "No location data is sent without explicit user consent" · "Location data is only cached locally" · "No server-side storage of location data" · "24-hour automatic cache expiry" · "User can manually clear location data anytime". | `search-web/DOCUMENTATION.md:330-339` | direct | |
| ES-213 | Browser permission denial auto-disables the feature and clears any cached data. | `LocationContext.tsx:86-92, 210-215` | direct | |
| ES-214 | Location is only used to influence a search when the query scores above **0.7** on a location-intent classifier — weighted patterns: "closest to me" 0.95 · "in my area"/"where I live"/"around me" 0.9 · "within N km" 0.8 · "near X"/"local"/"distance" 0.7 · "closest/nearest" 0.6 · "location/geographic" 0.4; with penalties of -0.3 for document-structure questions and -0.2 for who/what/when and definitional queries. Having location does not mean using it. | `search-vector-api/src/resources/query_enhancement.py:11-66` | direct | |
| ES-215 | **The stated cache expiry conflicts with the enforced one** — the docs and the request layer say 24 hours, the context expires at 30 minutes. | `LocationContext.tsx:32` vs `axiosUtils.ts:41-46` | gap | |
| ES-216 | **Location is attached to any request whose URL contains `/search`** — including feedback and similarity calls, not only queries. Broader than the consent copy implies. | `axiosUtils.ts:72-87` | gap | |
| ES-217 | **Raw coordinates are sent to a third party** (OpenStreetMap Nominatim) for reverse geocoding. The consent copy does not mention this, and "only used for search and not stored" is not a promise EAO can make about a third-party service. | `LocationContext.tsx:125-137` | gap | |

## 22. Data provenance

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-218 | Stated policy: "All data processed by EPIC.search originates from publicly available sources, though storage and access methods are secured." | `documentation/DATAFLOW.md:5` | direct | |
| ES-219 | Stated policy, verbatim: **"No private or restricted data is used in this system."** DEMI's sensitivity ladder ([[Business-Rules]] BR-03) means DEMI **cannot** make this claim — the rule is recorded here precisely because DEMI must diverge from it. | `DATAFLOW.md:10-12` | translate | |
| ES-220 | The index holds only embeddings, text chunks, public metadata and source references. | `DATAFLOW.md:160-164` | direct | |
| ES-221 | Temporary document copies are deleted after processing. | `DATAFLOW.md:127` | direct | |
| ES-222 | **Ingestion is manually triggered** — "The document embedding process is currently manually triggered". There is no freshness guarantee on the corpus and no rule stating one. | `DATAFLOW.md:175` | gap | |
| ES-223 | All internal services use private endpoints; network rules block external access; least privilege. | `documentation/INFRASTRUCTURE.md:53-80` | direct | |
| ES-224 | Deployment status of record: **test only, prod "Planned"**. | `INFRASTRUCTURE.md:65` | direct | |
| ES-225 | Known security defect on record: **auth tokens are logged in plain text server-side**. | `documentation/ARCHITECTURE-AUDIT.md:372-387` | gap | |

## 23. Cost and performance policy

| ID | Rule | Source | Fit | Status |
|---|---|---|---|---|
| ES-226 | Summary length constraint, verbatim: **"2-3 paragraphs maximum"**, professional language for stakeholders, focused only on information relevant to the query, highlighting regulatory considerations, project implications and critical findings; avoid lengthy legal or technical excerpts. Conversational responses are capped at 1–2 short paragraphs with no headers or bullets unless critical. | `.../openai/openai_summarizer.py:172-204` | direct | |
| ES-227 | LLM generation settings: temperature 0.3 for summaries, **0.1 for every classification, validation and extraction call** — decisions are near-deterministic, prose is not. | `config.py:110-112`; `openai_query_validator.py:94` | direct | |
| ES-228 | Context budgeting reserves 25–30% overhead and caps each document's contribution (3000 chars OpenAI / 2000 Ollama), appending "[Content truncated due to context limits...]" when it overflows — truncation is disclosed, not silent. | `openai_summarizer.py:229-262` | direct | |
| ES-229 | Within a document, only lines containing environmental assessment, EAO, compliance, mitigation, regulatory or permit are passed to the summarizer; if none match, the first 500 lines are used. | `openai_summarizer.py:239-247` | translate | |
| ES-230 | **Chunk relevance filter before summarization** (agent mode): only the first 10 chunks per search are checked, with the instruction verbatim **"Only include chunks that directly answer or relate to the query. Exclude chunks that are tangentially related or off-topic. Be strict - better to filter out borderline cases."** If the filter itself fails, all chunks are kept (fail-open). | `agent_stub.py:992-1137` | direct | |
| ES-231 | Fallback summary when the LLM fails: "Found {N} relevant documents related to '{query}'" plus document types, the first 3 titles, "... and N more documents", and "Please review the individual documents for detailed information." | `openai_summarizer.py:265-283` | direct | |
| ES-232 | Cost of record: 6–8 LLM calls and 20,000–25,000 tokens per query, estimated **$0.20–0.40 per query**. The audit recommends collapsing to 1–2 calls and replacing the AI router with free heuristics. | `documentation/ARCHITECTURE-AUDIT.md:10-24, 84-177` | direct | |
| ES-233 | The **only numeric performance gate in the repo**: "Response Time > 10s? → Yes → Scale Up DB". Current average is ~25s with cold starts up to 40s. | `benchmarks/az/Performance-Analysis.md:176-187` | translate | |
| ES-234 | Worst case exceeds the 300s server timeout — "user sees spinning loader for 5-10 minutes". | `documentation/PERFORMANCE-INVESTIGATION.md:1, 28, 263` | gap | |
| ES-235 | **There are no accuracy targets, no eval harness and no acceptance thresholds.** The sole quality check is one manual question ("Who is the main proponent in the Coyote Hydrogen project?") against a 6-document corpus, assessed subjectively — and one recorded run returned a **wrong answer** with no failure criterion. | `benchmarks/az/Initial Setup and Benchmarks.md:145-146, 316, 460` | gap | |
| ES-236 | Cost governance gap on record: the AI service is provisioned at 75,000 TPM with "no autoscaling, no budget alerts, and no spending caps". | `ARCHITECTURE-AUDIT.md:409-411` | gap | |

## 24. Defects and missing rules — do not repeat in DEMI

These are the items most worth walking business through. Each is either a rule EPIC.search should
have and does not, or a rule it has that does not work.

| ID | Issue | Source | Status |
|---|---|---|---|
| ES-237 | **No AI disclaimer anywhere in the product.** The AI summary renders first, as plain body text, with no provenance label, no "AI-generated" badge, no confidence indicator and no instruction to verify against source documents. There is also no terms of use and no privacy policy in the frontend. The feedback modal asks users "Did you find the AI summary accurate?" — the product knows accuracy varies and tells the user nothing. For a government AI product this is the single largest gap. | `SearchResult.tsx:104-139` | |
| ES-238 | **The summarizer prompts contain no grounding constraint.** There is no "answer only from the provided context", no citation requirement, no no-fabrication instruction in either summarizer. The only anti-hallucination controls anywhere are the agent-mode chunk filter (ES-230) and the "don't invent entities" rule on query variations (ES-033). | `openai_summarizer.py:172-204` | |
| ES-239 | **`auto` mode is dead.** It calls `analyze_query_complexity(...)`, but the class only defines `analyze_complexity(...)`. Every auto-mode query therefore throws and silently degrades to `ai` mode. A routing tier that never runs is worse than no routing tier — nobody knows the feature is off. | `search_service.py:217` vs `base_query_complexity_analyzer.py:61` | |
| ES-240 | **Default mode contradicts its own comment**: `searchConfig.ts` returns `'agent'` under the comment `// Default to RAG mode`. Users get the most expensive mode by default (ES-232). | `searchConfig.ts:86` | |
| ES-241 | The feedback endpoints are unauthenticated (ES-172) — feedback for any session can be submitted or overwritten by anyone. | `resources/search.py:174-293` | |
| ES-242 | The stats dashboard is not admin-gated (ES-171). | `stats.tsx:4-5` | |
| ES-243 | No published/unpublished search gating exists (ES-173), despite the field being stored and indexed. | `vector_db_utils.py:187-190` | |
| ES-244 | No zero-results empty state (ES-198). | `SearchResult.tsx:102-139` | |
| ES-245 | The agent's own tool description says **"NO temporal/date filtering is available"** and **"NO geographic/location filtering is available"**, and is immediately followed by a section instructing it to use `location`, `project_status` and `years`. The model is given contradictory instructions in one prompt. | `agent_stub.py:1149-1183` | |
| ES-246 | **Hardcoded keyword stuffing in agent mode**: "before/prior/earlier" appends the literal years `2019 2018 2017` and status `historical`; "recent/latest/current" appends `2023 2024 2025`. These dates are frozen in source and will silently rot. | `agent_stub.py:1244-1334` | |
| ES-247 | The location-extraction rules in the RAG-summary handler are dead code — the keyword list and the assignment exist, but no caller reads the result. | `rag_summary_handler.py:245-259` | |
| ES-248 | Configuration drift between components on values the code itself warns must match: keyword extraction mode (ES-148), the document-type lookup (ES-159), the re-ranker batch size (config says 8, the function default says 32), and the strategy fallback (documented default `HYBRID_SEMANTIC_FALLBACK`, exception path falls back to `HYBRID_PARALLEL`). | `utils/config.py:359` vs `re_ranker.py:38`; `vector_search.py:320` | |
| ES-249 | The stated rationale for the term cap is backwards in the same way DEMI's own `MAX_TERMS` comment is — worth checking both. See [[Search-and-Retrieval]]. | `agent_stub.py` / DEMI `src/search/ai-search.js` | |
| ES-250 | The product name is inconsistent: the browser title is "EPIC.centre" while everything else says "EPIC.Search" / "AI Search". | `search-web/index.html:7` | |

---

## Notes for the validation session

Suggested order, highest value first:

1. **§1 scope and refusal** and **§24 defects** — these are policy questions only business can answer, and ES-237/ES-238 are the ones with real exposure.
2. **§5 document-type inference** and **§16 taxonomy** — DEMI needs a type taxonomy decision regardless, and the cross-Act expansion rule (ES-050) is the single most reusable rule in this document.
3. **§11–§13 ingestion** — accept/reject, OCR triggers and the skipped-vs-failure distinction map straight onto DEMI's [[Extraction-Pipeline]].
4. **§6 filter precedence** and **§9 limits** — cheap to adopt, and ES-058/ES-060/ES-087 prevent whole classes of bad results.
5. **§17 access** — mostly *not* portable. EPIC.search is IDIR-only with no public tier and no published-flag gating; DEMI has a five-level sensitivity ladder and a public double-gate ([[Business-Rules]] BR-03, BR-04, [[ADR-004-Read-ACL-Authorization-Model]]). Read this section as a contrast, not a template.

Rules marked **Valid** get promoted into [[Business-Rules]] with new `BR-` numbers, keeping the
`ES-` number as a provenance reference.
