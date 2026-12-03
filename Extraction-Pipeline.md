# Extraction pipeline

How a stored PDF becomes searchable chunks. What the resulting text is like, and how good it is, is
[[Extraction-Quality]].

## Shape

An extraction host posts markdown to `POST /api/documents/:id/chunks`, authenticated with `X-Api-Key`
against the admin key. The server chunks it — `src/chunker.js` is the only chunking implementation —
and copies `read[]` from the live document, so an extraction host can never widen a document's
visibility.

Chunk ids are deterministic (`<documentId>::p<page>::c<index>`) and `chunks.replaceForDocument`
reconciles, so the route is idempotent and a killed backfill just restarts.

Re-posting identical chunks writes nothing: each stored chunk carries a hash of its own content, and
an upsert is skipped when the incoming chunk hashes the same. A stored chunk with no hash counts as
changed.

A post that yields chunks clears a recorded failure. `ingestChunks` replaces the chunks and sets `contentExtractionError: null` on the row (`recordIngested` in `src/domain/document-ingest.js`).

A reported `error`, or markdown that yields no chunks, writes no chunk and deletes none. The route answers 200 with `recordedError: true` and stores the error on the row. A row that still holds chunks keeps them and the page fields that describe them.

A sysadmin `?force=true` overrides the empty-result refusal. The stored error for a refusal starts `chunk ingest refused: extraction produced no chunks`.

`src/scripts/purge-extraction.js --errors-only` covers the one case that cannot fix itself. A recorded failure sets `contentExtracted: true` like a success, so the `extracted=false` work list and the backlog script never show the document. The meaningful pair is `(contentPageCount, contentExtractionError)`; the flag alone is never evidence of chunks. `--error-like STR` narrows the purge to failures whose message contains a substring.

A purge deletes a row's chunks, with one exception. A row refused for an empty result, or stopped over the time budget, keeps its chunks and stored counts. The purge clears only its flags, so the row is on the work list again.

The flag exists because a non-prod bucket holds a partial copy of prod. Its `download failed: 404` failures are false, and clearing them is correct. `unsupported format` and PDFium errors are permanent, and requeuing them only sends them through OCR to fail again.

A document marked extracted with no error and no Cosmos chunk is a defect, except one that a sysadmin `?force=true` post of an empty result left textless. Every run of `npm run db:purge-index-only-chunks`, dry or live, lists the defects: a `contentPageCount` above 0, or any index row, gives one `extracted-no-chunks` audit line (`documentId`, `projectId`, `contentPageCount`, `indexRows`) and counts in `extractedNoChunks`. A `contentPageCount` of 0 with no index rows is textless and counts in `textless` only, and neither case deletes anything by default.

`--remove-no-live FILE` deletes the index rows of the documents it lists. After that, a listed document with a `contentPageCount` of 0 counts as `textless` and gives no `extracted-no-chunks` line.

## Chunking parameters

Set in `src/config.js`, overridable by environment variable.

| Constant | Default | Meaning |
|---|---|---|
| `TARGET_CHUNK_SIZE` | 2500 | Sections accumulate to this, then the block is emitted |
| `MAX_CHUNK_SIZE` | 4000 | A block over this is split into overlapping pieces |
| `MIN_CHUNK_SIZE` | 100 | A fragment under this is folded into its neighbour |
| `OVERLAP_SIZE` | 200 | Overlap between consecutive chunks, within and across blocks |

`TARGET_CHUNK_SIZE` was sized for Typesense RAM cost, which AI Search does not have, so it is inherited rather than tuned for retrieval. Larger chunks match AND queries more often and dilute BM25 term density. Only a re-chunk at several sizes with scoring can settle it.

A chunk can therefore reach `MAX_CHUNK_SIZE + OVERLAP_SIZE`: the ceiling bounds a block's own text and
prepended overlap sits on top of it.

Do not change these while ingest is running: chunk ids derive from the split, so a mid-run change
gives every chunk already written a new id. A re-ingest removes the old ids from the search index, then from Cosmos. Index rows left by a re-ingest that ran before that step cannot be found this way, because the surplus is worked out from Cosmos ids. `npm run db:purge-index-only-chunks` removes them. Group any chunker change into a single re-ingest.

## Where extraction runs

An Azure Container Apps job extracts documents. Each execution takes one message off a Storage queue, converts that document and posts the markdown to `POST /api/documents/:id/chunks`. The code is `extraction-host/job.py` and `extraction-host/extract_core.py`; the Node app loads none of it, and `scripts/package-api.py` excludes `extraction-host/` from the deploy package.

The job reads the document row and downloads the stored file through the same API as any client (`GET /api/documents/:id`, `GET /api/documents/:id/download`). The download is a presigned URL, so file bytes go straight from the object store. One POST of markdown per document comes back, because Cosmos is the system of record and AI Search indexes it on a `PT5M` schedule.

### Queueing

New uploads and Eagle pushes queue themselves. `enqueueExtraction` (`src/extraction/enqueue.js`) sends `{documentId, projectId, reason, enqueuedAt}` to the `extract` queue. It runs when an upload is released after its scan, and when an Eagle push brings a new or changed source file.

It sends nothing for an Update image, a row that is not scan-cleared, a deleted row, a row with no stored file or an extracted row.

Old rows, failed sends and restored source files are caught up only by `src/scripts/extraction-backlog.js --max <n>` on the devbox. A run queues at most 500 rows, least recently changed first (by `_ts`), and skips a row queued in the last 7 days. It never runs on a schedule.

A failed send logs `[extraction] enqueue failed` and raises no alert.

`GET /api/documents/scan` and `GET /api/documents` leave out documents with `documentSource: 'UPDATE'` (images uploaded through an Update's gallery or featured-image field). They are never queued, extracted or chunked.

### Job resources

`azure/modules/extraction-job.bicep` defines them, and `azure/main.bicep` deploys them when `deployExtractionJob` is true and the API flex subnet, the queue name, the extraction subnet and the image digest are set, and `extraction-job-api-key` is in `optionalSecretNames`. `scripts/deploy-infra.sh` sets `deployExtractionJob` false when the vault lacks that secret. Test sets them. Prod leaves `extractionQueue`, `extractSubnetId` and `extractionJobImage` empty in `azure/main.prod.bicepparam`, so prod has no job.

| Resource | Value |
|---|---|
| Job | `demi-extract-cpu-<env>`: 4 vCPU, 8 GiB, Consumption profile |
| Environment | `demi-extract-env-<env>`, internal, public network access disabled, on `snet-demi-extract-<env>` (a /27 used by nothing else) |
| Trigger | One execution per visible message on `extract`: at most 4 at once, polled every 60 s, none running when the queue is empty |
| Replica timeout | 14,400 s, with no replica retry; the queue decides the next try |
| Visibility timeout | 15,000 s, longer than a replica may run |
| Time budget | `EXTRACTION_BUDGET_SECONDS` 13,200 s, leaving 1,200 s for one NDJSON post (900 s timeout) and exit |
| Poison queue | `extract-poison`, after the third dequeue |
| Alert | `demi-extract-poison-<env>`: a log query every 15 minutes for `[extraction] poison` |
| Identity | `demi-extract-identity-<env>`: Storage Queue Data Contributor on its queues, Key Vault Secrets User on `extraction-job-api-key` |
| Image | `ghcr.io/digitalspace/eagle-demi/extraction-job`, pinned by digest in `main.<env>.bicepparam` and built by `.github/workflows/extraction-job-image.yaml` on a tag `extract-v*` |
| `DEMI_API` | The Function host's `/api` directly, because a large chunk POST outlives the APIM timeout |

The job sets no `OCR_NUM_THREADS`, so docling uses 8 threads (`extract_core.py`). The image pins `docling` 2.116.0 and `rapidocr` 3.9.2 in `requirements-job.txt`, and they move together. The image build fails when `fixtures/scan.pdf` or `fixtures/scan.png` gives too little text, so an image with no working OCR engine never ships.

### What the job does with a message

| Case | Message | Posted |
|---|---|---|
| Row gone, extracted, deleted or an Update image | Deleted | Nothing |
| Source file answers 404 | Deleted; the backlog script queues the row again after 7 days | Nothing |
| Unsupported format, failed download or failed conversion | Deleted | `{error}` |
| Converted | Deleted | `{markdown, extraction}`, as NDJSON from 4 MB |
| Runner fault: broken pool, out of memory, an OCR engine that fails to import | Left to reappear after the visibility timeout | Nothing |
| Still running at the time budget | Deleted; logs `[extraction] over budget` | `{error}` starting `extraction stopped: over the time budget` |
| Third dequeue, or a body without `documentId` | Moved to `extract-poison`; logs `[extraction] poison` | Nothing |

A runner fault is not recorded against the document, so a message that keeps faulting ends in poison with the document still unextracted. An over-budget document keeps its stored chunks, and a document with none gets the error and no text.

### Off-platform host

The same code also runs as an off-platform GPU host that is not part of DEMI: `worker.py` builds the work list from `GET /api/documents/scan?extracted=false&pageSize=1000` (paged with `x-continuation-token`), and `ingest.py` posts the markdown. No Bicep template and no app setting references the box. Its units are vendored under `extraction-host/systemd/`.

`extract_core.py` holds the routing, conversion and provenance code that the host and the job share, so both produce the same markdown. The sections below describe that shared code. OCR runs on the CPU in the job (`OCR_DEVICE` `cpu`) and on the GPU on the host (`cuda`).

## Provenance

The extractor writes an `extraction` sidecar on each document. `sanitizeExtraction` keeps five keys and drops
anything else silently, so a typo in the sender is invisible rather than an error.

| Key | Value |
|---|---|
| `path` | `text` or `ocr`; an unrecognised value is recorded as `unknown` |
| `engine` | For example `docling+rapidocr (cuda)` |
| `doclingVersion` | Version string |
| `options` | JSON-stringified object, capped at 500 characters, so nesting cannot smuggle in depth. For example `force_ocr`, `batch_pages`, `pdf_backend`, `tiled` |
| `at` | ISO timestamp of the run |

The provenance is recorded for failures too, because which path failed is what a retry policy needs. A row without the field was extracted before provenance existed, so its path is unknown. The field is never an empty object.

Four fields split any quality measurement: `path`, `options.force_ocr`, `options.pdf_backend` and `options.tiled`.

## Routing

OCR throughput is not the bottleneck; routing is. Running `do_ocr=True` on every PDF pushes digital
PDFs with a perfectly good text layer through RapidOCR.

The extractor probes first. A `pypdfium2` text-layer probe counts the characters on up to `PROBE_PAGES` (20) pages. A document of 20 pages or fewer is probed whole, and a longer one is sampled at 20 pages spread evenly from first to last.

Only image formats and text-poor PDFs reach OCR. The router is deliberately biased toward OCR. Mis-routing a scan silently drops the document out of a lexical index, which is far worse than spending OCR time on a digital PDF.

`decide()` turns the probe counts and the file size into a route. A later check can move a text result to OCR.

| Rule | Route |
|---|---|
| The median probed page has at least `MIN_CHARS_PER_PAGE` (200) characters, and at least `MIN_TEXT_FRACTION` (0.8) of probed pages have more than 50 | Text, on a CPU-only path |
| The file is under `LOW_YIELD_MIN_BYTES` (200,000 bytes) and the median probed page has more than 0 characters | Text |
| No probed pages, or neither rule above holds | OCR |
| The text result has under 500 real characters (`LOW_YIELD_CHARS`) and the file is over 200,000 bytes | OCR instead |
| A PDF text result has under 32 real characters (`TEXTLESS_CHARS`), at any size | OCR instead |
| OCR finds fewer real characters than the text result, or OCR fails | Keep the text result, recorded with path `text` |

A real character is a character that is neither whitespace nor docling's `<!-- image -->` placeholder. A `.txt` file is read as text without a probe. The 32-character rule never re-routes it, and the 500-character rule does.

When OCR and the text result tie, OCR is kept. When OCR fails, the text result is kept only if it has at least one real character.

`msg`, `zip`, `rtf`, `doc`, `ppt`, `xls`, `eml`, `exe` and `dwg` have no docling reader and are recorded
as extraction errors without being downloaded.

A third outcome class exists beyond success and failure: `missing()`. A source 404 is neither a document
defect nor a runner fault. On the host it writes no `.err` and does not trip the deferral circuit breaker, so the
document stays in the work list until the file appears.

The job deletes the message and posts nothing; the backlog script queues the row again after 7 days.

A large `unextracted` count is that class working, not a bug.

`worker.py --selfcheck` is 8 assertions on `decide()`, the routing rule. It needs no network, GPU or
docling. `test_poolfix.py` is separate and not wired into that mode.

## Host constraints

These are properties of the tools. Changing any of them reintroduces a known failure.

- **PDFium is not thread-safe, and docling uses pypdfium2 too.** Every pdfium call (probe and tile
  render) belongs in the `ProcessPoolExecutor`, spawned not forked, because the parent holds a CUDA
  context. Concurrent use in the parent corrupts silently: valid PDFs return `PDFium: Data format error`
  and convert cleanly later.
- **The PDF backend is `PyPdfiumDocumentBackend`** (`DOCLING_PDF_BACKEND=pypdfium`).
  `DoclingParseDocumentBackend`'s native page decoder aborts the process on some corpus documents,
  `status=5/TRAP` at `docling_parse/pdf_parser.py:757 _ensure_page_decoder`. `PYTHONFAULTHANDLER=1`
  does not cover SIGTRAP; `faulthandler.register(signal.SIGTRAP)` does. A native abort cannot be
  caught, so no outcome is recorded, the feeder requeues the same work, and the run stalls.
- **An infrastructure failure must never be recorded as a data failure.** A dead `ProcessPoolExecutor`
  child sets `_broken` and every later submit raises. Recording that as a document failure marks
  documents extracted with zero chunks and drops them from the work list permanently.
- **`CONVERTERS` defaults to 2.** Docling holds page images for the whole document, so RAM scales with
  page count; `CONVERTERS=3` OOM-killed a 16 GiB host at 15.9 GB peak. Documents over `BIG_DOC_MB` (8)
  are serialised behind a semaphore.

## Ingest ceilings

The POST route has six ceilings on real documents, and one refusal of an empty result.

| Ceiling | Symptom | Resolution |
|---|---|---|
| Memory, 10 MB body | 413 | `Content-Type: application/x-ndjson` on the same route: line 1 provenance, lines 2..n JSON-encoded markdown blocks. The dispatcher only buffers `application/json` bodies; anything else, including NDJSON, is left as a stream the route reads itself |
| Transport | `400 empty stream` | App Service drops chunked bodies — send `Content-Length` |
| Time, 240 s | 504 | `UPLOADERS=1` for oversize documents |
| Throughput | Cosmos 429 | Cosmos serverless returns `Request rate is too large` intermittently at full ingest rate; the poster's exponential backoff absorbs it |
| Chunk count, `MAX_CHUNKS_PER_DOCUMENT` (25000) | 413 | The chunker produced more chunks than the cap allows. On the streaming door any batches already written for that call are removed before the 413 is returned, so the document never sits half-written |
| Repeated failures, `CHUNK_INGEST_MAX_FAILURES` (3) in `CHUNK_INGEST_FAILURE_WINDOW_MS` (24 h) | 409 | A document that has failed ingest three times inside the window is refused a fourth try, nothing read or written, until the cause is fixed and a sysadmin retries with `?force=true`. A success clears the count. Counted failures: a 500 for a write shortfall, a thrown fault, a 413 for the chunk cap, and a streamed ingest refused with 400 after a batch was written. Here "written" means a batch was sent and accepted, including a batch whose chunks were all unchanged and skipped, so Cosmos may not have changed. That last case stores `chunk ingest incomplete: stream refused after a batch was written`. The batches already written stay, mixed with the earlier extraction, until a good re-post replaces them and removes the surplus. A 400 before any batch was written records nothing on the document. The 503 for chunks the search index kept does not count |
| Empty result | 200 with `recordedError: true` | The markdown yielded no chunks. Nothing is written or deleted, the refusal text is stored as the row's error, and the 409 guard does not count it. A sysadmin `?force=true` posts it anyway |

The host's ingest step posts each file in `out/` and moves it to `sent/`. An HTTP response of 400 or above moves it to `dead/` at once. Any other failure leaves it in `out/`, and after `MAX_RUN_FAILURES` (default 3) failed runs in a row it moves to `dead/`.

`MAX_CHUNKS_PER_DOCUMENT` is 25000 because `deleteChunksForDocument` clears at most 25,000 per document. The largest real markdown (2,198 table lines, 63.3M characters) chunks to about 17,000 to 21,000, which leaves about 16% to spare.

Do not raise the body limit: a 60 MB body parses to a 60 MB JS string plus parser buffer on B1 Basic.
The ceiling only moves to the next document. Both doors share `createChunkAccumulator`, so a
document chunks identically through either.

The batch bound is checked between chunks, not between markdown blocks. A few ~5 MB blocks can each
emit over a thousand chunks. A per-block bound would let peak memory follow block size.
`STREAM_BATCH_CHUNKS` is 200, roughly half a megabyte in flight regardless of document size.

## Page numbers

The extractor writes a form feed (`\f`) between consecutive pages, never leading or trailing. It still
marks an empty page so later pages keep their number. `extract_core.py` calls `export_to_markdown(page_no=N)`
per page and joins with the marker in `join_pages`.

Formats with no page map (office files, images) export once with no marker.

The caller declares page mode per document. The streaming door holds blocks until the first marker or the end of the stream, with no size cap. A missed marker would number chunks by passage instead of page.

A paged stream holds one page, and a marker-free stream is held whole and logs once past 10 MB (`HOLD_WARN_CHARS`).

`src/chunker.js` splits on the marker before buffering. `pageNumber` is the real 1-based PDF page a
chunk's text starts on.

A page with at least `MIN_CHUNK_SIZE` characters closes its own block. A shorter page (a cover, a signature page, a sub-floor form) joins the block before it. So a divider or plate page never shifts the next page's citation, and a form-feed-dense file does not turn into tens of thousands of tiny chunks.

A short page merges forward, into the next page's text, only at document start, when there is no block before it yet. It also merges forward when joining would push that block past `MAX_CHUNK_SIZE`. Overlap stays on the page the chunk it came from started on, so a chunk's quoted page is never one page ahead of the wording it carries.

Ingest stamps `pageNumbered: true` and `pageCount` on the document, and `pageNumbered: true` on each
chunk, only when the source markdown carried at least one marker. Without a marker neither field is
written, and a chunk's `pageNumber` is a sequence number, not a page. A single-page document never
carries a marker, and a multi-page document keeps sequence numbers until it is re-extracted with
markers.

`contentPageCount` counts chunks; `pageCount` counts pages.

The `chunks` search index carries `pageNumbered` (`Edm.Boolean`, filterable, retrievable) and the
`demi-chunks-ds` data source selects it; deploy order is in `azure/search/README.md`. `/api/search`
exposes `pageNumbered` on each row, and eagle-public labels a result "Page N" with a `#page=N` link when
it is true, "Passage N" otherwise.

A grouped search row carries `passages[]`, each with its own `pageNumber` and `pageNumbered`. The
project summary prompt cites a page only when `pageNumbered` is true.

Re-ingest does not need the GPU: the host retains extracted markdown under `sent/`, and ingest moves
tens of thousands of chunks per hour.

## See also

- [[Search-and-Retrieval]] — what the chunks are searched with, and the retrieval scorecard
- [[Architecture]] — chunk container, ACL inheritance, object storage
