# Search retrieval measurements

This page holds the retrieval scores, the experiments run against them, and the rules a probe must
follow to be believed. The scorecard is the verdict metric for extraction quality, because the cheap
heuristics cannot see the dominant defect ([[Extraction-Pipeline]]). Query mechanics are in
[[Search-Query-Construction]].

## The harness

`src/scripts/score-retrieval.js` runs on the devbox VM ([[Operating-DEMI-Data-Plane]] § Reach the
data plane), because the data plane is private and keyless. The label sets are committed as
`src/scripts/retrieval-labels-{A-text,B-ocr-legacy,C-ocr-pdfium,D-ocr-tiled,E-control-textless}.jsonl`,
so every number here is reproducible from a checkout.

Labels come from a reader independent of the pipeline under measurement, because a phrase lifted
from docling's own markdown retrieves itself by construction. Two readers share no code with
docling: poppler's `pdftotext` where a text layer exists, and a `pdftoppm` page render read by eye
where it does not.

Strata are what the extraction sidecars can prove. `pdf_backend` is recorded on 2,755 of 51,460
sidecars (measured 2026-08-04). The field was first written seven hours after the backend switch, so
a timestamp alone does not separate the backends, and that window is excluded from the strata.

`E-control-textless` is a negative control: three documents extracted to nothing but image
placeholders. It scores 0 in every arm of every experiment, so a uniform ~0.5 cannot be mistaken for
a broken harness.

## Scorecard

Pooled across the labelled strata, control excluded, n=78, measured 2026-08-05:

| | recall@1 | recall@5 | recall@10 | recall@20 | recall@50 | MRR |
|---|---|---|---|---|---|---|
| BM25 alone | 0.308 | 0.513 | 0.590 | 0.641 | 0.705 | 0.398 |
| BM25 + semantic ranker | 0.372 | 0.603 | 0.628 | 0.680 | 0.705 | 0.472 |

One standard error is ~0.056 at n=78, so each gain alone is inside noise. The case for the ranker is
the consistent direction across all three headline metrics, with nothing regressing. At k=10, 5
labels went miss→hit against 2 hit→miss; 23 labels moved up and 7 down; top-1 hits rose 24 → 29.

`found@50` is identical at 55 in both arms. A reranker only reorders what BM25 already retrieved, so
an unchanged found-count shows the L1 query was untouched and the arms are comparable.

Every label is a verbatim phrase lifted off a page: exact-match lexical retrieval, the weakest case
for a ranker trained on natural language. The measured gain is a floor. What real users type is
untested, because no query log exists.

## How the semantic ranker is wired

- It uses `semanticQuery`, not `queryType: 'semantic'`. The latter rejects Lucene syntax, so it would
  discard the fuzzy arm, the boost, the stopword guard and search-as-you-type.
- `semanticQuery` leaves the L1 query untouched and reranks separately. Its value is the tokenized
  terms rejoined, because the semantic string does not support operator syntax.
- It is skipped on `matchAll` searches: `search: '*'` has no relevance signal to rescore, and Azure
  bills per non-empty semantic query.
- It degrades without failing. On throttling or model error the service returns the BM25 order with
  `@search.semanticPartialResponseReason` and HTTP 200. Basic tier allows 2 concurrent semantic
  requests per search unit.
- HTTP 402 means the monthly allowance is spent. A UTC-month latch then stops asking until the month
  ends. `GET /db/stats` reports the counters under `search.semantic`: requested, partial,
  ranked, exhausted and the last degrade reason.

## Where the misses go

Four explanations were tested. Three were ruled out.

**Index coverage: ruled out.** `searchChunks({matchAll: true})` reports 1,128,736 rows in the
`chunks` index against 1,128,733 chunks in Cosmos (measured 2026-08-23). The `PT5M` indexer keeps up.

**The strict conjunction: ruled out.** Joining terms with ` AND ` caps recall before BM25 ranks
anything, which predicts a ~40% loss independent of extraction path. Flipping the join to ` OR `
moved pooled recall@10 0.549 → 0.577, on 4 miss→hit against 2 hit→miss.

Both arms ran paired in one session against one index state (measured 2026-08-04). The move is half a
standard error, and the discriminating `text` stratum did not move. recall@1 and MRR got worse,
because OR admits candidates without placing them.

Four guards held:

- The AND arm reproduced the baseline exactly.
- The negative control stayed at 0 in both arms.
- Median `matchingChunks` per label rose from ~15–21 under AND to 525,000–775,000 under OR, so the
  knob reached the wire.
- Labels with a token that `tokenize` splits on punctuation (`5.1`, `mg/L`, `PH12-3-3`) held the
  entire nominal lift, which refutes the hypothesis independently.

Under OR the candidate set is effectively the whole corpus and BM25 alone chooses the top 10, and the
missed documents stayed missed. A document excluded by a filter would reappear when the filter goes;
these did not. The code has no `anyTerms` knob, because a parameter that exists only to be false is
maintenance, not a finding.

**The phrase not being in the chunk: ruled out.** `src/scripts/probe-phrase-presence.js` reads each
labelled document's chunks from Cosmos and finds the strictest rung at which the phrase is present:
`exact` → `whitespace` → `punct` → `despaced`. Measured 2026-08-04:

| | phrase present | `despaced` | `straddle-*` | not contiguous |
|---|---|---|---|---|
| retrieval hit (n=39) | 32 | 2 | 0 | 5 |
| retrieval miss (n=32) | 25 | 3 | **0** | 4 |

In 78% of the misses the phrase sits verbatim in a stored chunk, and on the `text` strata it is 16
of 17. Extraction is not what costs recall here. Word-joining accounts for 3 of 32 misses, an order
of magnitude below what its 23–29× token-rate figure implies for retrieval.

`straddle-*` is zero: not one label in 74 was present only across a chunk seam. Chunk overlap costs
approximately nothing in retrieval; the measurement is 0/74.

**The fuzzy term against an analyzed index: confirmed.** `buildQuery` emits `(term OR term~1)`. A
fuzzy term bypasses the query analyzer, so `~1` demands a literal against an index side that is
lemmatised and stopword-stripped under `en.microsoft`.

For a term the analyzer removes, the analyzed half of the clause matches nothing. The unanalyzed `~1`
half then matches by edit distance against unrelated tokens, and the clause becomes a near-random
mandatory filter.

One document confirms it. The label "Sediments from the proposed Lodgepole mine will move downstream
and accumulate" is one indexed chunk holding that sentence verbatim. Querying the full phrase restricted to
that document returns 0 with `fuzzy: true` and 1 with `fuzzy: false`.

`from` matches 81,731 chunks
corpus-wide but 0 inside the target document. The conjunction discards the one right answer.

Two suspects are innocent:

- Short stopwords. `the`, `of` and `and` return 0 as single-term queries, but adding them to a real
  query changes its hit count by nothing (9132 → 9132, 126 → 126). They fall under
  `MIN_FUZZY_LENGTH`, so they get no variant, and the analyzer drops them.
- Index coverage. All three zero-match documents had every Cosmos chunk in the index.

`ANALYZER_STOPWORDS` is measured: 20 terms at or above `MIN_FUZZY_LENGTH`. A sweep of all 360
distinct terms of 4+ characters in the label corpus finds exactly 6 analyzer-removed words, 5 already
listed.

The sixth, `monirose`, is OCR garbage that returns 0 because it is absent, not because it is a
stopword. A rare misspelling is what fuzzy exists to rescue, so it stays out of the list.

## Why the fuzzy arm is down-weighted

Blanket `--no-fuzzy` scores 2 labels higher than the stopword guard alone (44 against 42), and the
vocabulary sweep is clean, so the residue is not more stopwords. Fuzzy dilutes BM25 on ordinary
terms. A document matching only by edit distance can outrank one holding the term verbatim.
`FUZZY_BOOST` keeps `~1` but scores it lower, `(term OR term~1^0.5)`, and reaches the same 44 labels
without giving up typo tolerance.

Measured 2026-08-04, n=71: pooled recall@10 0.592 → 0.620, recall@1 0.282 → 0.310, MRR 0.382 →
0.403. That is 2 miss→hit and 0 hit→miss, with no stratum regressing.

Five ranks improved, two slipped but stayed on the page (9→10, 7→8), and one miss came back at 10.
The slips are fuzzy-only matches demoted beneath exact ones, as intended.

`FUZZY_BOOST` is a constant, not a request parameter. Any retrieval change must clear the same bar:
recall@10 improves and neither recall@1 nor MRR regresses.

## Known limits

The `text` stratum loses about 40% of labels at top 10 (measured 2026-08-04, n=39, one SE ~8
points), so this is a measurement, not a small-sample artefact. Word-joining does not explain it, and
the cause is unknown.

Two explanations are rejected as noise. Misses do not cluster on structured page furniture (0.50 at
n=10 against 0.62 at n=29). Label length does not predict them (0.75 / 0.43 / 0.53 by word count at
n=46).

No labelled OCR-scan stratum exists. It needs page renders of scans, and many scanned source PDFs
return 404 in the object store. Titles cannot substitute, because they are metadata never verified
to be on the page.

**Tiled retrieval is binary, and one miss is a pure ranking failure.** recall@1, @5 and @10 are all
0.333 on the tiled stratum (n=9, measured 2026-08-04). Every hit ranks first and nothing lands at 2–10.

Cross-tabulating `probe-phrase-presence.js` against the scorecard splits the 6 misses three ways:

- 4 where the text is absent from the extraction.
- 1 word-joining.
- 1 where the phrase is present verbatim (`58869332de49fe015163a0c9`, `class: exact`, coverage 1.0, one
  chunk, not truncated) and the document still misses the top 10.

Two of the 3 hits go the other way, surfacing without the phrase fully extracted. On this stratum,
presence in the extraction and presence in the results are close to independent, so more extraction
effort will not fix the ranking half.

## Rules a probe has to follow

Each rule comes from a probe that produced a confident wrong answer.

1. **Use one output file per probe:** A timed-out `curl` does not rewrite its `-o` file, so every
   probe re-reads the previous probe's JSON. A table of identical hit counts then reads as wrong
   results when the app is hung. Abort the run on the first unhealthy probe.
2. **Instrument before deploying on a hypothesis.** Four fixes shipped on plausible causes and all
   four failed. The turning points were adding a measurement: `indexProgress`, then `fuzzyEnabled`.
3. **Read rendered output, not just counts.** A probe that counts rows cannot see a malformed row.
4. **A probe that cannot fail proves nothing.** Four instances:
   - `keywords=<exact term>&fuzzy=true` returns 1 whether fuzzy is on or off. A nonsense token one
     edit from an indexed one, unreachable by stemming, settled it.
   - A probe returning the `top` cap proves nothing. An ineffective full-text predicate returns the
     whole container ranked, which is why the Cosmos spike concluded fuzzy worked when it did not.
   - A latency claim needs a before reading. "`/db/stats` answers in seconds" was offered as proof
     Phase 8 landed, and the legacy build answered in 2.2 s too. The payload discriminates, not the
     timing.
   - A capped list hides an ACL difference. Anonymous and privileged counts match when the page caps
     at 10 and every row is public. Use a throwaway record with a non-public `read[]` and assert 0
     against 1.
5. **Check what a probe can distinguish before reading its answer:** The self-phrase probe proved the
   missed documents are indexed. It was then misread as proving word-joining. A self-phrase is
   contiguous within one chunk and made of tokens that survived extraction, so every competing
   hypothesis predicts it succeeds equally.
