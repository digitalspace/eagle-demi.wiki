# Bulk download: operations

How to turn the feature on in an environment and how to work the poison queues. Field reference and behaviour: [[Bulk-Download]].

## Enable in an environment

1. Set `bulkDownloadsQueue` in the environment's `.bicepparam` file (`azure/main.test.bicepparam` or `azure/main.prod.bicepparam`). Empty means the feature is off and no worker registers.
2. Leave `bulkCleanupSchedule` empty to get the cleanup timer on its default schedule, `0 30 3 * * *`. Set it only to move that hour.
3. Optionally set `deployBulkDownloadPoisonAlert = true` in the same file to deploy the poison-queue alert.
4. Run `scripts/deploy-infra.sh <env> --live` by hand; see [[Operating-DEMI-in-Azure]] for the what-if/live convention. Infrastructure has no CI path.
5. Confirm the `BULK_DOWNLOADS_QUEUE` and `BULK_CLEANUP_SCHEDULE` app settings landed on `demi-api-fc-<env>`. Then confirm `POST /api/bulk-downloads` with two ids answers 202, not 503.

## Set `TRUSTED_PROXY_IPS` per environment

The anonymous bulk-download quota keys on caller IP (see [[Bulk-Download]] Access rules). Without this setting, every eagle-public visitor in an environment behind the OpenShift rproxy shares one quota bucket.

1. Find the egress address (or pod network CIDR) of the rproxy that fronts eagle-public in the target environment. It is the address APIM sees asserted as `X-Client-Ip` on every eagle-public request.
2. Set `trustedProxyIps` in the environment's `.bicepparam` file to that address. A comma-separated list accepts several. An entry with a `/` is read as a CIDR (`10.0.0.0/8` for an in-cluster router hop); anything else is an exact match.
3. Run `scripts/deploy-infra.sh <env> --live` by hand.
4. Confirm `TRUSTED_PROXY_IPS` landed in the `demi-api-fc-<env>` app settings.
5. From an eagle-public browser session, start two anonymous bulk-download jobs. Both must count against the same quota bucket; the earlier one counts toward `BULK_MAX_PENDING`.

Leaving the setting empty weakens nothing: the quota key falls back to the rproxy's own address for every caller, which only widens the shared bucket.

## Natural sort rollout

`sortBy=displayName` on `GET /api/documents` orders by `displayNameSort`, a zero-padded copy of `displayName` from `src/helpers/natural-sort.js` (see [[Search-Index-Reference]]). Rolling the field into an environment takes four steps, in order:

1. **Index PUT.** Apply the `documents` index definition (`azure/search/indexes/documents.json`) with `src/scripts/apply-search-definitions.js`. The script widens a live index in place and never refuses a change that only adds a field.
2. **Data source PUT.** Confirm the `SELECT` of `demi-documents-ds` returns `displayNameSort`; write it with `src/scripts/put-search-datasources.js` if not. The indexer forwards only what the data source selects, so skipping this leaves the index field null for good.
3. **Backfill.** Run `node src/scripts/backfill-display-name-sort.js`, a dry run by default; add `--live` to write. It stamps `displayNameSort` onto every document row written before the write sites computed it.
   - Cosmos is private-endpoint-only and keyless, so a live run executes on the devbox (`demi-devbox-<env>`) via `demi-run`; see the root `README.md` "Running anything against the database".
   - The walk covers every partition the document rows name, plus one bucket for rows whose `projectId` is JSON null or absent. That bucket is read cross-partition and patched on its own null key.
   - The bucket counts toward `expected`. A `scanned` count short of `expected` prints INCOMPLETE and exits 1.
4. **Indexer catch-up.** No manual run is needed. A Patch moves a row's `_ts`, so the `PT5M` schedule of `documents-indexer` re-pulls every patched row.

Out of order, `sortBy=displayName` orders on a null field for the rows that have not yet passed through the step already done. The app never errors; it orders wrong.

## Chunk parent-field rollout

Steps, flags and repairs: [[Chunk-Parent-Field-Backfill]].

## Poison-queue runbook

Two queues run on this storage account: `bulk-downloads`, whose messages are a bare job id, and `chunk-restamp`, whose messages are JSON (`{"documentId","projectId"}`). Both get three deliveries (`maxDequeueCount` in `host.json`), but they wait for them differently.

`visibilityTimeout` in `host.json` is one hour, sized for a zip that can run for half an hour, and applies to every queue in the app. A chunk re-stamp that hits a transient Cosmos error does not wait that long. The handler re-sends the message with a 30-second delay, doubling per attempt, carries the attempt number in the body, and returns so the original completes.

Only the last chunk re-stamp delivery throws, which moves the message to `chunk-restamp-poison`. Only that delivery logs `[chunk restamp] job failed` with the document id, which is the line `demi-chunk-restamp-failed-<env>` matches. Earlier attempts log at warn and raise nothing.

### Chunk re-stamp

A message in `chunk-restamp-poison` means one document's chunks still carry old parent-field values. Run the project repair in [[Chunk-Parent-Field-Backfill]] "Repair", or re-send the message: the handler re-reads the document row.

### Bulk download

A bulk-download job retries up to three times before the message moves to `bulk-downloads-poison`. Each retry re-runs the job from `queued`, so most transient failures, such as an object-store blip, self-heal.

1. The `demi-bulk-download-failed-<env>` alert fires when a message reaches the poison queue. The job row is already `failed`, the requester already sees that status, and the job's in-flight quota slot is back.
2. Read the poison message body. It is the bare job id (`messageEncoding: "none"`), so do not base64-decode it.
3. Read the job row (`GET /api/bulk-downloads/{id}` or a Cosmos point read on `bulkDownloads`) for `error`, the message the worker logged before its last throw.
4. To retry, copy the message text back onto the `bulk-downloads` queue (same job id, same row, resumes from `queued`). Or have the requester `POST /api/bulk-downloads` again with the same `documentIds` for a fresh job id.
5. Delete the poison message once retried, so the next poison-queue sweep does not re-fire the alert.

A requeued job holds no quota slot. The `slotReleasedAt` on its row stops the retry releasing one a second time.

## Backfill missing objects on test

The test bucket (`zdspnb`, no key prefix) lacks objects for rows copied from prod, so their download 404s and a bulk-download part fails. The gap is not backfilled by default, because `zdspnb` is eagle-api TEST's own bucket. Every missing `s3Key` exists in the prod bucket `ozwdez` under the identical key, so `src/scripts/backfill-objects.js` can copy them across once someone decides to fill the gap.

The script needs the MinIO settings, which are not in the devbox's app settings. Put them in `/home/demi/.minio-env` and source it into the run:

- `MINIO_HOST`, `MINIO_PORT`, `MINIO_USE_SSL`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`
- `MINIO_BUCKET_NAME`, `MINIO_KEY_PREFIX`, `MINIO_REGION`

When the target credentials are not authorized on the source bucket, add `SOURCE_MINIO_ACCESS_KEY` and `SOURCE_MINIO_SECRET_KEY` to the same file. Add `SOURCE_MINIO_HOST`, `SOURCE_MINIO_PORT` and `SOURCE_MINIO_USE_SSL` too when the source bucket sits on another endpoint.

With a source key set, the script reads each object under that second credential and streams it into the target bucket, not a server-side copy. The probe and the progress line report `transfer=stream` or `transfer=copy`.

1. **Probe first.** The probe stats one document's key in both buckets. Exit 0 means the credentials can read the prod bucket; exit 1 means they cannot, and nothing else here works.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && node src/scripts/backfill-objects.js --probe'
   ```

2. **Dry run.** Without `--live` the script stats every key and counts the gap, writing nothing. `planned` is how many objects a live run would copy. Add `--limit 200` for a quick trial.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && node src/scripts/backfill-objects.js --since 1970-01-01'
   ```

3. **Live run**, detached with a log file, since a full scan outlasts one run-command invocation. It writes into `zdspnb`, so get a decision to fill the gap first.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && nohup node src/scripts/backfill-objects.js --since 1970-01-01 --live > /home/demi/backfill-objects.log 2>&1 &'
   ```

4. **Read the summary line** at the end of the log: `scanned`, `noKey`, `present`, `planned`, `copied`, `missingInSource`, `failed`.
   - `missingInSource` is a key absent from prod too, which no re-run fixes.
   - `failed` is anything else, with the first 20 keys logged. The exit code is non-zero when it is not 0.

Options: `--source-bucket` (default `ozwdez`), `--since` (default: every document; rows with no `datePosted` are skipped), `--concurrency` (default 4), `--limit`. Re-running is safe: each key is stat'd in the target before it is copied, so a killed run resumes where it stopped.

## See also

- [[Bulk-Download]] — request/response shapes, caps, job lifecycle, access rules
- [[Operating-DEMI-in-Azure]] — what-if/live deploy convention
