# Bulk document download

`POST /api/bulk-downloads` zips many documents into one download. One id is a direct presigned
download, never a job. Two or more start a queue-worked job that the caller polls until it is `ready`
or stops with `DELETE /api/bulk-downloads/{id}`.

## Request

`POST /api/bulk-downloads`

```json
{ "documentIds": ["<id>", "<id>", "..."] }
```

`documentIds` must be a non-empty array of non-empty strings. The read
ACL drops ids the caller cannot see, so `documentCount` can be lower than the number asked for.

### Response: exactly one id

`200`, same shape as `GET /api/documents/{id}/download`, tagged `single: true`.

```json
{ "url": "...", "expiresIn": 300, "fileName": "...", "displayName": "...", "single": true }
```

### Response: two or more ids

`202`

```json
{
  "id": "6f1c4b9e-0d2a-4d9d-9c3e-1f5f9a2b7c40",
  "status": "queued",
  "documentCount": 42,
  "estimatedPartCount": 1,
  "statusUrl": "/api/bulk-downloads/6f1c4b9e-0d2a-4d9d-9c3e-1f5f9a2b7c40"
}
```

`estimatedPartCount` is a size-only estimate. `partCount` on the status body is what the worker built
(see Part splitting).

### Error responses

| Status | When |
|---|---|
| 400 | Unknown body key, malformed `documentIds`, more documents than the caller's cap, or a selection over `BULK_MAX_TOTAL_BYTES` |
| 404 | None of the requested documents are visible to this caller |
| 429 | The requester has `BULK_MAX_PENDING` jobs in flight, or started `BULK_MAX_PER_DAY` jobs in 24 hours |
| 503 | Bulk download is off (`BULK_DOWNLOADS_QUEUE` unset), or the job could not be queued and was marked `failed` |

## Polling

`GET /api/bulk-downloads/{id}`

```json
{
  "id": "6f1c4b9e-0d2a-4d9d-9c3e-1f5f9a2b7c40",
  "status": "ready",
  "documentCount": 42,
  "partCount": 1,
  "partsReady": 1,
  "includedCount": 41,
  "errorCount": 1,
  "errors": ["<id>\t<name>\tnot available"],
  "bytes": 104857600,
  "parts": [
    { "n": 1, "url": "https://...", "bytes": 104857600, "count": 41, "expiresIn": 300, "fileName": "EPIC documents - Site C Clean Energy.zip" }
  ]
}
```

`parts` is present only when `status` is `ready`, and `partCount` is 0 until then. `errors` holds at
most 100 entries; the full list ships as `errors.txt` inside the last zip part.

The job id is the capability, so anyone holding it can poll an anonymous job. An authenticated job
binds to the caller's key id, subject or username at submit time and answers only that caller. A
mismatch is 404, never 403, so a foreign id looks like an unknown one.

## Cancelling

`DELETE /api/bulk-downloads/{id}` answers `204` with no body. Whoever may poll a job may cancel it.
Anyone else gets 404.

A job that is `queued`, `running` or `failed` becomes `cancelled`. The worker deletes the zip parts it
wrote. `failed` is included because the queue redelivers such a job and the worker re-runs it on
purpose. The in-flight slot goes back if the job still held it.

A job already `ready`, `expired` or `cancelled` is left as it is and answered `204`, so a double
cancel needs no special case.

The status change is a conditional patch on the job row. The writer that takes the row out of a live
status owns the outcome, so a cancel that races the worker finishing cannot overwrite `ready`.

The worker checks for a cancel between parts and every 20 documents inside a part. It then closes
the open archive, finishes the upload, deletes every part it wrote, logs `[bulk] job cancelled <id>`
and stops without a retry. A worker that died first leaves its parts to the cleanup timer.

## Job lifecycle

`queued` → `running` → `ready`, `failed` or `cancelled`. A `ready` or `failed` job becomes
`expired` when the cleanup timer deletes its zip parts.

- `queued`: row saved, message queued.
- `running`: a worker dequeued the message and is streaming files. A job whose worker has not
  reported in within the queue visibility timeout (`host.json`
  `extensions.queues.visibilityTimeout`, 1 hour) reads as `failed` on the next poll. The poll does
  not patch the row.
- Redelivery: a worker that dequeues the redelivered message reclaims the stale row and reruns it from
  scratch. The reclaim is a conditional replace on the row's etag; the race loser stops on the conflict.
- `ready`: every part is built and uploaded. `parts[]` holds one presigned URL per part.
- `failed`: the worker threw, or the job sat on the queue past `BULK_MAX_JOB_AGE_MS` and was refused. A thrown error is retried up to `maxDequeueCount` (3) before the message lands on
  the poison queue. A retry re-runs a `failed` job from scratch, so a transient object-store outage
  heals itself; an expired job is not retried.
- `cancelled`: terminal. Nothing writes over it, the cleanup timer included. A swept row keeps its
  status and loses only the `parts` it named, which takes it out of the sweep query.
- `expired`: the cleanup timer deleted the zip parts past retention. The row survives, so a poll
  answers `expired` and not a 404.

A missing or unpublished document never fails the job. It goes into `errors[]` and `errors.txt`, and
the rest of the zip builds. The job fails if the object store streams more than `BULK_MAX_TOTAL_BYTES`:
the upfront `fileSize` check only sizes the selection, and the worker enforces the archive's byte
count.

## Caps

| Setting | Default | Meaning |
|---|---|---|
| `BULK_MAX_DOCUMENTS` | 2500 | Most documents one authenticated job may ask for. Over it, 400. |
| `BULK_ANON_MAX_DOCUMENTS` | 100 | Same cap for an anonymous caller. |
| `BULK_MAX_BYTES` | 2147483648 (2 GiB) | Ceiling per zip part. A bigger job splits into numbered parts. A single file over the cap becomes its own part. |
| `BULK_MAX_TOTAL_BYTES` | 21474836480 (20 GiB) | Ceiling for the whole job. The one limit that refuses (400) instead of splitting. |
| `BULK_FETCH_AHEAD` | 3 | Objects opened ahead of the entry being written. Higher values hold more sockets and buffers. |
| `BULK_FETCH_CONCURRENCY` | 1 | Parked objects fetched in parallel. 1 leaves the feature off. |
| `BULK_FETCH_BUFFER_BYTES` | 268435456 (256 MiB) | Bytes held in memory for parked objects. |
| `BULK_MAX_PENDING` | 3 | Concurrent jobs (`queued` or `running`) per requester. The abuse boundary: the app has no rate limiter and APIM Consumption cannot key-limit an anonymous caller. |
| `BULK_MAX_PER_DAY` | 20 | Jobs one requester may start in a rolling 24 hours; the pending cap alone bounds concurrency, not volume. |
| `BULK_MAX_JOB_AGE_MS` | 7200000 (2 hours) | Longest a job may wait on the queue before the worker refuses it as `failed`. It bounds the age of the access snapshot. |
| `BULK_ZIP_RETENTION_DAYS` | 7 | Days a `ready`, `failed` or `cancelled` job's zip parts stay in storage. |
| `BULK_JOB_TTL_DAYS` | 30 | Days the Cosmos job row lives (per-item `ttl`), always longer than the zip retention. |
| `BULK_DOWNLOADS_QUEUE` | unset | Storage queue name. Empty turns the feature off: no worker registers and `POST` answers 503. |
| `BULK_CLEANUP_SCHEDULE` | unset | NCRONTAB for the cleanup timer. Empty with `BULK_DOWNLOADS_QUEUE` set defaults to `0 30 3 * * *`. Empty with no queue registers no timer. |

All thirteen are `src/config.js` app settings, plumbed through `azure/modules/api-function-flex.bicep`.
Each throws at process start on a value that is not a whole non-negative number, so a typo fails the
deploy.

A request takes an in-flight slot when it clears the quota check. The slot comes back once: on a
refusal, a server error, `ready`, a cancel, or a failed last delivery. A failure with a retry left
keeps it.

`slotReleasedAt` on the job row stops a double release. The worker, a cancel and the cleanup sweep
each write that stamp under a condition only one can satisfy, and the loser releases nothing.

## Zip layout

- Zip name: `EPIC documents - <project name>.zip` when every document comes from one project,
  `EPIC documents - <N> projects.zip` when it spans several, and `EPIC documents.zip` when the one
  project's name is hidden from this caller or cleans to nothing. A multi-part job adds
  ` (part <n> of <partCount>)` before the extension. The presigned URL's content-disposition carries
  the name, not the storage key.
- One folder per project, named from the project's `name`, cleaned and cut to 100 characters. A
  document whose project cannot be resolved, or whose folder name cleans to nothing, goes in
  `unknown-project/`. A folder named `errors.txt` in any case becomes `errors.txt (project)`.
- File name: the document row passes the same field redactor as any other read first, so a withheld
  name cannot leak. The name is `documentFileName`, else `displayName`. When that cleans to nothing,
  the cleaned document id names it, else `document`. It ends in the extension from `fileExt`, or its
  own extension when `fileExt` is missing, and the whole name is cut to 150 characters.
- Cleaning applies to the project name in the zip name, the folder name and the file name:
  - Removed: `<>:"|?*`, `/`, `\`, control characters, and bidi and invisible characters. Zero width
    joiner, zero width non-joiner and the emoji variation selectors stay.
  - Look-alikes of `/`, `\`, `.` and `<>:"|?*` in the fullwidth and small forms count as the plain
    character. So the separators and `<>:"|?*` are removed, and a dot is trimmed at either end.
  - Also removed: the division slash, fraction slash, yen sign, won sign, set minus and ratio. Old zip
    tools on some Windows code pages read them as a separator or a colon.
  - A run of two or more whitespace characters becomes one space.
  - Dots and whitespace are trimmed from both ends, again after the length cut. A cut never keeps half
    of a character.
  - A Windows device name (`CON`, `PRN`, `AUX`, `NUL`, `CONIN$`, `CONOUT$`, `COM` or `LPT` plus a
    digit) gets `_` in front, for example `CON.pdf` becomes `_CON.pdf`. The check is case-insensitive on
    the text before the first dot.
- Two entry paths that differ only in letter case or in Unicode composition count as the same name. The
  second gets ` (2)`, the next ` (3)`, before the extension, because Windows and macOS ignore case
  and macOS ignores composition.
- `zip-stream` writes STORE (uncompressed) straight into the multipart upload; no zip is buffered
  whole.
- `errors.txt` goes into the last part only, one line per skipped or damaged document:
  `<documentId>\t<name>\t<reason>`. Reasons are a fixed vocabulary, never the object store's message:

  | Reason | Meaning |
  |---|---|
  | `not available` | No document row for the manifest read: unpublished since submit, deleted, or never visible to this caller. One reason, so the text does not disclose which. |
  | `no object key` | Row found, but `s3Key` is empty. |
  | `unavailable` | The object could not be opened. |
  | `truncated` | The stream failed partway. The entry stays in the zip with the bytes that arrived and is excluded from `includedCount`. |

## Part splitting

The worker packs parts while it streams, in the order the caller submitted the ids. It opens up to
`BULK_FETCH_AHEAD` objects ahead of the entry it is writing and writes entries one at a time. A
stream that resets while waiting is opened once more before it counts as that document's error.

Before adding a document, the worker starts a new part if the current one has written
`BULK_MAX_BYTES` or the document's recorded `fileSize` would carry it over. A document with no recorded size packs like any other. The bytes the archive wrote close a part,
not the sizes on the rows.

`estimatedPartCount` comes from `packParts` in `src/jobs/pack-parts.js`, which counts a missing
`fileSize` as 0.

## Access rules

Field and row visibility follow [[Attribute-Level-Access]] and [[ADR-004-Read-ACL-Authorization-Model]].
A job adds:

- The controller stores the caller's resolved access (`resolveAccess(req)`) on the job row at submit
  time. The worker re-runs the document read with that snapshot instead of trusting the id list, so a
  document unpublished since submit is dropped and listed in `errors.txt`. The worker never passes a
  compartment and never uses `systemAccess()`.
- Roles in the snapshot stay frozen, because they are the selection the caller asked for. The worker
  re-checks credentials against the live registry before the run and drops revoked or expired ones.
  The re-check covers every party the request loaded grants for (subject, API key id and realm
  groups, stored on the row as `parties`) and only narrows the snapshot.
- The per-requester quota keys on the same identity: an API key id or signed-in subject, otherwise
  the caller's IP address (`src/utils/caller-ip.js`).

Behind APIM the last `X-Forwarded-For` hop is APIM itself, so every public caller would share one
bucket. The app trusts one of two hops instead, each proven by a header only the platform that
appended it could set:

- **Front Door first.** eagle-edge (profile `eagle-edge-<env>`) overwrites `X-Edge-Secret` on every
  request it forwards. A match with `EDGE_SECRET` makes the key `X-Azure-SocketIP`, the peer Front
  Door accepted the connection from. `X-Azure-ClientIP` is never used, because a browser can pick it
  through `X-Forwarded-For`. The secret's location is in
  [[API-Gateway]] "Front Door edge secret".
- **APIM otherwise.** APIM asserts the address it saw as `X-Client-Ip`, trusted only with the gateway
  secret APIM sets beside it (`azure/modules/apim.bicep`).
- An asserted address in `TRUSTED_PROXY_IPS` (addresses or CIDRs of the OpenShift rproxy that fronts
  eagle-public) gives the first `X-Forwarded-For` hop left of it that is not trusted. The walk starts
  at the asserted hop's position, because the browser's hop sits left of the Front Door and APIM hops.
- Any other asserted address is the key itself.
- A request that bypasses Front Door and APIM presents neither secret. It falls back to the last
  `X-Forwarded-For` hop the platform appended.

`TRUSTED_PROXY_IPS` is set in test and prod, so the walk skips the rproxy hop in both. Changing it per
environment is in [[Bulk-Download-Operations]].

## Infrastructure

| Resource | Name |
|---|---|
| Queue | `bulk-downloads` (test), set by the `bulkDownloadsQueue` bicep param. Empty in prod. |
| Poison queue | `bulk-downloads-poison`, created with the main queue |
| Cosmos container | `bulkDownloads`, partition key `/id`, `defaultTtl: -1`. Only `/status`, `/requesterKey` and `/finishedAt` are indexed; id lists, access snapshot, errors and parts are excluded. |
| Poison alert | `demi-bulk-download-failed-<env>`, deployed when `deployBulkDownloadPoisonAlert` is `true`. Severity 2, fires on an `AppTraces` row containing `[bulk] job failed` within 15 minutes. |

`host.json` queue settings: `messageEncoding: "none"`, `batchSize: 1`,
`newBatchThreshold: 0`, `maxDequeueCount: 3`, `visibilityTimeout: "01:00:00"`. `batchSize: 1` builds
one zip per instance at a time. Flex scales out (up to 20 instances) instead, which bounds each
instance's multipart upload buffer.

The worker logs `[bulk] job failed <id>: ...` only on the delivery that poisons the message (the
last of `maxDequeueCount`). Earlier attempts log `[bulk] attempt failed`, so the alert skips jobs
the queue will retry.

The access log masks the job id in `GET|POST /api/bulk-downloads/<id>`, because a logged bearer id
would let a log reader poll or download the job.

## Client guidance

- Poll every few seconds until `status` is `ready`, `failed`, `expired` or `cancelled`.
- Start each part's download with same-tab navigation (`location.assign(url)`, or a synthetic `<a>`
  click without `target=_blank`). `window.open` needs a user gesture that Safari blocks on an async
  response. The presigned URL carries `Content-Disposition: attachment`, so this downloads.
- More than one part raises the browser's "allow multiple downloads" prompt once. Fire the URLs
  sequentially.
- Keep the job id in `localStorage` and resume polling on reload. Closing the tab does not cancel
  the job.

## See also

- [[Bulk-Download-Operations]]: enable in an environment, poison-queue runbook
- [[Environment-Reality-and-Operational-Gotchas]]: queue trigger encoding, `s3Key` visibility
- [[Attribute-Level-Access]]: how `resolveAccess` and the read ACL work
- [[Architecture]]: object store and Cosmos containers
