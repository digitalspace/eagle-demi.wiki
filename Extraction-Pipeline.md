# Extraction pipeline

How a stored PDF becomes searchable chunks. Verified 2026-08-04.

This replaces an earlier `OCR-Pipeline` page that described a Node.js multi-library design
(tesseract.js, pdf-parse, mammoth) which was never built.

## Shape

An extraction host posts markdown to `POST /documents/:id/chunks`. The server chunks it —
`src/chunker.js` is the only chunking implementation — and copies `read[]` from the live document, so
an extraction host can never widen a document's visibility.

Chunk ids are deterministic (`<documentId>::p<page>::c<index>`) and `chunks.replaceForDocument`
reconciles, so the route is idempotent and a killed backfill just restarts.

Re-POSTing a failed document clears the failure. There is no guard on `contentExtracted`:
`ingestChunks` replaces the chunks and patches `contentExtractionError: null` whatever state the
document was in. A host holding its own done-list requeues by simply posting again — no flag reset,
no admin script, no SSH tunnel.

`purge-extraction.js --errors-only` exists for the one case that cannot fix itself. A document still
flagged extracted-with-error is invisible to the host's `build_worklist`, which asks for
`extracted=false`. Without that flag the only lever was a blanket purge that deleted every good chunk
in order to requeue the failures, because a recorded failure sets `contentExtracted: true` exactly
like a success. The meaningful pair is `(contentPageCount, contentExtractionError)`; the flag alone
is never evidence of chunks.

## Where extraction runs

The backfill runs off-platform on a one-off GPU host — an ordinary API client using the same public
endpoints and admin key any client would. `GET /documents/:id/download` returns a presigned URL, so
document bytes go straight from the object store and never transit Azure. No repo file, template or
app setting references the host. Its source is vendored in the repo under `extraction-host/` for
reference; it is Python the Node app never loads, and `scripts/package-api.py` excludes it from the
deploy package.

Extraction — GPU, OCR, docling, page batching — is entirely off-platform. The only thing crossing to
Azure is one JSON POST of markdown per document. It has to cross because Cosmos is the system of
record and AI Search indexes it on `PT5M`.

How Azure extracts documents for new projects is deliberately deferred. `src/extract.js` stays for
that reason — it is the only in-repo docling client and PDF page-batching code, and it should not be
deleted as dead code. Priced 2026-07-30 and rejected for now: Container Apps serverless GPU in
canadacentral is T4 $0.317/hr and A100 $2.29/hr, and a GPU needs a whole new workload-profiles
environment.

**CORRECTION 2026-08-23:** the in-repo `extractor/` (queue-triggered Python Azure Functions:
`function_app.py`, `extract.py`, `ocr.py`) plus `azure/modules/extractor.bicep` now ship the net-new
text-extraction path (commit `1c79466`, 'take over net-new extraction from eagle-search'); the
`eagle-extractor-test` function app is live. Only the GPU/OCR strata remain future.

## Provenance

Documents carry an `extraction` sidecar. First ones landed 2026-08-01; the route had accepted it
since `4bddede` and nothing sent it, which is why quality numbers taken before that date are
unattributable to a path.

```json
{"path": "ocr", "engine": "docling+rapidocr (cuda)", "doclingVersion": "2.116.0",
 "options": "{\"force_ocr\":false,\"batch_pages\":25}", "at": "2026-08-01T05:09:15.741294+00:00"}
```

`options` comes back as a string — `sanitizeExtraction` flattens it with `JSON.stringify` and caps it
at 500 characters, so nesting cannot smuggle in depth. Anything outside the five-key whitelist is
dropped silently, so a typo in the sender is invisible rather than an error.

Three fields split any quality measurement: `path` (text or ocr), `options.pdf_backend`, and
`options.tiled`.

## Routing

GPU throughput is not the bottleneck; routing is. The original converter ran `do_ocr=True` on every
PDF, pushing digital PDFs with a perfectly good text layer through RapidOCR anyway.

The host now probes first. A `pypdfium2` text-layer probe sends digital PDFs down a CPU-only path,
and only image formats and text-poor PDFs reach the GPU. The router is deliberately biased toward
OCR: mis-routing a scan silently drops the document out of a lexical index, which is far worse than
spending GPU time on a digital PDF.

`msg`, `zip`, `rtf` and legacy `doc` (65 documents) have no docling reader and are recorded as
extraction errors without being downloaded.

A third outcome class exists beyond success and failure: `missing()`. A source 404 is neither a
document defect nor a runner fault. It writes no `.err`, so the document stays in the work list for
whenever the file appears, and it does not trip the circuit breaker. Before this, 5,445 unfetchable
documents were recorded as extraction errors and dropped from the work list permanently. A large
`unextracted` count is that class working, not a bug.

## The PDF backend switch

The corpus is mixed-provenance. Everything before 2026-08-02 11:44 was read by
`DoclingParseDocumentBackend`, everything after by `PyPdfiumDocumentBackend`.

`DoclingParseDocumentBackend`'s native page decoder aborts the process on some corpus documents — 83
restarts in five hours, all `status=5/TRAP`. `PYTHONFAULTHANDLER=1` does not cover SIGTRAP, hence
five hours of silent crashes; with `faulthandler.register(signal.SIGTRAP)`, 4 of 4 captured traps had
an identical top frame at `docling_parse/pdf_parser.py:757 _ensure_page_decoder`.

A native abort cannot be caught, so `fail()`, `defer()` and `missing()` never ran, nothing was
recorded, the feeder requeued the same work, and the run stalled to zero documents in 90 seconds.
After the switch: 0 traps, 0 restarts, ~1,400 docs/hr, and three previously-unextractable documents
converted first try.

## Corpus state

Measured on the landed full-corpus run, 2026-08-02.

| | |
|---|---|
| Throughput after the backend switch | ~1,400 docs/hr at `CONVERTERS=4` / `TEXT_WORKERS=8`, 64 GB / 16 vCPU |
| Path split | 34,153 text / 17,286 OCR; 7,628 carry no provenance |
| Documents with chunks | 53,109 of 60,578 (87.7%) |
| Chunks in Cosmos | 995,316 — 18.7 per document |
| Genuinely unextractable | ~106 (0.18%) |
| Not extractable here at all | 5,802 whose source 404s — the dev object store is a partial copy of prod |
| Extracted but textless | 2,039 large-format sheets, recovered by tiling |

Chunks per document fell from 48.1 to 18.7 because the earlier figure was measured through the
pre-accumulation chunker, which split per paragraph at ~514 characters against a 2,500 target. Same
text, fewer and larger chunks.

`CONVERTERS=3` OOM-killed a 16 GiB host at 15.9 GB peak — docling holds page images for the whole
document, so RAM scales with page count.

Do not change `TARGET_CHUNK_SIZE`, `MAX_CHUNK_SIZE` or `OVERLAP_SIZE` while ingest is running. Chunk
ids derive from the split, so a mid-run change orphans every chunk already written instead of
reconciling with it.

## Some "PDFs" are saved 404 pages

`PDFium: Data format error` is worth one check before assuming a corrupt PDF: fetch the object and
look at the first five bytes. At least one document (`Vol 8 - Map P7 Mineral Titles and Reserves`)
stores a 268-byte HTML error page, captured when the original ETL fetched the legacy EPIC system, got
a 404, and wrote the error body to disk as if it were the file.

```
fileExt: pdf | mimeType: application/pdf | fileSize: 268
<!DOCTYPE HTML ...><title>404 Not Found</title>
```

The metadata still claims `application/pdf`. The real file is gone from the source system, so
recording an extraction error is correct — there is nothing to extract and no engine change recovers
it. Rate: 2 of 9,034 documents downloaded, about 0.02%, so on the order of a dozen corpus-wide.
`fileSize` under ~1 KB on a `pdf` is the cheap detector.

Worth stating once: the 60,578 document count slightly overstates retrievable content.

## Tiling large-format sheets

2,039 documents extracted to nothing but `<!-- image -->` placeholders — in the index and unfindable
by content, which is worse than noisy text. These are D-size drawings. Docling normalises a page
image to a fixed size before OCR, which puts 6-point labels on a large sheet below RapidOCR's
detection floor.

Fixed by cutting each page into a 3×3 grid with 6% overlap. Run 2026-08-02, 2.49 hours: 2,039
processed, 0 failed, 1,855 (91%) now hold real text — median 299 real characters, p75 552, p90 1,017.
Residue 184, cut to 166 the next day by re-running the 23 `text`-route documents with
`LOW_YIELD_MIN_BYTES=0`.

Two things to know about the result:

`tiled: true` means tiling beat the empty pass, not that the text is usable. 83 of the 184 residue
documents carry it. Tiled text is rough where map lettering sits at an angle (`Barrowsources`,
`Offsite constnk source Of`).

`contentPageCount` cannot see this recovery. 1,874 of the 2,039 still read exactly 1 chunk, because
~300 characters is one chunk either way; what changed is that the chunk holds text instead of a
14-character placeholder. Measure the markdown or run a query, not the count.

The `LOW_YIELD_MIN_BYTES=0` override breaks `worker.py --selfcheck`, which asserts a tiny file must
not be sent to the GPU. That is a correct invariant for the general corpus, so the override belongs
on a hand-built work list of affected documents and never on a corpus run.

### The tiling fix failed 552 of 623 documents on its first attempt

Every failure was `PDFium: Data format error` on files that are not damaged — the same documents
converted cleanly minutes later.

`convert_tiled` rendered pages by opening the PDF with pypdfium2 in the parent process. `worker.py`
already carried a comment above `probe_pdf` explaining exactly why that is forbidden: docling uses
pypdfium2 too, its converter threads live in the parent, and they touch the same global state without
taking any lock of ours. It corrupts silently rather than crashing. The comment even recorded the
prior incident, 468 failures in two minutes. It was reintroduced anyway.

Why the tests missed it is the transferable part. The host's self-checks monkeypatched the render
with a PIL fixture, so no test ever opened a real PDF, and the five-document verification probe ran
serially — the bug needs docling's threads and the render running concurrently, so a serial probe is
structurally incapable of showing it. A single-path test passing is not evidence when the failure
mode is the interaction.

Fixed by moving the render into the existing `ProcessPoolExecutor` as `tile_job`. The regression check
asserts the render is submitted to the pool rather than asserting on output, because the output
looked fine either way.

## The 2026-07-30 cascade

One crash, 855 documents, recovered 2026-08-01.

The extraction host submitted PDF page-splitting into a shared `ProcessPoolExecutor`. That class never
recovers: once a child dies badly `_broken` is set and every later submit raises. The raise hit a
generic `except` that recorded a *document* failure, so every subsequent document was marked extracted
with zero chunks and left the work list for good. Reproduced on the host's Python 3.13 — killing a
pool child sets `_broken` to exactly the string seen across the corpus.

The lesson generalises past this host: an infrastructure failure must never be recorded as a data
failure. The recording is what made it permanent and silent. 855 documents were absent from search
while 842 of them had good markdown sitting on disk the whole time.

| | |
|---|---|
| Recorded as errors in Cosmos | 855 |
| Recovered by re-POST alone | 842 — 43,003 chunks, 0 failed, 2.2 minutes, zero GPU time |
| Crash victims with no markdown | 3 |
| Genuinely unsupported (`msg`/`doc`) | 8 — correctly flagged |

Recovery ingest throughput was ~23,900 documents/hour at `UPLOADERS=4`. Cosmos serverless returned
`Request rate is too large` intermittently and the poster's exponential backoff absorbed it with zero
terminal failures.

## Oversize documents and four ceilings

15 documents held 13–60 MB of markdown against `express.json({ limit: '10mb' })`, so every POST was a
413. They were the only documents with markdown on disk and nothing in Cosmos. All 15 landed
eventually: 132,787 chunks.

The markdown is that big because docling renders these as one enormous markdown table — the largest
is 2,198 lines averaging 28,817 characters. Nothing is malformed.

Raising the limit is the wrong knob. A 60 MB body parses to a 60 MB JS string plus parser buffer on
B1 Basic, and the ceiling only moves to the next document. The fix is `Content-Type:
application/x-ndjson` on the same route: line 1 provenance, lines 2..n JSON-encoded markdown blocks.
`express.json` only parses `application/json`, so the body arrives unconsumed and no route change was
needed. Both paths share `createChunkAccumulator`, so a document chunks identically whichever door it
came through.

Only the first ceiling was designed for. Each of the others surfaced from a real document, never from
a test.

| Ceiling | Symptom | Resolution |
|---|---|---|
| Memory, 10 MB body | 413 | NDJSON streaming path |
| Transport | `400 empty stream` | App Service drops chunked bodies — send `Content-Length` |
| Time, 240 s | 504 | `UPLOADERS=1`; a 31 MB document went 240 s+ → 111 s |
| Throughput | Cosmos 429 | The SDK throws a request-level 429 instead of returning per-operation statuses, so `bulkVerified` never retried it |

And one bug of our own, which killed the worker six times. The batch bound was checked between
markdown blocks rather than between chunks, so peak memory followed block size. One 30 MB document is
2,247 lines with only five blank ones — about 6 blocks of ~5 MB, each emitting well over a thousand
chunks per call. The existing batch test used 900 separate blocks and passed throughout. A single huge
block is the shape that distinguishes correct from broken.

Verified at `UPLOADERS=1` only. Whether 4 still fits inside 240 s now that batching is bounded is
untested.

## Extraction quality

Two instruments, and they disagree in a way worth understanding.

`src/scripts/audit-chunk-quality.js` scored 1,299 chunks across 400 documents on 2026-07-31: 71.8%
clean, 12.4% marginal, 15.8% garbage (an upper bound — it counts table-of-contents pages as garbage).
OCR word-salad was 3 chunks, 0.23%. That was read as "OCR is not the problem", and that headline was
retracted 2026-08-03.

The defect the heuristics are structurally unable to see is word-joining:

```
Laren: Iwant tovoicemyopposition to theKitimat-Summit
IN THE MATTER OF ENVIRONMENTALASSESSMENT CERTIFICATE
```

Every glued fragment is alphabetic and pronounceable, so it scores clean on every cheap metric. A user
searching the words they can see on the page gets nothing, because the index holds one token where
the page has four. This is the inverse of the `Tum ble r Ridge` character-spacing artefact the audit
predicted, and it defeats heuristics for the same reason.

Rate per 1,000 word tokens, 400 documents per stratum:

| Stratum | alphabetic token ≥16 chars | internal lower→Upper |
|---|---|---|
| `text` | 0.44 | 2.70 |
| `ocr` pre-switch | 10.23 | 17.45 |
| `ocr` PyPdfium | 12.37 | 18.05 |
| `ocr` tiled | 12.76 | 37.57 |

23–29× more frequent on the OCR path. The `text` figure is the detector's false-positive floor, not
real joining — its own worst example is a legitimate English word. The backend switch did not help,
and tiling roughly doubles the camel rate, consistent with map lettering.

But word-joining is only 3 of 32 retrieval misses, 9%. It is the dominant defect in the extracted
text and not the dominant cause of missed searches — see [[Search-and-Retrieval]], where that was
measured directly. Two claims that read as one.

Three things the quality instrument got wrong first, each of which would have aimed the fix at the
wrong target:

- 29.1% garbage on the first run, dominated by `repeated-character-run` firing on the dot leaders of
  a table of contents inside a perfectly clean report. Condemning a chunk for the length of a
  separator run is wrong; the share of the chunk that is furniture is the measure.
- A hydrology data table scored identically to OCR debris (vowelless 0.27 against 0.24) until
  identifiers like `PH12-3-3` and `3E-06` were excluded. Cheap metrics cannot separate the two on any
  single signal.
- A table of earthquake records was flagged because tabular detection only understood pipe tables.
  Whitespace columns are still columns.

The 400 documents were taken in Cosmos scan order, which skews heavily toward Site C hearing
exhibits. It is a sample of that cluster, not of the corpus.

`<!-- image -->` is docling's own placeholder and `image_export_mode` cannot switch it off — it admits
only `placeholder`, `embedded`, `referenced`.

## Known open items

The intake cleaner as specced does not touch word-joining. Stripping `<!-- image -->` and dropping
separator chunks is unrelated to a missing space inside a token. The fix belongs in extraction or in a
decompounding step at index time, and either is a new component rather than a filter.

`pageNumber` is a sequence number, not a page. `chunker.js` explains it as one because docling returns
a single markdown string with no page boundaries, which is true for the OCR path. It is not true for
the text path — 34,153 documents, 56% of the corpus — where `extract_text` iterates pages explicitly
and joins them with `\n\n`, discarding the page index at the moment it holds it. So search results
cannot cite a page, and a summariser built on these chunks cannot produce a verifiable citation. The
field is in the schema, selected by `searchChunks` and returned to callers, carrying a meaningless
number.

The cheapest correct version is for the host to emit `[{page, markdown}]` on the text path and thread
it through `createChunkAccumulator`, with the OCR path keeping sequence numbers. It is not being built
yet: nothing currently cites a page — the UI says "Passage N", there is no PDF viewer and no `#page=`
link — so it would be a feature with no consumer. Group it with any other chunker change into a single
re-ingest, because chunk ids derive from the split.

Re-ingest does not need the GPU. The extracted markdown is retained on the host in `sent/`, and the
ingest path moved 43,003 chunks in 2.2 minutes during the cascade recovery. Verify retention across
the full corpus before planning on it.

## See also

- [[Search-and-Retrieval]] — what the chunks are searched with, and the retrieval scorecard
- [[Architecture]] — chunk container, ACL inheritance, object storage
