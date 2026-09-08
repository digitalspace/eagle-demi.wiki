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

## Set `TRUSTED_PROXY_IPS` per environment

The anonymous bulk-download quota keys on caller IP (see [[Bulk-Download]] Access rules). Without
this setting, every eagle-public visitor in an environment behind the OpenShift rproxy shares one
quota bucket.

1. Find the egress address (or pod network CIDR) of the OpenShift rproxy that fronts eagle-public in
   the target environment — the address APIM will see asserted as `X-Client-Ip` for every
   eagle-public request.
2. Set `TRUSTED_PROXY_IPS` in the environment's `.bicepparam` file (`azure/main.test.bicepparam` or
   `azure/main.prod.bicepparam`) to that address. A comma-separated list accepts several addresses;
   an entry with a `/` is read as a CIDR (`10.0.0.0/8` for an in-cluster router hop), anything else
   as an exact match.
3. Run `scripts/deploy-infra.sh <env> --live` by hand.
4. Confirm `TRUSTED_PROXY_IPS` landed on `demi-api-fc-<env>` app settings.
5. From an eagle-public browser session, start two anonymous bulk-download jobs and confirm they
   count against the same quota bucket, not two — the earlier one should count toward
   `BULK_MAX_PENDING`.

Leaving `TRUSTED_PROXY_IPS` empty is not a security hole: the quota key falls back to the rproxy's
own address for every caller, which only makes the shared bucket wider, never removes the check.

## Natural sort rollout

`sortBy=displayName` on `GET /api/documents` orders by `displayNameSort`, a zero-padded copy of
`displayName` computed by `src/helpers/natural-sort.js` (see [[Search-Index-Reference]]). Rolling
the field into an environment that predates it takes four steps, in order:

1. **Index PUT.** Apply the `documents` index definition carrying the `displayNameSort` field
   (`azure/search/indexes/documents.json`) with `src/scripts/apply-search-definitions.js`. The
   script widens a live index in place; it never refuses this change because it only adds a field.
2. **Data source PUT.** Confirm the `demi-documents-ds` data source `SELECT` already returns
   `displayNameSort` — `src/scripts/put-search-datasources.js` if not. Skipping this step leaves the
   new index field permanently null: the indexer can only forward what the data source selects.
3. **Backfill.** Run `node src/scripts/backfill-display-name-sort.js` (dry run by default, `--live`
   to write) to stamp `displayNameSort` onto every document row written before the four write sites
   started computing it. Cosmos is private-endpoint-only and keyless, so a live run executes on the
   devbox (`demi-devbox-<env>`) via `demi-run` — see the root `README.md` "Running anything against
   the database".
4. **Indexer catch-up.** No manual indexer run is needed: a Patch operation moves a document row's
   `_ts`, so the `documents-indexer`'s `PT5M` schedule re-pulls every patched row on its own.

Doing this out of order leaves `sortBy=displayName` ordering on a null field for whichever rows
have not yet passed through the step already done — the app never errors, it just orders wrong.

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

Measured 2026-09-08 on test: raising `BULK_FETCH_CONCURRENCY` from 1 to 4 made no difference to
worker throughput, about 6 MB/s either way. The serial multipart zip upload sets the ceiling, not
the object fetches. Details in the repo file `docs/bulk-download-performance.md`.

## Backfill missing objects on test

The test bucket holds a copy of the prod bucket taken before ~2020-05, so documents posted after
that date have a row and no file: the download 404s and a bulk-download part fails on them. Every
`s3Key` exists in the prod bucket `ozwdez` on the same object-store host under the identical key
with no prefix, so `src/scripts/backfill-objects.js` copies the missing ones across.

The script needs the MinIO settings, which are not in the devbox's app settings. Put them in
`/home/demi/.minio-env` (`MINIO_HOST`, `MINIO_PORT`, `MINIO_USE_SSL`, `MINIO_ACCESS_KEY`,
`MINIO_SECRET_KEY`, `MINIO_BUCKET_NAME`, `MINIO_KEY_PREFIX`, `MINIO_REGION`) and source it into the
run.

Add `SOURCE_MINIO_ACCESS_KEY` and `SOURCE_MINIO_SECRET_KEY` to the same file — plus
`SOURCE_MINIO_HOST`, `SOURCE_MINIO_PORT` and `SOURCE_MINIO_USE_SSL` when the source bucket sits on
another endpoint — when the target credentials are not authorized on the source bucket: with a
source key set the script reads each object under that second credential and streams it into the
target bucket, instead of asking the object store for a server-side copy. The probe and the
progress line report which of the two runs, `transfer=stream` or `transfer=copy`.

1. **Probe first.** One document's key is stat'd in both buckets. Exit 0 means the credentials can
   read the prod bucket; exit 1 means they cannot, and nothing else in this section will work.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && node src/scripts/backfill-objects.js --probe'
   ```

2. **Dry run.** Without `--live` the script stats every key and counts the gap, writing nothing.
   `planned` is how many objects a live run would copy. Add `--limit 200` for a quick trial.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && node src/scripts/backfill-objects.js --since 2020-01-01'
   ```

3. **Live run**, detached with a log file, since a full scan outlasts a single run-command
   invocation:

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && nohup node src/scripts/backfill-objects.js --since 2020-01-01 --live > /home/demi/backfill-objects.log 2>&1 &'
   ```

4. **Read the summary line** at the end of the log: `scanned`, `noKey`, `present`, `planned`,
   `copied`, `missingInSource`, `failed`. `missingInSource` is a key absent from prod too, which no
   re-run fixes. `failed` is anything else, with the first 20 keys logged; the exit code is
   non-zero when it is not 0.

Options: `--source-bucket` (default `ozwdez`), `--since` (default: every document), `--concurrency`
(default 4), `--limit`. Re-running is safe: each key is stat'd in the target before it is copied, so
a killed run picks up where it stopped.

## See also

- [[Bulk-Download]] — request/response shapes, caps, job lifecycle, access rules
- [[Operating-DEMI-in-Azure]] — what-if/live deploy convention
