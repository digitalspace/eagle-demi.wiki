# Document backup: revert and drill

How to put documents back from the Azure archive backup, and how to run the restore drill. The
account, access rules and backup run are in [[Document-Backup]].

Measured 2026-10-05: the revert tool has not written to any bucket. It is covered by unit tests
with fake stores. The drill started 20 copies on test; its read-back check has not passed. The
commands below come from the scripts' argument parsing and unit tests, and any command marked "not
yet run as written" has not been run on a real environment.

The object store honours the two headers the tool relies on. `If-Match` returns 412 on a mismatch,
also as an unsigned header on a presigned PUT, and a wrong `Content-MD5` returns 400
`InvalidDigest`. Both were tested against the test bucket on 2026-10-05.

## Revert documents to the backup

The revert tool, `src/scripts/restore-originals.js`, copies the original from the archive back over
the bucket object and marks each document's `pdfTitle` record `restored`. It has four modes, and
only the last one writes. Each mode is a dry run unless given `--live`.

Before starting:

- The PDF title worker is not deployed, so there is nothing to stop. The tool re-reads each
  document's lease before it writes and refuses a leased row.
- Get the owner to grant Data Reader on `originals` and `manifests` and Data Contributor on
  `restore` to the identity you run as. The tool picks its identity from `AZURE_CLIENT_ID`. The same
  process also reads and writes Cosmos, so run it on the devbox with the environment's object-store
  settings from the backup env file (see "Run a backup" in [[Document-Backup]]).
- The tool needs `STORAGE_BACKEND=minio` and an empty `MINIO_KEY_PREFIX`, because blob names are the
  stored `s3Key`. It refuses to run otherwise.

Choose the documents with exactly one of `--id <docId>`, `--ids <file>` (one id per line),
`--project <projectId>` or `--all-changed` (every document, keeping rows that need work). A row is
one bucket key with the selected documents that store it. The examples use `--ids ids.txt`. Every
mode also takes `--max N`, `--concurrency N` (default 8), `--container` and `--restore-container`.

1. Download the manifest of the verify run and run `plan`. The manifest path in `manifests` is
   `<env>/<runId>/objects.jsonl.gz`. The tool logs the manifest's sha256; compare it with the
   manifest line in `summary.json`. Not yet run as written:

   ```
   az storage blob download --auth-mode login --account-name <account> -c manifests -n <env>/<runId>/objects.jsonl.gz -f objects.jsonl.gz
   node src/scripts/restore-originals.js plan --all-changed --manifest objects.jsonl.gz --out ids.txt
   ```

   `plan` is read-only. It logs one line per row with a decision. `--out` saves the ids of the rows
   that need work, so later steps act on the same set.

   | Decision | Meaning |
   |---|---|
   | `restore` | The bucket object differs from the backup, by size, MD5 or ETag |
   | `record-only` | The object already matches but a record still says titled. A rerun finishes a run that stopped after the write |
   | `unchanged` | Nothing to do |
   | `refused` | The row is not touched. Reasons include `no-backup`, `backup-not-verified:<status>`, `missing-in-bucket`, a lease or in-flight title, and `record-original-differs` |

2. Rehydrate. Archived blobs cannot be read. This copies each `restore` row into the `restore`
   container at Cool tier, standard priority. Run it without `--live` first, then with it. Not yet
   run as written:

   ```
   node src/scripts/restore-originals.js rehydrate --ids ids.txt --manifest objects.jsonl.gz --account <account> --live
   ```

   Rerunning is safe: pending and ready copies are skipped and failed ones start again.

3. Wait up to 15 hours, then check. `status` counts rows as `absent`, `pending`, `ready` and
   `failed`. It exits 2 while any row is not ready. Not yet run as written:

   ```
   node src/scripts/restore-originals.js status --ids ids.txt --manifest objects.jsonl.gz --account <account>
   ```

4. Apply. The dry run prints `would write N rows; rerun with --live --confirm N`. Run it, then
   repeat with `--live --confirm N`, using that N. A missing or different count writes nothing and
   exits 1. Not yet run as written:

   ```
   node src/scripts/restore-originals.js apply --ids ids.txt --manifest objects.jsonl.gz --account <account>
   node src/scripts/restore-originals.js apply --ids ids.txt --manifest objects.jsonl.gz --account <account> --live --confirm <N>
   ```

   Rows are written one at a time. For each row the tool:

   1. Downloads the rehydrated blob and checks its size, MD5 and sha256 against the manifest.
   2. Re-reads the documents and skips the row if one has been leased since the plan.
   3. Sends a signed PUT with `If-Match` set to the ETag seen at plan time and a `Content-MD5`
      header. If the object changed since the plan, the row is reported as `changed` and skipped.
   4. Reads the whole object back and checks size, MD5 and sha256. A mismatch is
      `failed: read-back-mismatch` and the record is left alone.
   5. Updates each stale record: `pdfTitle.status` is `restored`, `reason` is `archive-restore`,
      `title`, `titledLength` and `titledSha256` are null, and `at` is set. The original fields are
      kept.

5. Ask the owner to remove the grants from the identity.

Exit codes: 0 clean; 1 any row refused, changed or failed, or an id not found; 2 rows still
rehydrating. Each row logs `[restore] <mode> key=<key> docs=<ids> outcome=<o> reason=<r>`, then a
summary line.

Nothing is deleted. The tool never deletes from the bucket or the archive. Both buckets have
versioning enabled and expire older versions after 60 days (bucket lifecycle setting, read
2026-10-05), so a replaced file stays recoverable from the bucket for 60 days. The rehydrated copies
in `restore` are removed by the lifecycle rule 30 days after creation.

## Limits of the revert tool

- Rehydration takes up to 15 hours at standard priority. The tool does not offer high priority; its
  price was not checked.
- It refuses a row whose object is missing from the bucket, and a row whose record has an in-flight
  title.
- The `restored` status offers the file for titling again if the document is eligible.
- No identity holds the Azure Storage roles and the Cosmos access by default; the owner grants them.

Cost: about $0.001 for a 3 MB file. A full restore of 1 TB is about $22.50 for the read-back and
about $82 in operations, plus Cool storage while the copies are held. Egress back to the object store
is not priced.

## Restore drill

The drill proves that archived content comes back intact. It copies a random sample of backup blobs
into `restore`, waits for rehydration, compares each file's sha256 with its metadata, and deletes
the copies. Use 20 blobs on test and 10 on prod. It runs as the writer identity (grant steps are in
[[Document-Backup]]), in two phases up to 15 hours apart, so the grant must stay on until the check
has run: the check reads and deletes in `restore`.

1. Start. Writes the list to `--drill-list` (live only) and starts the copies. This is the command
   the test run used:

   ```
   node src/scripts/backup-originals.js drill --account $ACCT --drill-list /home/demi/backup-run/drill.jsonl --sample 20 --live
   ```

2. Check, after rehydration ends. With `--live` it deletes each copy that matches. Exit 0 means all
   matched, 2 means some are still rehydrating (rerun later), 1 means a mismatch or a failed copy.
   Not yet run as written to a pass:

   ```
   node src/scripts/backup-originals.js drill --account $ACCT --drill-list /home/demi/backup-run/drill.jsonl --check --live
   ```

Copies left in `restore` are deleted by the lifecycle rule 30 days after creation.
