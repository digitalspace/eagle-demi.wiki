# Bulk download: operations

How to turn the feature on in an environment and how to work the poison queue. Field reference and
behaviour: [[Bulk-Download]].

## Enable in an environment

1. Set `bulkDownloadsQueue` in the environment's `.bicepparam` file (`azure/main.test.bicepparam` or
   `azure/main.prod.bicepparam`). Empty means the feature is off and no worker registers. Leaving
   `bulkCleanupSchedule` empty while `bulkDownloadsQueue` is set still deploys a cleanup timer, on a
   default schedule of `0 30 3 * * *`; set `bulkCleanupSchedule` explicitly only to move that hour.
2. Optionally set `deployBulkDownloadPoisonAlert = true` in the same file to deploy the poison-queue
   alert.
3. Run `scripts/deploy-infra.sh <env> --live` by hand (see [[Operating-DEMI-in-Azure]] for the
   what-if/live convention). Infrastructure has no CI path.
4. Confirm `BULK_DOWNLOADS_QUEUE` and `BULK_CLEANUP_SCHEDULE` app settings landed on
   `demi-api-fc-<env>` and that `POST /api/bulk-downloads` with two ids answers 202 rather than 503.

## Poison-queue runbook

A job's worker retries up to `maxDequeueCount` (3) times before the storage queue moves the message
to `bulk-downloads-poison`. Each retry re-runs the job from `queued` state, so most transient
failures (an object-store blip) self-heal before reaching the poison queue.

1. The `demi-bulk-download-failed-<env>` alert fires when it does reach it — the job row is already
   `failed`, the requester already sees that status, and the job's in-flight quota slot is back.
2. Read the poison message body: it is the bare job id (`messageEncoding: "none"` — do not base64
   decode it).
3. Read the job row (`GET /api/bulk-downloads/{id}` or a Cosmos point read on `bulkDownloads`) for
   `error`, the message the worker logged before it last threw.
4. To retry: either copy the message text back onto the `bulk-downloads` queue (same job id, same
   row, resumes from `queued`), or have the requester `POST /api/bulk-downloads` again with the same
   `documentIds` to get a fresh job id. A requeued job holds no quota slot, and the `slotReleasedAt`
   on its row stops the retry releasing one a second time.
5. Delete the poison message once retried, so it does not re-fire the alert on the next poison-queue
   sweep.

## Stage 0 measurements

Measured 2026-09-01 against the test corpus, ahead of shipping the caps in [[Bulk-Download]]:

- `s3Key` missing on 0 of 61,587 documents — no backfill needed before turning the feature on.
- Largest single document: 1,258,271,336 bytes (1.17 GiB), under the 2 GiB part cap, so no document
  in the corpus forces a single-file part on its own.
- Largest projects by total size: project 91 (589 docs, 8.18 GiB), 126 (592 docs, 8.17 GiB), 45 (624
  docs, 6.74 GiB), 159 (1,261 docs, 5.62 GiB), 272 (2,158 docs, 5.14 GiB) — each packs into 5 parts
  or fewer and stays under the 20 GiB total-job cap, so the caps needed no adjustment.

## See also

- [[Bulk-Download]] — request/response shapes, caps, job lifecycle, access rules
- [[Operating-DEMI-in-Azure]] — what-if/live deploy convention
