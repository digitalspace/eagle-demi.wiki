# ADR-013: Stored per-project AI summaries

## Status

Proposed. Demo on test, 2026-09-08: one project, Site C Clean Energy (DEMI id `272`, Eagle
`588511a0aaecd9001b82316d`), generated once by a script and stored. No timer, no backfill, no
prod path yet — see Path to production below.

## Context

The reference page this models is a per-project status page: eyebrow, status card, timeline,
conditions, First Nations consulted, compliance, key documents. Some of that page is facts already
on the project record and document index. Some of it is prose or an extracted list that only a
model can produce — a condition summary, a paragraph on the newest inspection, a status sentence.

DEMI already has one AI surface, the query-time summarizer over BM25 results
([[ADR-006-AI-Summarization-over-BM25]]). This is a second one, shaped differently: it summarizes
one project's own documents, not a search result set, and it does not run on every page view.

## Decision

Generate each project's summary once, offline, by a script. Store the result. The page reads the
stored record and never calls a model.

### Mechanism

1. A generation script reads the project record, picks source documents by type and title pattern
   (not by id — the ids in the prototype are Site C's, and an id-keyed picker would generate one
   project and silently return nothing for the other 381), pulls every extracted chunk of each
   picked document, and makes one model call per section, each call scoped to a single document's
   chunks. Output is one record in Cosmos container `projectSummaries`, keyed by project id.
2. `GET /api/projects/:id/summary` returns the stored record, 404 when none. Facts on the page
   (document counts, dates) come from `GET /projects/:id` and the document index, read live.
3. A section with no matching source document gets no model call and stores `null`. A model asked
   to summarize nothing answers from its own knowledge, and on a regulatory registry that is the
   failure mode that matters most. Sections are generated only from documents whose text has
   already been extracted; a section with no usable source is stored as `null` with a reason
   (`no_document`, `no_chunks`, `no_source`, `empty`, `not_json`, `truncated`, `context_overflow`)
   recorded in `sectionErrors`.

This is why the page is instant, cost is bounded per generation rather than per view, and the
prototype needs no new infrastructure beyond one container.

### Facts computed by code, never by the model

`facts` — document counts, dates, document ids — comes from the documents index, computed in
`src/ai/project-summary.js`. The model never sees these numbers and cannot contradict them. Only
prose and extracted lists that no query can produce go to the model: a status sentence, grouped
condition summaries with one-liners, a compliance paragraph from the newest Inspection Record, and
First Nations names.

The generator uses only published, public-readable documents for every section and for the facts
block. The record carries `sourceAccess: "public"`. The generator's `--section` merge (regenerating
one section of an existing record) refuses to merge into a stored record that lacks the field.

### Grounding gates

Every model reply passes three checks, each dropping rather than repairing:

1. **JSON shape.** A reply that is not the section's declared shape is rejected whole.
2. **Citation range.** A citation number outside the numbered source list is dropped, not
   renumbered onto a real source.
3. **Number and date grounding.** A bullet carrying a figure or date that does not appear in the
   chunk it cites is dropped whole. A hallucinated condition reads exactly like a real one until its
   numbers are checked against the source.

Citations are numbered once, record-wide, across every section, so a section's citation list and
the footer's source list mean the same source.

### First Nations names: extraction and a deterministic join

No Eagle or DEMI field says which nations a project consulted. The generator runs a keyword search
for "First Nation" over the project's chunks in the search index, reads the matching public
documents' passages, and extracts names from those, capped at 40 passages. The model returns names
and citations only, `[{name, citation}]`. Code then joins each name to a DEMI `lists` container Organization row
(kind `Organization`, `companyType` "Indigenous Group", 246 rows on test), by normalised name with
generic words ("First Nation", "Band", "Tribal Council") stripped. Address and website come from
the matched Organization row, never from the model — a wrong postal address on a government page
about a First Nation is a different class of error from a wrong summary sentence, and the join
makes it structurally impossible. An unmatched name renders with its citation and no contact card;
the generator logs it as input to an alias table.

### Provider: Foundry or Ollama, priced the same

`PROJECT_SUMMARY_PROVIDER` selects `foundry` (the account [[ADR-006-AI-Summarization-over-BM25]]
already runs) or `ollama`, a LAN host (`http://192.168.3.8:11434`, no auth, reachable only from a
workstation). The one-time demo run uses Ollama so it needs no devbox or Foundry access. Whatever
provider ran, the record always prices usage tokens at the Foundry CAD rates and stores which model
actually ran (`model`) separately from what the cost is priced against (`pricedAs: 'gpt-4.1-mini'`),
so a run with no cash cost and a deployed run stay comparable.

Cosmos and AI Search are private-endpoint only, so the generator does not talk to them directly. It
talks to the DEMI API instead, through an adapter (`src/ai/project-summary-sources.js`): `GET
/api/documents/:id/chunks` for extracted text, `PUT /api/projects/:id/summary` to store the record.
The same ACL that gates a normal API caller gates the generator's reads and write.

## Consequences

- The page is a point read. No page view triggers a model call, no page view has model latency or
  per-view cost.
- Freshness is a property of when the generator last ran, not of the page. A project whose
  documents changed after generation shows a stale summary until regenerated. Nothing catches this
  in the prototype; see Path to production.
- Cost is bounded and predictable per generation, not per view. Unverified estimate: Schedule B
  plus a few documents runs 50-100k prompt tokens per project (0.05-0.10 CAD); backfilling all 382
  projects would run about 40 CAD.
- A summary row carries no ACL of its own — it inherits the ACL of the documents it was generated
  from, indirectly, through the project. The read endpoint re-checks the caller's access against
  the project, not the stored record, exactly as `GET /projects/:id` does. A caller who cannot read
  the project gets 404, whether or not a record exists.
- `PUT /projects/:id/summary` rejects a record without `sourceAccess: "public"` (400).
  `GET /projects/:id/summary` withholds a stored record that does not carry it, so the
  project-level read gate above is sufficient.
- Reuses the Foundry account, token helper, and cost estimator already built for
  [[ADR-006-AI-Summarization-over-BM25]]; adds one Cosmos container and one adapter layer, not a
  second model deployment.

## Rejected alternatives

### Live generation on every page visit

Rejected. It couples page latency to model latency, costs once per view instead of once per
generation, and gives no natural point to add a human review gate before publication. The reference
page's content (status, conditions, compliance) does not change between visits in the same day, so
paying per-view buys nothing.

### A Track feed for First Nations consulted

Rejected. [[ADR-009-Track-Feed]] does not cover this and no such feed is asked for. Track
indigenous nation data is not pulled and not planned; the source of truth for which nations a
project consulted is that project's own documents, not a separate feed.

## Path to production

Ordered by dependency. The prototype above is stage 0.

1. **Source filter.** Generate only from documents the public can read (`read[]` public,
   published parent), so stored text can never carry staff-only content.
2. **Quality gates in the generator.** JSON schema validation and the grounding checks above,
   already built; add an eval set (Site C plus five projects of different ages, rubric scored),
   re-run on any prompt or model change.
3. **Human review.** A `reviewed` flag and per-section hide on the record; an edit-and-approve
   screen in `eagle-demi-admin`; nothing shows to the public until reviewed. Alias table for nation
   names with an unmatched report.
4. **Refresh.** Backfill script over all projects, then a timer (`refreshProjectSummaries` on
   `%PROJECT_SUMMARY_SCHEDULE%`) for projects whose documents index high-water moved since
   `generatedAt`; re-review required after refresh, old version kept.
5. **Serving to the public.** Anonymous `GET /api/projects/:id/summary` under the existing
   redaction boundary, with cache headers; eagle-public gets a summary tab behind the same
   `SEARCH_API_PATH`-style kill switch eagle-api mode already uses.
6. **Prod AI account.** Needs BC Gov AI Services Hub approval and the private-endpoint dance
   ([[ADR-006-AI-Summarization-over-BM25]]); `summaryEnabled` is off in prod today.
7. **Ops.** A trace per generation (project, tokens, cost, duration, failures); alert on failure
   rate and on the environment's AI budget alert; a runbook in this wiki.
8. **Disclosure and feedback.** A consistent "machine-generated, reviewed by EAO staff on <date>"
   label, a link to the cited documents, a report-an-error link, wording checked against BC Gov
   generative AI guidance before public release.
9. **Docs and tests.** This ADR kept current, the [[Frontend]] page, an eagle-dev-guides.wiki entry
   for the eagle-public side; tests on the generator, the gates, and the screen.

## Limitations

- The demo covers one project, Site C. The generator picks source documents by type and title
  pattern rather than by id specifically so it runs unmodified against any project id, but only
  Site C has been exercised.
- Site C has no Section 11 Order document in DEMI's registry, so First Nations names come from the
  certificate or Assessment Report instead, which is a weaker source for that specific fact.
- `phaseHistory` rows carry no date; the timeline merges dated fact rows with extracted dated
  events from the documents, but the phase rows themselves stay undated.
- Ollama's default context window is 4k tokens and truncates a longer prompt silently, with no
  error and no warning — the only symptom is a short answer that looks fine. Schedule B alone runs
  around 20k tokens, so `num_ctx` must be set explicitly on every Ollama call
  (`PROJECT_SUMMARY_OLLAMA_CTX`, default 65536 in this codebase).

## References

- [[ADR-006-AI-Summarization-over-BM25]] — the Foundry account, token helper, and cost estimator
  this reuses
- [[ADR-009-Track-Feed]] — why a Track nations feed is not the answer to First Nations consulted
- [[Frontend]] — the Project summary screen
