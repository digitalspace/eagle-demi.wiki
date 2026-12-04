# Document backup: revert and drill

How to put documents back from the Azure archive backup, and how to run the restore drill. The
account, access rules and backup run are in [[Document-Backup]].

The stores honour the `Content-MD5` header the tool relies on: NRS answers a wrong value with 400
`InvalidDigest`, and Azure Blob refuses bytes that miss the header. The tool does not send `If-Match`, because the NRS store answers 412 to it on
objects stored years ago, even when the ETag matches. Each write is verified afterwards by reading the
object back.

The tool's writes (live `rehydrate` and `apply`) are covered by unit tests with fake stores only. No
live run has written to a bucket (measured 2026-10-06).

## Revert documents to the backup

The revert tool, `src/scripts/restore-originals.js`, copies the original from the archive back over
the bucket object and marks each document's `pdfTitle` record `restored`. It has four modes, and
only the last one writes. Each mode is a dry run unless given `--live`.

Before starting:

- Stop the PDF title worker: disable the function `pdf_title_run` on `demi-pdf-title-<env>` (or set
  `PDF_TITLE_LIVE` off), then wait for the running tick to finish (about 3 minutes). Re-enable it
  after the restore. The tool re-reads each document's lease before it writes and refuses a leased row.
- Blob storage and Cosmos need different identities, and no one identity holds both. Cosmos clients
  sign in as `AZURE_CLIENT_ID`; blob storage clients sign in as `BACKUP_CLIENT_ID` when set, else as
  `AZURE_CLIENT_ID` (shared with `backup-originals.js`, `defaultContainers`). With one identity,
  `demi-identity-<env>` can `plan` but `status` fails on `restore`, where it has no role; the writer
  cannot `plan` (Cosmos RBAC error).
- Run shape: `AZURE_CLIENT_ID` is the client id of `demi-identity-<env>` and `BACKUP_CLIENT_ID` is the
  client id of `eagle-backup-writer-<env>`, during a `grantWriter=true` window, from a VM that has
  both identities attached. Take the object-store settings from the backup env file (see "Run a
  backup" in [[Document-Backup]]).
- Blob names are the stored `s3Key`, so the tool refuses `STORAGE_BACKEND=minio` with a non-empty
  `MINIO_KEY_PREFIX`. With `STORAGE_BACKEND=azure` it runs and writes to the documents container. The
  store sync then copies the restored bytes to NRS.

Choose the documents with exactly one of `--id <docId>`, `--ids <file>` (one id per line),
`--project <projectId>` or `--all-changed` (every document, keeping rows that need work). A row is
one bucket key with the selected documents that store it. The examples use `--ids ids.txt`. Every
mode also takes `--max N`, `--concurrency N` (default 8), `--container` and `--restore-container`.

1. Download the manifest of the verify run and run `plan`. The manifest path in `manifests` is
   `<env>/<runId>/objects.jsonl.gz`. The tool logs the manifest's sha256; compare it with the
   manifest line in `summary.json`:

   ```
   az storage blob download --auth-mode login --account-name <account> -c manifests -n <env>/<runId>/objects.jsonl.gz -f objects.jsonl.gz
   node src/scripts/restore-originals.js plan --all-changed --manifest objects.jsonl.gz --out ids.txt
   ```

   `plan` is read-only. It logs one line per row with a decision. `--out` saves the ids of the rows
   that need work, so later steps act on the same set.

   | Decision | Meaning |
   |---|---|
   | `restore` | The bucket object differs from the backup, by size, MD5 or ETag. On Azure it also restores an object whose bytes do not hash to the backup |
   | `record-only` | The object already matches but a record still says titled. A rerun finishes a run that stopped after the write |
   | `unchanged` | Nothing to do |
   | `refused` | The row is not touched. Reasons include `no-backup`, `backup-not-verified:<status>`, `missing-in-bucket`, a lease or in-flight title, and `record-original-differs` |

   On Azure a writer can set an object's Content-MD5, so a match on it proves nothing. When size
   and Content-MD5 match but the ETag is not the one recorded at backup, `plan` reads the object
   and hashes it against the manifest. Other bytes give `restore` with reason `bytes-differ`. A
   failed read gives `restore` with reason `bytes-unread: <error>`.

   The manifest holds NRS ETags, which never match on Azure. A plan with `--all-changed` on Azure
   therefore reads every object that otherwise matches its backup. NRS objects are not read.

2. Rehydrate, because archived blobs cannot be read. This copies each `restore` row into the
   `restore` container at Cool tier, standard priority. Run it without `--live` first, then with it:

   ```
   node src/scripts/restore-originals.js rehydrate --ids ids.txt --manifest objects.jsonl.gz --account <account> --live
   ```

   Rerunning is safe: pending and ready copies are skipped and failed ones start again.

3. Wait up to 15 hours, then check. `status` counts rows as `absent`, `pending`, `ready` and
   `failed`. It exits 2 while any row is not ready:

   ```
   node src/scripts/restore-originals.js status --ids ids.txt --manifest objects.jsonl.gz --account <account>
   ```

4. Apply. The dry run prints `would write N rows; rerun with --live --confirm N`; repeat with
   `--live --confirm N` using that N. A missing or different count writes nothing and exits 1.

   A row not yet rehydrated stays `pending` and the dry run exits 2:

   ```
   node src/scripts/restore-originals.js apply --ids ids.txt --manifest objects.jsonl.gz --account <account>
   node src/scripts/restore-originals.js apply --ids ids.txt --manifest objects.jsonl.gz --account <account> --live --confirm <N>
   ```

   Rows are written one at a time. For each row the tool:

   1. Downloads the rehydrated blob and checks its size, MD5 and sha256 against the manifest.
   2. Re-reads the documents and skips the row if one has been leased since the plan.
   3. Reads the object's ETag just before the write. If it differs from the ETag seen at plan
      time, the row is reported as `changed` and skipped. Otherwise it sends a signed PUT with a
      `Content-MD5` header and no `If-Match`, because the store rejects `If-Match` on older objects.
   4. Reads the whole object back and checks size, MD5 and sha256. A mismatch is
      `failed: read-back-mismatch` and the record is left alone.
   5. Updates each stale record: `pdfTitle.status` is `restored`, `reason` is `archive-restore`,
      `title`, `titledLength` and `titledSha256` are null, and `at` is set. The original fields are
      kept.

5. Ask the owner to remove the grants from the identity.

Exit codes: 0 clean; 1 any row refused, changed or failed, or an id not found; 2 rows still
rehydrating. Each row logs `[restore] <mode> key=<key> docs=<ids> outcome=<o> reason=<r>`, then a
summary line.

The tool never deletes from the bucket or the archive. Both buckets have versioning enabled and expire
older versions after 60 days (measured 2026-10-05), so a replaced file stays recoverable for 60 days.
The lifecycle rule removes rehydrated copies in `restore` 30 days after creation.

## Limits of the revert tool

- Rehydration takes up to 15 hours at standard priority. The tool offers no high priority.
- It refuses a row whose object is missing from the bucket, and a row whose record has an in-flight
  title.
- The `restored` status offers the file for titling again if the document is eligible.
- Blob storage uses `BACKUP_CLIENT_ID` and Cosmos uses `AZURE_CLIENT_ID`; see "Before starting".

Cost: about $0.001 for a 3 MB file. A full restore of 1 TB is about $22.50 for the read-back and
about $82 in operations, plus Cool storage while the copies are held. Egress is not priced.

## Restore drill

The drill proves that archived content comes back intact. It copies a random sample of backup blobs
into `restore`, waits for rehydration, compares each file's sha256 with its metadata, and deletes
the copies. Use 20 blobs on test and 10 on prod. It runs as the writer identity (grant steps are in
[[Document-Backup]]), in two phases up to 15 hours apart, so the grant must stay on until the check
has run: the check reads and deletes in `restore`.

1. Start. Writes the list to `--drill-list` (live only) and starts the copies:

   ```
   node src/scripts/backup-originals.js drill --account $ACCT --drill-list /home/demi/backup-run/drill.jsonl --sample 20 --live
   ```

2. Check, after rehydration ends. With `--live` it deletes each copy that matches. Exit 0 means all
   matched, 2 means some are still rehydrating (rerun later), 1 means a mismatch or a failed copy.

   A check right after the grant deploys can fail every copy until the role propagates; rerun after
   a few minutes:

   ```
   node src/scripts/backup-originals.js drill --account $ACCT --drill-list /home/demi/backup-run/drill.jsonl --check --live
   ```

Copies left in `restore` are deleted by the lifecycle rule 30 days after creation.
