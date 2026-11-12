# ADR-013: Stored per-project AI summaries

## Status

Proposed.

## Context

The reference page this models is a per-project status page: eyebrow, status card, timeline,
conditions, First Nations consulted, compliance, key documents. Some of it is facts already on the
project record and document index. The rest is prose or extracted lists that only a model can
produce: a condition summary, a paragraph on the newest inspection, a status sentence.

DEMI already has one AI surface, the query-time summarizer over BM25 results
([[ADR-006-AI-Summarization-over-BM25]]). This one summarizes one project's own documents, not a
search result set, and it does not run on every page view.

## Decision

Generate each project's summary once, offline, by a script. Store the result. The page reads the
stored record and never calls a model.

The page is instant, cost is bounded per generation rather than per view, and the design needs one
new container.

### Mechanism

1. A generation script reads the project record and picks source documents by type and title
   pattern, never by id, so it runs unmodified for any project. It pulls every extracted chunk of
   each picked document and makes one model call per section, scoped to a single document's chunks.
   Output is one record in Cosmos container `projectSummaries`, keyed by project id.
2. `GET /api/projects/:id/summary` returns the stored record, 404 when none. It is staff-only
   (`authMiddleware`). Facts on the page (document counts, dates) come from `GET /projects/:id` and
   the document index, read live.
3. A section with no usable source gets no model call and stores `null`, because a model asked to
   summarize nothing answers from its own knowledge. `sectionErrors` records the reason.
   The reasons are `no_document` (nothing to pick from), `not_extracted` (a document was picked but
   has no chunks yet), `no_chunks`, `no_source`, `empty`, `not_json`, `truncated` and
   `context_overflow`, plus the federal-only reasons below. For `not_extracted`,
   `sectionSources.<name>` carries `{documentId, displayName}` so the page can link the file.

### Facts computed by code, never by the model

`facts` (document counts, dates, document ids) comes from the documents index, computed in
`src/ai/project-summary.js`. The model never sees these numbers and cannot contradict them.

Only prose and extracted lists that no query can produce go to the model. These are a status
sentence, grouped condition summaries with one-liners, a compliance paragraph from the newest
Inspection Record, and First Nations names.

The generator uses only published, public-readable documents, for every section and for `facts`.
The record carries `sourceAccess: "public"`. `PUT /projects/:id/summary` rejects a record without it
(400), `GET` withholds a stored record without it, and the generator's `--section` merge refuses to
merge into one.

### Grounding gates

Every model reply passes three checks, each dropping rather than repairing:

1. **JSON shape.** A reply that is not the section's declared shape is rejected whole.
2. **Citation range.** A citation number outside the numbered source list is dropped, not
   renumbered onto a real source.
3. **Number and date grounding.** A bullet carrying a figure of four or more digits, or a date, that
   does not appear in the document it cites is dropped whole. The check runs against every chunk of
   the cited document, because the model sees only a window of a long document and can cite a figure
   printed outside it.

The project name is a stored field with no constraint, so it is sanitised before it enters a prompt:
quotes removed, whitespace collapsed, 200 characters at most. Without that, a name could carry
instructions.

Citations are numbered once, record-wide, across every section, so a section's citation list and
the footer's source list mean the same source.

Key-document links (`facts.keyDocuments`) prefer an English title where the registry filed both. A
role filled only by a French document carries `languageFlag: 'fr'`.

`timelineEvents` reads the whole source document in batches sized to the model's context window,
because a project's chronology can put its last events on the last page. The batches merge into one
timeline, newest first, with duplicate events collapsed.

### The federal section: DEMI first, the IAAC registry as fallback

Every project with a federal assessment has a Decision Statement on the public Impact Assessment
Agency of Canada registry (`iaac-aeic.gc.ca/050/evaluations`, HTML only, no API). When DEMI has no
extracted federal document, `src/ai/federal-source.js` reads the registry instead.

It resolves the project's CEAR id from the `CEAALink` field, or by a title-matched search when that
field is blank. It reads the key-document list, falling back to the full list.

It picks the newest Decision Statement; an "Updated" one wins only when it is at least as new as
the plain one. It converts that PDF to text with `pdftotext -layout`, one chunk per PDF page so a
citation carries the page number the registry printed.

`FEDERAL_SOURCE=off` turns the fallback off. The path is capped at 5 requests per project, 5 seconds
apart per the registry's `robots.txt` `Crawl-delay`, and results are cached for the run.

Citations from the registry carry `source: 'iaac'` and the PDF's `url` instead of a `documentId`. A
host without `pdftotext` answers `no_pdf_extractor` and the section is not generated.

Federal-only reasons:

- `no_federal_decision`: the registry lists the project but no Decision Statement.
- `federal_decision_unreadable`: a Decision Statement row exists but its PDF gave no text. It is
  never stored as `no_federal_decision`, which would claim no decision was issued. The warning log
  names the cause: `no_pdf_link`, `pdf_fetch_failed:<status>`, `request_budget_spent`,
  `no_pdf_extractor`, `pdf_extract_failed` or `no_text`.
- `federal_source_unavailable`: the registry could not be reached or its page could not be parsed.

When the registry has no matching project either, the section reports the absence DEMI would have
reported (`no_document` or `not_extracted`).

### First Nations names: extraction and a deterministic join

No Eagle or DEMI field says which nations a project consulted. The generator runs a keyword search
for "First Nation" over the project's chunks, reads the matching public documents' passages (capped
at 40), and extracts names from them. The model returns names and citations only,
`[{name, citation}]`.

Code then joins each name to a row of the DEMI `lists` container (kind `Organization`, `companyType`
"Indigenous Group") by a normalised name.

Normalisation strips diacritics, apostrophes and colons. It drops a leading "the" and trailing
generic words ("First Nation", "Band", "Tribal Council"). A small alias table resolves pairs no
rule reduces (for example "Beecher Bay" / "Scia'new").

Address and website come from the matched row, never from the model. A wrong postal address on a
government page about a First Nation is worse than a wrong summary sentence.

An unmatched name is kept with `organizationId: null` and renders with its citation and no contact
card. The generator logs it with its normalised key, which is the input for a new `NATION_ALIASES`
entry.

### Provider: Foundry or Ollama, priced the same

`PROJECT_SUMMARY_PROVIDER` selects `foundry` (the account [[ADR-006-AI-Summarization-over-BM25]]
already runs) or `ollama`, a LAN host (`http://192.168.3.8:11434`, no auth, reachable only from a
workstation). Whatever provider ran, the record prices usage tokens at the Foundry CAD rates. It
stores the model that ran (`model`) apart from the model the cost is priced against
(`pricedAs: 'gpt-4.1-mini'`), so runs on either provider stay comparable. The rates are CAD per
million tokens, set by `SUMMARY_COST_PER_MTOK_IN` and `SUMMARY_COST_PER_MTOK_OUT`. The cost is an
estimate, not an invoice figure.

Cosmos and AI Search are private-endpoint only, so the generator talks to the DEMI API through an
adapter (`src/ai/project-summary-sources.js`): `GET /api/documents/:id/chunks` for extracted text and
`PUT /api/projects/:id/summary` to store the record. The same ACL that gates a normal API caller
gates the generator's reads and write.

The script is a dry run unless `--live` is given: it prints the record and its cost and writes
nothing. `--out` saves a dry-run record to a file. `--store <file>` uploads that file unchanged,
with no generation, merge or edit, and refuses a file for another project.

`--store` exists because a generation takes minutes and the staff token lasts five, so a good record
can fail to upload. Storing it again retries the upload and gives no second chance to change the
text. The script needs `DEMI_API_URL`, a staff token in `DEMI_TOKEN` (or `DEMI_API_KEY`) and
`SUMMARY_ENABLED=true`.

Every API read (documents, chunks, organizations) happens before the first model call. A workstation
run uses a staff token that expires after five minutes, and one model call can take longer.

Ollama calls use `node:http`, not `fetch`. Undici fails after 300 seconds without response headers,
and Ollama sends none until the whole reply is generated.

## Consequences

- The page is a point read. No page view triggers a model call or carries model latency or cost.
- Freshness is a property of when the generator last ran. A project whose documents changed after
  generation shows a stale summary until regenerated, and nothing detects this yet (Path to
  production, step 4).
- A summary row carries no ACL of its own. It inherits the project's: the read endpoint re-checks
  the caller's access against the project, not the stored record, as `GET /projects/:id` does. A
  caller who cannot read the project gets 404, whether or not a record exists.
- The design reuses the Foundry account, token helper and cost estimator built for
  [[ADR-006-AI-Summarization-over-BM25]]. It adds one Cosmos container and one adapter layer, not a
  second model deployment.

## Rejected alternatives

### Live generation on every page visit

Rejected. It couples page latency to model latency, costs once per view instead of once per
generation, and gives no natural point for a human review gate before publication. The page's
content does not change between visits in the same day.

### A Track feed for First Nations consulted

Rejected. [[ADR-009-Track-Feed]] does not cover nations, and Track nation data is not pulled. The
source of truth for which nations a project consulted is that project's own documents.

## Path to production

Ordered by dependency.

1. **Quality gates in the generator.** JSON schema validation and the grounding checks above exist.
   Add an eval set (a reference project plus five of different ages, rubric scored), re-run on any
   prompt or model change.
2. **Human review.** A `reviewed` flag and per-section hide on the record, an edit-and-approve
   screen in `eagle-demi-admin`, and an unmatched report for the nation alias table. Nothing shows
   to the public until reviewed.
3. **Refresh.** A backfill script over all projects, then a timer (`refreshProjectSummaries` on
   `%PROJECT_SUMMARY_SCHEDULE%`) for projects whose documents index high-water moved since
   `generatedAt`. Refresh requires re-review and keeps the old version.
4. **Serving to the public.** Anonymous `GET /api/projects/:id/summary` under the existing
   redaction boundary, with cache headers, and a summary tab in eagle-public.
5. **Prod AI account.** Needs BC Gov AI Services Hub approval and the private-endpoint setup
   ([[ADR-006-AI-Summarization-over-BM25]]). `summaryEnabled` is off in prod.
6. **Ops.** A trace per generation (project, tokens, cost, duration, failures), alerts on failure
   rate and on the environment's AI budget alert, and a runbook in this wiki.
7. **Disclosure and feedback.** A "machine-generated, reviewed by EAO staff on <date>" label, a
   link to the cited documents, a report-an-error link, and wording checked against BC Gov
   generative AI guidance before public release.
8. **Docs and tests.** An eagle-dev-guides.wiki entry for the eagle-public side, and tests on the
   generator, the gates and the screen.

## Limitations

- `phaseHistory` rows carry no date. The timeline merges dated fact rows with dated events
  extracted from the documents, but the phase rows stay undated.
- Ollama's default context window is 4k tokens and truncates a longer prompt silently, with no error
  and no warning. Schedule B alone runs around 20k tokens, so `num_ctx` must be set on every Ollama
  call (`PROJECT_SUMMARY_OLLAMA_CTX`, default 65536). `contextOverflow` refuses a prompt over
  `num_ctx - num_predict`.
- To tune one section's prompt, edit its string in `src/ai/project-summary-prompts.js`, bump
  `PROMPT_VERSION`, and re-run only that section with `--section <name> --out <file>`.

## References

- [[ADR-006-AI-Summarization-over-BM25]] — the Foundry account, token helper and cost estimator
- [[ADR-009-Track-Feed]] — why a Track nations feed is not the answer
- [[Frontend]] — the Project summary screen
- `src/ai/federal-source.js` — the IAAC registry reader for the `federal` section's fallback
