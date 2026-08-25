# Search and retrieval

`demi-search-test`, Azure AI Search Basic, canadacentral, keyless, private endpoint only. Live since
2026-07-31. Verified 2026-08-04.

Three indexes — **`chunks`, `projects`, `documents`** (renamed from `demi-*` on 2026-08-22; the
`demi-*` indexes still exist and still index, as the rollback target) — fed by native Cosmos NoSQL
indexers on a `PT5M` schedule using an `_ts` high-water mark. First chunk index run: 80,355 items,
0 failed, 4m46s, matching Cosmos `DocumentCount` exactly.

Retrieval is classic lexical BM25. There are no vector fields and no embeddings, and none are
planned. Since 2026-08-05, chunk results are additionally **reordered** by Azure's semantic ranker —
a reranker over the top 50 BM25 hits, not a second retrieval path: it cannot surface anything the
keyword query missed, and the measured `found@50` is identical with it on and off. AI's role in DEMI
is still a final summarizer over results the lexical index already returned. Cosmos full-text search
was evaluated and rejected — see [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]].

EAO's other search product, `EPIC.search`, is a vector/RAG stack and shares none of this
implementation. Its *rules* — scope refusal, project and document-type inference, filter precedence,
result presentation — are catalogued in [[EPIC-Search-Business-Rules]] for comparison and business
validation. Nothing there is adopted policy yet.

The summarizer is the fifth step of the pipeline and the only one that touches a model. Steps 1–4
are unchanged by it:

| | Step | AI? |
|---|---|---|
| 1 | tokenize, build the Lucene query — `ai-search.js:208-329` | no |
| 2 | BM25 + the OData ACL filter — `ai-search.js:335-429` | no |
| 3 | top N chunk ids, ranked by BM25 score | no |
| 4 | fetch those chunks' text from Cosmos — `chunks.js:69` | no |
| 5 | LLM composes a short answer with `[n]` citations | **yes** |

Step 4 point-reads from Cosmos as the second ACL gate; `content` is `retrievable: true` (see below)
and the `select` list is what keeps chunk text out of responses. Delete the model deployment and
steps 1–4 still work; only the summary panel disappears. Design, rejected alternatives and limitations:
[[ADR-006-AI-Summarization-over-BM25]].

## Why AI Search and not the alternatives

Costed against the real corpus using the Azure retail pricing API, canadacentral, 2026-07-30.

| Option | Cost/mo | Fuzzy | Verdict |
|---|---|---|---|
| Cosmos DB full-text search | ~$9 | no — silent no-op | ruled out |
| Azure AI Search Basic | ~$75–81 | yes, GA | chosen. Also gives highlighting, faceting and synonyms natively |
<!-- The index, indexer and data-source definitions are committed under azure/search/. They used to
     exist only on the live service, which is why older notes say so. Read them from the tree, not
     from the service: azure/search/indexes/chunks.json is the authority on which fields are
     searchable, retrievable and filterable.

     Do not re-qualify this with a branch name. It has been wrong three times — first claiming the
     files were absent, then naming a branch that merged the same day. -->
| Typesense Dedicated D8 | ~$700 | yes, GA | corpus needs 17–26 GB RAM against an 8 GiB ceiling |

Typesense could not stay. Its indexed fields are RAM-only with no on-disk mode, clustering is
replication rather than sharding (a 3-node cluster is 3× the RAM, not a third each), and its own
sizing rule is 2–3× RAM against searched-field size, which puts this corpus at 17–26 GB against the
8 GiB Container Apps Consumption ceiling. A bigger container was not a lever.

## Query construction

`src/search/ai-search.js`. `queryType: 'full'`, so `+ - * " ~ ( ) :` are all Lucene operators.

Each term becomes `(term OR term~1^0.5)`, the per-term groups are joined with ` AND `, and a `term*`
prefix is added on the last term only. The prefix exists because the frontend searches on debounced
keystrokes and results would otherwise thin out mid-typing.

The ` AND ` join is the whole query semantics: every term is mandatory, so a chunk is a candidate
only if it contains all of them, and BM25 ranks only within what survives. This was tested as the
cause of the recall ceiling and rejected — see below.

The OR inside each group is not redundant. A fuzzy term bypasses the query analyzer, so it matches
only what is literally in the index; the plain term goes through `en.microsoft` and picks up
stemming.

Three details that each cost real time:

- **`AND`, `OR` and `NOT` typed by a user returned HTTP 400.** `tokenize` splits on non-alphanumerics,
  so it strips operator punctuation but cannot strip an operator *word*. `EAST TOBA AND MONIROSE
  HYDROELECTRIC PROJECT` built `… AND AND AND …` and failed to parse at column 42. Fixed by
  lowercasing the three reserved words in `buildQuery` — the operators are case-sensitive and the
  index side is lowercased by `en.microsoft`, so the term still matches. This hit 2 of 72 labels
  across two sets built a day apart, so real-world exposure is a few percent of natural queries, not
  a curiosity.
- **Terms shorter than 4 characters get no fuzzy variant** (`MIN_FUZZY_LENGTH`). The stopword-only
  query "the and of" came back with a page of OCR debris because `the~1` matched a scanned fragment
  reading "th", while the same query with fuzzy off returned 0.
- **`MAX_TERMS = 16`'s stated rationale is backwards.** The comment says the query "grows without
  adding recall" beyond the cap. Under a conjunction each extra term is a filter, not a ranking
  contribution, so it can only reduce recall. The cap is protecting recall by accident, and the
  comment as written would justify removing it.

`ANALYZER_STOPWORDS` lists terms `en.microsoft` removes at query time, which must therefore never get
a `~1` variant. See "the fix" below for why. Regenerate it with
`searchChunks({keywords: word, fuzzy: false})`; the Analyze API returns 403 for the app identity.

Reads compose `src/helpers/access-odata.js` — `filterFor(access, partitionField)`. Projects scope on
`id`, everything else on `projectId`. OData has no `false` literal, so "matches nothing" is an
`empty` flag and the caller issues no request at all. A null or empty filter is unrestricted.

## Two design facts settled by measurement

`retrievable: false` does not disable highlighting. `@search.highlights` returns marked fragments
while the response carries no chunk text at all. This is why any probe that needs to read chunk text
must read Cosmos, not the search service.

Since 2026-08-04 the project and document cards use the same mechanism. They previously rebuilt
highlighting in the browser from the raw query with a regex and a hand-rolled Levenshtein, which
marks words the index never hit and misses stemmed ones it did — `en.microsoft` matches `flooding`
for `flood`, and the client marked neither. The client path survives for results from the Cosmos
fallback, which has no analyzer to ask, and for boundary-name lists that never touch the search API.

Field-level markup is dropped wherever the frontend substitutes text of its own — a rebuilt document
title, a generated project description — because marking a phrase inside a sentence we wrote claims
a match that did not happen. Documents pulled in by the project-name fan-out carry no marks for the
same reason.

The `_ts` high-water mark cannot see deletes. After hard-deleting a probe document, a re-run
processed 0 items and the row stayed searchable until it was deleted from the index explicitly. The
exported data-source definitions in `azure/search/datasources/` show why in one line: none of the
three declares a `dataDeletionDetectionPolicy`.
Delete propagation is application work, not indexer configuration: `aiSearch.deleteFromIndex` in
`deleteProject` and `deleteDocument`, and `deleteChunksForDocument` for chunk text.

`deleteChunksForDocument` pages. A search returns at most 1000 keys, and until 2026-08-04 it deleted
that one page, logged that a remainder existed, and returned — so a document over 1000 chunks kept
most of its text searchable permanently, because nothing re-ran the delete and the high-water mark
never revisits it. It now loops until the reported count is exhausted, capped at 25 rounds. Deletes
here are not read-your-write, so re-seeing keys is expected; a total that does not fall between
rounds is the stop condition, not a retry.

## Infrastructure traps

- `publicNetworkAccess` must be `Disabled`. The landing-zone policy set `Deny-PublicPaaSEndpoints`
  rejects the deployment outright otherwise, with `RequestDisallowedByPolicy`, before the service
  exists. There is no "start public, lock down later" path.
- A new private endpoint is not usable the moment ARM returns, and the two ways it is unready look
  like different bugs. Routing: the first TCP connect to the private IP timed out and the next
  attempt ~45 s later connected in 10 ms. DNS: the landing zone writes the A-record into the central
  Private DNS Zone about ten minutes after the endpoint is created, and before that the name resolves
  to the service's public address, which policy has disabled — so it fails as a connection timeout
  that reads exactly like a missing DNS zone. It is not. Waiting is the fix.
- Do not create your own Private DNS Zone and link it to the VNet. Every DNS query is routed through
  the central Private DNS Resolver, so a zone linked to the spoke is never consulted. A genuinely
  missing zone is a support request to the Public Cloud team, not a self-service fix.
- The data-source `identity` property is rejected on api-version `2024-07-01`. A user-assigned
  identity needs `2024-11-01-preview`. Index and query calls stay on the GA version.
- The indexer needs ARM read on the Cosmos account, not just data-plane access. The UAMI held Cosmos
  Data Contributor and still failed with "Unable to retrieve account endpoint", which points at the
  connection string rather than at RBAC. The fix is `Cosmos DB Account Reader Role`.
- Deleting from the index is a write. The UAMI needs Index Data Contributor, not Reader.
- App Service does not forward a chunked request body to the Node worker. A body sent with
  `Transfer-Encoding: chunked` arrives as an empty stream, so the app reads zero bytes and answers
  400, which reads like a malformed payload rather than a transport problem. Measured 2026-08-03 with
  identical bytes both ways: chunked → `400 empty stream`, `Content-Length` → `200`. Any streaming
  client must set `Content-Length`; in Python `requests`, pass bytes, never a generator. This does not
  defeat server-side streaming — Content-Length is metadata, Node still reads the socket
  incrementally, and peak memory still follows batch size rather than body size.
- App Service's 240 s request timeout applies to a streaming write too. Four concurrent 30 MB ingests
  on one B1 vCPU pushed past it and returned 504; serialising to one uploader took the same document
  to 111 s.

## What the Typesense migration taught

`projectName` was doing more work than it looked. Typesense indexed it on every document; a Cosmos
document row does not carry it, and an indexer reads one container. Dropping it would have cost 77%
of hits for "Ajax" and 66% for "pipeline", silently. `searchDocuments` recovers it with a second leg
through the projects index, under the caller's own document ACL.

The Cosmos fallback was hiding failures. A keyword query that matched nothing fell through to the
keywordless list, so an anonymous search for a nonsense term returned 50 unrelated rows — and that
same path masked a 400 (`$select` naming a field the index lacked) which had broken project search
outright. A keyword search that matches nothing now answers with nothing.

Both of these, and the two behaviours below, were invisible to the original spike because its probes
read counts rather than rendered output. A probe that only counts rows cannot see a malformed row.
One highlight fragment came back carrying a closing sentinel whose opener had been trimmed off,
rendering as a stray `</mark>` in an `[innerHTML]` binding; fragments are now balanced individually
before they are joined.

## Retrieval quality

The scorecard is the verdict metric for extraction quality, not the cheap heuristics — see
[[Extraction-Pipeline]] for why those cannot see the dominant defect.

`src/scripts/score-retrieval.js`, run inside the app container over the SSH tunnel because the data
plane is private and keyless. Label sets are committed as
`src/scripts/retrieval-labels-{A-text,B-ocr-legacy,C-ocr-pdfium,D-ocr-tiled,E-control-textless}.jsonl`.
Until 2026-08-04 they existed only on one host and no number here was reproducible from a checkout.

Labels came from an independent reader rather than from a human, which is legitimate here. The real
requirement is narrower than "a human wrote it": the phrase must be independent of the pipeline under
measurement, because a phrase lifted from docling's own markdown retrieves itself by construction.
Two readers satisfy that and share no code with docling — poppler's `pdftotext` where a text layer
exists, and a `pdftoppm` page render read by eye where it does not.

Strata are what the sidecars can prove. `pdf_backend` is recorded on only 2,755 of 51,460 sidecars,
and the field started being written at 18:45 on 2026-08-02, seven hours after the 11:44 backend
switch — so timestamp alone does not separate the backends, and the 11:44–18:45 window was excluded
rather than guessed at.

### Current state

Pooled across the labelled strata, control excluded:

| | n | recall@1 | recall@10 | MRR |
|---|---|---|---|---|
| Baseline, 2026-08-03 | 71 | 0.282 | 0.549 | 0.382 |
| After the stopword fix | 71 | 0.282 | 0.592 | 0.382 |
| After the fuzzy down-weight | 71 | 0.310 | **0.620** | 0.403 |
| After labelling the tiled stratum, 2026-08-04 | 78 | 0.308 | **0.590** | 0.392 |
| **After the semantic ranker, 2026-08-05** | 78 | **0.372** | **0.628** | **0.472** |

One standard error is ~0.059 at n=71 and ~0.056 at n=78. Every step above is inside it, including the
last: the 2026-08-04 row re-scored the same index with seven more tiled labels and no code change, so
the drop from 0.620 to 0.590 is the label set moving, not retrieval. Treat them as one number. The
case for shipping each change rests on its mechanism and on zero regressions, not on the aggregate.

The 2026-08-05 row is the first that moves **recall@1 and MRR** rather than only recall@10, which is
what a reordering change should look like when it is working.

### The semantic ranker, 2026-08-05

Paired run, both arms in one session against the same corpus, `--top 50`:

| | recall@1 | recall@5 | recall@10 | recall@20 | recall@50 | MRR |
|---|---|---|---|---|---|---|
| BM25 | 0.308 | 0.513 | 0.590 | 0.641 | 0.705 | 0.398 |
| + semantic ranker | 0.372 | 0.603 | 0.628 | 0.680 | 0.705 | 0.472 |

5 miss→hit and 2 hit→miss at k=10. 23 labels moved up, 7 down, 25 unchanged. Top-1 hits 24 → 29.
The control scored 0 in both arms.

**`found@50` is identical at 55 in both arms**, and that is the load-bearing check, not a footnote:
a reranker can only reorder what BM25 already retrieved, so an unchanged found-count is the evidence
that L1 was untouched. If it had moved, the query layer would have changed underneath the comparison
and the two arms would not be comparable.

Named case: `58869332de49fe015163a0c9` — the document holding "CROSS SECTIONS N AND A THROUGH NORTH
WASTE DUMPS" verbatim in its only chunk, recorded here and in `TODO.md` as a pure ranking failure —
went from rank **11** to rank **2**.

Two implementation facts worth keeping:

- It uses **`semanticQuery`**, not `queryType: 'semantic'`. The latter accepts only plain text and
  rejects both simple and full Lucene syntax, so it would have silently discarded the fuzzy arm, the
  boost, the stopword guard and search-as-you-type — every measured retrieval fix on this page.
  `semanticQuery` leaves the L1 query untouched and reranks separately.
- `content` had to become `retrievable: true`, because semantic configuration fields must be
  searchable *and* retrievable. The index no longer prevents whole chunks being returned; the
  `select` list in `searchChunks` does.

Honest limits. 5 versus 2 discordant pairs is not significant at n=78; the case is the consistent
direction across all three metrics with nothing regressing, the same bar `FUZZY_BOOST` cleared and
`anyTerms` failed. And every label here is a verbatim phrase lifted off a page — exact-match lexical
retrieval, the weakest case for a ranker trained on natural language. It won anyway, which makes the
measured gain a floor rather than an estimate; what real users type is untested, and there is no
query log to build that label set from.

Operationally it can degrade without failing: on throttling or model error the service returns the
BM25 order with `@search.semanticPartialResponseReason` and HTTP 200, and Basic tier allows only 2
concurrent semantic requests per search unit. That is logged, but nothing watches it.

That run reproduced the 0.620 / 0.310 / 0.403 row exactly when restricted to the original 71 labels,
which is what makes the two comparable at all.

The negative control — three documents extracted to nothing but image placeholders — scored 0 in
every arm of every experiment. That is what makes the rest meaningful. Without it, a uniform ~0.5
could not be distinguished from a broken harness.

### Where the misses actually go

Four explanations were tested. Three were rejected, and the order matters because each rejection
narrowed the next.

**Index coverage — ruled out.** `searchChunks({matchAll: true})` reports 1,128,736 rows in
the `chunks` index against 1,128,733 chunks in Cosmos (measured 2026-08-23). The `PT5M` indexer keeps up. An earlier note comparing
80,354 indexed rows against 995,316 Cosmos chunks was not evidence of a gap and should stop being
repeated as one — the index number was simply older than the corpus number.

**The strict conjunction — rejected 2026-08-04.** The hypothesis was that joining terms with ` AND `
caps recall before BM25 ranks anything, which is structurally true and predicted a ~40% loss
independent of extraction path. Tested by flipping the join to ` OR `, both arms paired in one
session against one index state. Pooled recall@10 moved 0.549 → 0.577, half a standard error, on 4
miss→hit against 2 hit→miss. The discriminating `text` stratum did not move at all. recall@1 and MRR
both got worse — OR admits candidates, it does not place them.

Four guards were stated before that run and all held: the AND arm reproduced the previous baseline
exactly, the negative control stayed at 0 in both arms, and median `matchingChunks` per label went
from ~15–21 under AND to 525,000–775,000 under OR, which proves the knob reached the wire. A
mechanism check refutes it independently: bucketing labels by whether they contain a token
`tokenize` splits on punctuation (`5.1`, `mg/L`, `PH12-3-3`) puts the entire nominal lift in the
wrong bucket.

What that experiment bought, beyond closing a hypothesis: under the OR arm the candidate set is
effectively the whole corpus and BM25 alone chooses the top 10, and the missed documents stayed
missed. A document excluded by a filter reappears when the filter is removed. These did not.

The knob is not in the code. The temporary `anyTerms` parameter was removed once it answered — a live
search parameter that exists only to be false is a thing to maintain rather than a finding.

**The phrase not being in the chunk — rejected 2026-08-04.** This was the link in the middle that
every earlier hypothesis had skipped. `src/scripts/probe-phrase-presence.js` reads each labelled
document's chunks from Cosmos and finds the strictest rung at which the phrase is present: `exact` →
`whitespace` → `punct` → `despaced`.

| | phrase present | `despaced` | `straddle-*` | not contiguous |
|---|---|---|---|---|
| retrieval hit (n=39) | 32 | 2 | 0 | 5 |
| retrieval miss (n=32) | 25 | 3 | **0** | 4 |

78% of the misses have the phrase sitting verbatim in a stored chunk, and on the `text` strata it is
16 of 17. Extraction is not what was costing recall. Word-joining accounts for 3 of 32 misses — real,
measured, and an order of magnitude smaller than its 23–29× token-rate figure implies for retrieval.

`straddle-*` is zero. Not one label in 74 was present only across a chunk seam. The chunk-overlap
defect found the same day was a real chunker bug and cost approximately nothing in retrieval; the
~3–4% estimate that had been repeated was never measured, and the measurement is 0/74.

**The fuzzy term against an analyzed index — confirmed.** `buildQuery` emits `(term OR term~1)`, and
a fuzzy term bypasses the query analyzer. So `~1` demands a literal against an index side that is
lemmatised and stopword-stripped under `en.microsoft`. For a term the analyzer removes, the analyzed
half of the clause contributes nothing, which leaves the unanalyzed `~1` half as the only thing the
clause can match — and it matches by edit distance against whatever unrelated tokens sit within
distance 1. The clause becomes a near-random mandatory filter.

Confirmed on one document, which is what turned this from a story into a cause. Label "Sediments from
the proposed Lodgepole mine will move downstream and accumulate", one chunk, holding that sentence
verbatim and indexed. Querying the full phrase restricted to that document returned 0 with
`fuzzy: true` and 1 with `fuzzy: false`. `from` matches 81,731 chunks corpus-wide but 0 inside the
target document, so the conjunction discarded the one right answer.

Two things that look like the cause and are not, both measured:

- Short stopwords are innocent. `the`, `of`, `and` return 0 as single-term queries, which looks
  damning, but adding them to a real query changes its hit count by nothing (9132 → 9132, 126 → 126).
  They fall under `MIN_FUZZY_LENGTH` so they never get a variant, and the analyzer drops them. A
  single-term probe cannot tell "analyzer removed it" from "matches nothing", and that conflation
  sent the investigation down a wrong path for an hour.
- Index coverage, again. All three zero-match documents had every Cosmos chunk present in the index.

The list is measured, not guessed: 20 terms at or above `MIN_FUZZY_LENGTH`. Sweeping all 360 distinct
≥4-char terms in the label corpus found exactly 6 analyzer-removed words, 5 already listed. The sixth
was `monirose`, OCR garbage that returns 0 because it is genuinely absent rather than because it is a
stopword — and a rare misspelling is exactly the case fuzzy exists to rescue, so it must stay out of
the list.

### The fuzzy down-weight

Blanket `--no-fuzzy` scored 2 labels higher than the stopword fix (44 vs 42), and the vocabulary
sweep had come back clean, so the residue was not more stopwords. The remaining mechanism is fuzzy
diluting BM25 on ordinary terms — a ranking effect rather than a zeroing one. If the fuzzy arm
competes with the exact arm on score, a document matching only by edit distance can outrank one
holding the term verbatim. So keep `~1` but score it lower: `(term OR term~1^0.5)`.

Pooled recall@10 0.592 → 0.620, recall@1 0.282 → 0.310, MRR 0.382 → 0.403, on 2 miss→hit and 0
hit→miss, no stratum regressed. Eight of 71 ranks moved: five improved, two slipped slightly but
stayed on the page (9→10, 7→8), and one miss came back at 10. The two slips are the mechanism working
as intended — fuzzy-only matches being demoted beneath exact ones.

This shipped where `anyTerms` did not because the rule was stated before the run: ship only if
recall@10 improves and neither recall@1 nor MRR regresses. `anyTerms` failed exactly that test. It
also lands on the same 44 labels blanket `--no-fuzzy` reaches, so it recovers the residue without
giving up typo tolerance, which was the point of trying it.

Shipped as the constant `FUZZY_BOOST`, not a knob. The experiment's `--fuzzy-boost` plumbing was
removed in the same PR that recorded the answer.

### What is still open

The `text` stratum loses about 40% of labels at top 10 and that is now a measurement rather than a
small-sample artefact (re-scored at n=39, one SE ~8 points). Word-joining does not explain it, since
those documents barely join. The cause has not been found.

Two hypotheses tested and rejected, recorded so nobody re-runs them: that misses cluster on
structured page furniture rather than running prose (0.50 at n=10 against 0.62 at n=29, well inside
noise), and that label length predicts it (0.75 / 0.43 / 0.53 by word count at n=46 — noise).

The label debt is largely paid, and paying it produced a finding.

`retrieval-labels-ocr.jsonl` was deleted rather than scored, on its own header's reasoning: the 25
lines were candidates seeded from document titles, which are metadata and were never verified to be
on the page, and 13 were marked STARVED. Scoring them would have measured the title. Rebuilding that
stratum needs renders of scans, and ~1,496 source PDFs 404 in the dev object store.

The `tiled` stratum went from 2 labels to 9 on 2026-08-04. The seven page renders in
`/root/demi-tiled-review/` were read by eye — the label file's own rule allows "a page render read
by eye" as an independent reader — and a verbatim phrase taken off each title block, legend or sheet
note.

**Tiled retrieval is binary, and one miss is a pure ranking failure.** recall@1, @5 and @10 are all
0.333 on the new stratum: every hit ranks first, nothing ever lands at 2–10. Cross-tabulating
`probe-phrase-presence.js` against the scorecard splits the 6 misses into 4 where the text really is
absent from the extraction, 1 word-joining, and 1 where the phrase is present verbatim —
`58869332de49fe015163a0c9`, `class: exact`, coverage 1.0, a single chunk, not truncated — and the
document still does not reach the top 10. Two of the 3 hits went the other way, surfacing without the
phrase being fully extracted.

That last pair matters: on this stratum, presence in the extraction and presence in the results are
close to independent. More extraction effort will not fix the ranking half.

## Result paging

Result paging exists: `ai-search.js:531` sends `$skip` (clamped at `MAX_SKIP` 100,000), `search.js`
computes `skip = pageNum * pageSize`, and `runSearch` fills pages up to `MAX_PAGE_ROWS`.

## Measuring — three mistakes made twice here

1. **A probe harness that reuses one output file lies.** A timed-out `curl` does not rewrite its `-o`
   file, so every probe re-reads the previous probe's JSON. That produced a table of identical hit
   counts, which reads as "the results are wrong" when the truth was "the app is hung". One output
   file per probe, always, and abort the whole run on the first unhealthy probe.
2. **Deploying on a hypothesis without an instrument** cost most of two days across two sessions. Four
   fixes shipped on plausible causes and all four failed. Both turning points were adding a
   measurement — `indexProgress`, then `fuzzyEnabled`. Instrument first.
3. **A probe that cannot fail proves nothing.** Four instances:
   - `keywords=<exact term>&fuzzy=true` returns 1 whether fuzzy is on or off. The probe that settled
     it was a nonsense token one edit from an indexed one, unreachable by stemming.
   - A probe returning the `top` cap proves nothing. An ineffective full-text predicate returns the
     whole container ranked, which is why the Cosmos spike concluded fuzzy worked when it did not.
   - A latency claim needs a before reading. "`/db/stats` answers in seconds, not minutes" was offered
     as proof Phase 8 landed; the legacy build answered in 2.2 s too. The payload discriminates, not
     the timing.
   - A capped list hides an ACL difference. Comparing anonymous and privileged result counts proves
     nothing when the page caps at 10 and every row is public. Use a throwaway record with a
     non-public `read[]` and assert 0 against 1.

A fifth, from the self-phrase probe: it proved the missed documents are indexed, and was then read as
proving the cause is word-joining, which it cannot. A self-phrase is contiguous within one chunk and
composed of tokens that survived extraction by construction, so it is predicted to succeed by every
competing hypothesis equally. Check what a probe can distinguish before reading its answer.

## Search controller decisions

Facts behind `src/controllers/search.js` and `src/search/eagle-query.js` that the code comments
point at rather than restate.

### Project id spaces

Three id spaces meet on a search row and none is derived from another. `_id` is the Eagle ObjectId
(eagle-public routes and eagle-api's `/api/project/{id}` accept only that), `id`/`projectId` is the
DEMI project id and Cosmos partition key, and `trackProjectId` is the Track master id — null, never
the DEMI id, for an Eagle-only project, which the merge writes with an `eagle-<ObjectId>` key.
Deriving one from another silently matches nothing; it once zeroed the map explorer's document counts.

### Unresolved project ids pass through as literals

`&project=` carries an Eagle ObjectId and the indexes hold DEMI ids, so the controller resolves it
before any filter is built. An ObjectId with no project row is passed through unchanged rather than
refused: the seed admits documents parented by a `ProjectNotification`, whose `_id` is
ObjectId-shaped and is itself the partition key. A literal that matches nothing is safe; dropping
the key would widen to the whole corpus.

### Why the fuzzy parameter is ignored

`fuzzy` is forced on. eagle-public hard-codes `fuzzy=false` on every search and eagle-search has
always fuzzed anyway, so honouring the wire value made DEMI answer a strictly smaller set than the
service it replaces. The fuzzy arm cannot outrank the exact one — `buildQuery` emits
`(term OR term~1^0.5)` — and the parameter stays accepted so saved URLs do not 400.

### Page size clamping

`pageSize` is clamped with `parsedPageSize >= 1 ? parsedPageSize : 10`, which is deliberate rather
than `Math.max(1, ... || 10)`. `abc` (NaN), `0` and `-1` all land on the documented default; the
`Math.max` form would instead turn `-1` into a one-row page, inventing a fourth behaviour. Before
the clamp, `pageSize=abc` returned the entire visible corpus and `pageSize=-5&pageNum=3` reached the
service as `{top: -5, skip: -15}`.

### Why large pages are refused, not truncated

`runSearch` assembles a page from consecutive 250-row requests up to `MAX_PAGE_ROWS`; above it the
only alternatives are a 400 or twenty round trips per keystroke against a 1-SU service. The guard
fires on keyword, criteria, or `dataset=Document` searches. The keyword test is load-bearing:
`storage.service.ts` and `projects.component.ts` both call `getAllFull(1, 1000000)` for the projects
map with no keywords and no criteria, so they take the Cosmos list path and never reach the guard.

### Totals are measured, never the page length

`res.json` is wrapped once so the eagle envelope and the analytics event are emitted from one place
rather than a dozen `return res.json(...)` sites. `searchResultsTotal` is emitted only where a total
was actually measured — absent means "not measured", while `0` is a claim about the index. The page
length was the old fallback, and `pageSize=500` with no `pageNum` made a registry of any size report
500, which collapses eagle-public's pager to one page.

### The dropped-keys report

`meta.dropped` is omitted when nothing was dropped and otherwise always carries both `.filter` and
`.sort`. A dropped filter widened the result set; a dropped sort left the caller reading an
arbitrary order believing it is the one they asked for — flattening the two would say neither.
Before it existed, a discarded filter answered 200 with a plausible full-corpus page and no signal
anywhere but the log.

### Project reads split between Cosmos and the index

A bare project list is a read, not a search, so it stays on Cosmos in the repository's own order;
keywords or criteria go to AI Search. Both branches must serve the same corpus, which is why the
`sourceSystem eq 'track'` provenance clause is appended on the index side too — without it a bare
list returned 382 rows while `sortBy=-name` returned 393. It is appended rather than passed through
`buildFilter`, which gates keys against what the *caller* may filter on; provenance is the route's
choice, not the caller's.

### Cosmos and index field names differ

The indexer's SELECT aliases stored columns (`c.projectState AS status`, `c.eagleId AS
legacyEagleId`, `c.projectType AS type`), so an AI Search hit and a row read straight out of Cosmos
carry different names for the same value. Reading index names on the Cosmos branch is worse than a
missing value: `p.status` was always undefined, so `|| 'Active'` fired on every row and the registry
asserted every project is Active. `address` is the one column the index cannot emit at all, so the
Cosmos branch alone returns `location`.

### Every document read goes to the index

The Cosmos list read paged by overfetch-and-slice against a repository that clamps `maxItemCount` to
1000, so `&project=<id>&pageSize=500` — the shape eagle-public's project tabs send — served pages
2+ of a 2,488-document project as zero rows beside a full count. The index is not a richer backend
here, it is the only one that can page this dataset. The trade: list metadata is now stale by up to
the indexer's `PT5M` pass. Visibility is not — `setDocumentPublished` and the project cascade write
ACLs straight into the index.

### Chunk filters resolved through documents

`azure/search/indexes/chunks.json` carries seven fields, so every document-metadata filter
`/search/content` offers was dropped and the page answered the whole corpus. `recoverChunkFilters`
resolves the matching documents first and scopes the chunk query to their ids — no denormalisation
onto 1.1M chunk rows, and none of eagle-search's `stamp`/`resync`/`awaitParents` machinery. Above
`DOCUMENT_SCOPE_CAP` the key stays in `dropped`: a truncated scope would look like data and is not.

### Chunk paging is a window

Chunk rows are grouped by parent document, so a page of documents costs a window of chunks and the
window is both the fetch and the paging unit. `skip` and `top` must share that unit or consecutive
pages leave gaps. The window is capped at `SERVICE_MAX_TOP`, not `MAX_PAGE_ROWS`, because this query
runs on every debounced keystroke and anything larger costs a second request. So `pageSize` is a
fetch knob for this dataset, not a row count.

### The parent document is the chunk gate

A chunk is a fragment of its document, so a caller who cannot read the document cannot read its
text. The chunk's own `read[]` is an ingest-time snapshot and DEMI cascades a document's ACL onto
chunks only on a publish transition, so a stale chunk ACL cannot leak text on its own. `count` is
reported net of what the page withheld and floored at the surviving chunk count, never at the row
count — one row can carry a dozen matches.

### A failed search is never an empty one

Every branch answers 502 on failure rather than 200 with `[]`: a 200 asserts "0 results" as a fact
about the index, and the analytics table records it as a zero-result search. The Project branch used
to fall through to the keywordless Cosmos read, which meant one `and[centroid]=x` from any anonymous
caller turned a keyword search into an arbitrary page of the corpus. Rows stayed ACL-gated
throughout.

### The summary endpoint's gates

`GET /api/search/summary` is on `authMiddleware`, not `passiveAuthMiddleware`: a `<mark>` fragment
discloses a phrase, a synthesised cross-chunk answer discloses substance, so v1 is gated while cost
and abuse are measured. Three gates are load-bearing — the AI Search ACL filter, `chunksRepo.getById`
re-applying the ACL at the database, and the parent-document check that the chunk search path also
applies. The model is never called when retrieval returns nothing; that is the grounding guarantee.

### Unsupported parameters 400, inexpressible filter keys drop

A parameter this endpoint does not read is refused. `page=2` for `pageNum=1`, or an unparsed filter
key, otherwise answers 200 with page one or the whole corpus — a wrong answer that looks fine. A
filter key the *index* cannot express is the other case: it is genuinely inexpressible, so it is
dropped, logged, and named in `meta.dropped`.

### Type gates, not filterable and sortable flags

Whether a key can be filtered or sorted on is decided by the field's Edm type (`TERM_TYPES`,
`ORDER_TYPES`), never by its `filterable`/`sortable` flag. `projects.centroid` is both filterable
and sortable and is still a 400 either way, because OData reaches a geography only through
`geo.distance(...)`. `ORDER_TYPES` is one type wider: `Edm.DateTimeOffset` has no `eq` case but
sorts, and `documents.datePosted` is eagle-public's default document sort.

### Query parser shapes

`andParams` reads both wire shapes: Express 5's default `simple` parser gives the literal key
`and[type]`, while `extended`/`qs` gives a nested `req.query.and = {type: 'x'}`. eagle-search
recorded what handling one shape costs — every filter silently dropped and 60,560 documents returned
where a filtered handful was expected. Reading both removes the dependency on a setting.

### Field metadata comes from the committed index definitions

`filterable`, `sortable` and the Edm type are read out of `azure/search/indexes/*.json` at require
time, so a schema change cannot leave a hand-written copy behind. Two consequences: the index PUT
must land before (or immediately after) the app deploy, or the app emits `$orderby` on a field the
service does not have; and the deploy package must include `azure/search/indexes`, which
`scripts/package-api.py` excludes wholesale unless re-included.

### What DEMI's indexes cannot express

`documentSource` and `isFeatured` have no field in `documents`; `proponent` and `pcp` on a Project
have no column at all, since Cosmos keeps `proponentName` and no org id or PCP field — an index
change alone cannot fix those two, the data is not in DEMI. `proponent` is listed in `UNMAPPED_KEYS`
because it *does* resolve to a field holding a different thing (a name, against an ObjectId), so
only an explicit deny list catches it.

### Project type spellings

DEMI stores Track's `type_name` for a Track-backed project and Eagle's `type` for an Eagle-only one,
while eagle-public's option list is Eagle's. Three of the ten spellings differ. `VALUE_ALIASES`
matches both spellings rather than swapping, because both are stored — the index carries 393 rows
against the 382 the Track export accounts for. An unlisted value is matched as sent; Track can add a
type without asking us.

### Default order and relevance

`search: '*'` has no stable order, so a keywordless page gets `DEFAULT_ORDER` plus an `id` tiebreak;
without it page 2 repeats and omits rows from page 1, which reads as data loss. A keyword search
gets `search.score() desc, id asc` instead — relevance made explicit so it can be paged, since an
alphabetical default would sort the ranking away. `chunks` gets no `$orderby` at all: every field in
it is `sortable: false`, so deep chunk pages are not stable, and `$orderby` would override semantic
reranking on the one index that has it.

## See also

- [[Architecture]] — containers, ACL model, deletion semantics
- [[Extraction-Pipeline]] — how the indexed text is produced
- [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]] — the backend that was measured and rejected
- [[ADR-006-AI-Summarization-over-BM25]] — the summarizer, and why the built-in AI Search features were not used
- [[ADR-001-Typesense-for-DFL-Search]] — superseded, kept for why Typesense was chosen and dropped
