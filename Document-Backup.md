# Document backup

An Azure Blob Storage archive holds a copy of every stored document original. It exists so a
document can be put back if a job overwrites the original in the object store. This page covers the
account, who can touch it, how to take a backup, how to check one document, how to revert documents
from it, and the restore drill.

Scripts are in `src/scripts/`: `backup-originals.js` (backup and drill) and `restore-originals.js`
(revert). Infrastructure is `azure/modules/document-backup.bicep` with one param file per
environment. The PDF title job refuses to write a document unless `src/helpers/backup-check.js`
finds a matching backup blob.

## Status

Measured 2026-10-05, test only.

| Step | State |
|---|---|
| Account deployed on test (`c4b0a8-test-rg`) | Done, nine setting checks pass |
| Copy and verify of a 255-object sample on test | Passed, 0 gaps |
| Copy rerun skips existing blobs | Passed |
| Restore drill read-back check | Not run. The 20 drill copies were started and are still rehydrating |
| Full copy of the test bucket | Not run |
| Revert tool writing back to the object store | Not run. Unit tests use fakes only |
| Anything on prod | Nothing deployed |

## What is backed up and where

One storage account per environment, named `eaglebak<env><suffix>`. Test is
`eaglebaktestvymaysch2agd`. The account is StorageV2, geo-redundant (Standard_GRS), Canada Central,
with no public network access, a private endpoint, shared keys off and TLS 1.2. A `CanNotDelete`
lock named `eagle-backup-nodelete` is on the account. Blob and container soft delete keep deleted
items 30 days. Blob versioning is off.

| Container | Holds | Tier | Retention |
|---|---|---|---|
| `originals` | One blob per object, named by its `s3Key` | Archive | 730 days prod, 30 days test, unlocked |
| `manifests` | `<env>/<runId>/objects.jsonl.gz` and `summary.json` from each `verify` run | Cool | Same as `originals` |
| `restore` | Rehydrated copies for the drill and for reverts | Cool | None. A lifecycle rule deletes blobs 30 days after creation |

The retention policy blocks deleting or overwriting a blob in `originals` until it expires. It is
left unlocked on purpose: a locked policy cannot be shortened, so a document that must be destroyed
could not be. Extend the policy before it expires if the originals are still needed.

Each backup blob carries these metadata keys: `sourcebucket`, `sourceetag`, `md5`, `sha256`, `size`,
`documentids` (cut short; the manifest has the full list) and `copiedat`.

Left out: every key under `DO_NOT_DELETE_restic_backup/`. That prefix is a separate backup
repository in the bucket, not a document store. The owner decided on 2026-10-05 to leave it out. It
is excluded with `--exclude-prefix DO_NOT_DELETE_restic_backup/` on `copy` and `verify`.

## Who can write and read

| Identity | Access | When |
|---|---|---|
| `eagle-backup-writer-<env>` | Storage Blob Data Contributor on `originals`, `manifests` and `restore` | Only during a run. Removed after it |
| `demi-identity-<env>` (API) | Storage Blob Data Reader on `originals` | Always. Used to read blob properties for the title job's check. An archived blob's content cannot be read |
| Anyone doing a revert | Data Reader on `originals` and `manifests`, Data Contributor on `restore` | Granted by the owner for the incident |

No person holds standing access. Reads, writes and deletes go to the audit workspace
`demi-audit-<env>`. An activity-log alert, `eagle-backup-changes-<env>`, sends every finished
control-plane change on the account (settings, role assignments, retention policy, lock removal) to
the action group `demi-alerts-<env>`. A subscription owner can still turn shared keys on or grant
themselves a role. The alert reports it; nothing blocks it.

Never change a backup blob's tier in place. That would make the content readable to the API reader.

## Run a backup

A run copies every object in the bucket to `originals`, then proves the copy is complete. It runs on
the devbox `demi-devbox-<env>`, which reaches the object store, Cosmos and the private endpoint.
Every script is a dry run unless given `--live`.

Subscriptions and resource groups are in the header of each param file. Test is subscription
`7897ceb1-9a86-4639-87d7-7f9ff67142b3`, group `c4b0a8-test-rg`. Prod is subscription
`be5924ac-1083-4a1b-be92-7b444882cfd9`, group `rg-demi-prod`. A prod deploy is done by the owner from
a tag checkout.

Before the run, put the object-store settings in an env file on the devbox, for example
`/home/demi/backup-run/env.sh`. It exports `MINIO_HOST`, `MINIO_PORT`, `MINIO_USE_SSL` and
`MINIO_BUCKET_NAME` (the values are in the app settings of `demi-api-fc-<env>`), and sets
`MINIO_ACCESS_KEY` and `MINIO_SECRET_KEY` by reading the Key Vault `demi-kv-<env>` secrets
`minio-access-key` and `minio-secret-key` when it runs. It holds no secret value. Define `ACCT` as the
account name and `WRITER_CLIENT_ID` as the writer identity's client id.

1. Turn the writer grant on. Deploy the module with `grantWriter=true`:

   ```
   az deployment group create -n eagle-document-backup-<env> -g <rg> \
     -f azure/modules/document-backup.bicep -p azure/document-backup.<env>.bicepparam -p grantWriter=true
   ```

   Save the outputs from `az deployment group show -n eagle-document-backup-<env> -g <rg> --query properties.outputs`:
   `writerIdentityId`, `writerClientId`, `writerPrincipalId` and the three `writerGrantIds`. A later
   deploy empties `writerGrantIds`, and step 7 needs them.

2. Attach the writer identity to the devbox. `az vm identity assign` fails when the VM carries a
   landing-zone identity from another subscription, because it resends the whole identity list. Send
   only the writer identity with an ARM PATCH. Start the VM first if it is stopped (`az vm start`).

   ```
   az rest --method patch \
     --url https://management.azure.com/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.Compute/virtualMachines/demi-devbox-<env>?api-version=2024-07-01 \
     --body '{"identity":{"type":"SystemAssigned, UserAssigned","userAssignedIdentities":{"<writerIdentityId>":{}}}}'
   ```

3. List the bucket and export the Cosmos rows. `export-rows` reads Cosmos as the API identity, not
   as the writer. The bucket is `zdspnb` on test and `ozwdez` on prod.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && git pull --ff-only && . /home/demi/backup-run/env.sh && node src/scripts/backup-originals.js list-bucket --bucket <bucket> --out /home/demi/backup-run/bucket.jsonl'
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && . /home/demi/backup-run/env.sh && node src/scripts/backup-originals.js export-rows --out /home/demi/backup-run/rows.jsonl'
   ```

   The list keeps every key. Pass `--exclude-prefix` to the next two commands, not to `list-bucket`,
   so `summary.json` records the excluded totals.

4. Copy. Run it as the writer identity: set `AZURE_CLIENT_ID=$WRITER_CLIENT_ID`. Run it once without
   `--live` and read `planned` and `failed`. Then add `--live`. A full copy outlasts one
   run-command call, so start it detached and write to a log.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && . /home/demi/backup-run/env.sh && export AZURE_CLIENT_ID=$WRITER_CLIENT_ID && nohup node src/scripts/backup-originals.js copy --bucket <bucket> --account $ACCT --bucket-list /home/demi/backup-run/bucket.jsonl --rows /home/demi/backup-run/rows.jsonl --missing-out /home/demi/backup-run/missing.txt --exclude-prefix DO_NOT_DELETE_restic_backup/ --live > /home/demi/backup-run/full-copy.log 2>&1 &'
   ```

   Follow the log with `tail -n 2 /home/demi/backup-run/full-copy.log`. The summary line has
   `total`, `copied`, `present`, `missingInSource`, `mismatch` and `failed`. `missingInSource` lists
   Cosmos keys with no object in the bucket (413 on test); they go to `--missing-out`. Rerun the
   same command to resume: names that already exist are skipped, so nothing is copied twice. Optional
   flags: `--concurrency N` (default 8), `--limit N`.

   Each object is hashed while it is read. The blob is committed only if its MD5 equals the source
   ETag and the size matches, and only if no blob of that name exists. An ETag with a `-N` suffix
   (multipart upload) is also checked by reading the source twice and comparing sha256.

5. Verify. Run as the writer, with `--live` so the manifest is written to `manifests`:

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && . /home/demi/backup-run/env.sh && export AZURE_CLIENT_ID=$WRITER_CLIENT_ID && node src/scripts/backup-originals.js verify --env <env> --account $ACCT --bucket-list /home/demi/backup-run/bucket.jsonl --rows /home/demi/backup-run/rows.jsonl --bucket-missing /home/demi/backup-run/missing.txt --exclude-prefix DO_NOT_DELETE_restic_backup/ --live'
   ```

   Exit 0 means no gaps: every bucket key has a blob of equal size and checksum, counts and byte
   totals match, every Cosmos key has a blob or is in the missing list, and every blob is in
   Archive with a sha256. Exit 1 means gaps; the log names them. The log line gives the `runId`.
   Without `--live` nothing is written to `manifests`.

6. Start the restore drill if one is wanted (see below). It needs the writer identity, so start it
   before step 7. Reading its result needs the identity again, up to 15 hours later.

7. Turn the grant off, in this order. Account locks block deleting role assignments, so the lock
   goes first.

   1. Detach the identity: the same ARM PATCH as step 2 with `null` in place of `{}`. Stop the VM if
      it was stopped before the run (`az vm deallocate`).
   2. Delete the lock:
      `az lock delete -n eagle-backup-nodelete --resource-name $ACCT --resource-type Microsoft.Storage/storageAccounts -g <rg>`
   3. Delete the grants: `az role assignment delete --ids <the three writerGrantIds>`
   4. Redeploy with `grantWriter=false`, the step 1 command with that value. This puts the lock back.

8. Check the writer holds nothing. `az role assignment list --assignee` needs a Graph token that the
   devbox login does not have, so ask ARM directly:

   ```
   az rest --method get --url "https://management.azure.com/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.Storage/storageAccounts/<account>/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&\$filter=principalId eq '<writerPrincipalId>'" --query "value[].id"
   ```

   The answer is an empty list. The same call with `demi-identity-<env>`'s principal id shows the
   one reader assignment on `originals`.

Blobs written by a run cannot be deleted until retention ends (about a month on test).

## Check that a document is backed up

Three ways, from least to most access.

1. Ask the revert tool. `plan` is read-only and needs the manifest (see "Revert" step 1). The row for
   the document says `unchanged` when the bucket object matches its backup, `restore` when it
   differs, and `refused` with reason `no-backup` when the manifest has no verified entry for its key:

   ```
   node src/scripts/restore-originals.js plan --id <docId> --manifest objects.jsonl.gz
   ```

2. Search the manifest. Each line of `objects.jsonl.gz` has the key, size, checksums, document ids,
   copy time and status. `status` must be `ok`.

   ```
   zcat objects.jsonl.gz | grep '<docId>' | head -n 5
   ```

3. Read the blob's properties. This needs Data Reader on `originals`. The blob name is the document's
   `s3Key`. A good backup shows tier Archive, a size equal to the document's file size, and the
   metadata keys listed above.

   ```
   az storage blob show --auth-mode login --account-name <account> -c originals -n <s3Key> \
     --query "{tier:properties.blobTier,size:properties.contentLength,md5:metadata.md5,sha256:metadata.sha256}"
   ```

The title job runs check 3 itself, through `assertBackedUp`. It refuses a document with 409
`no-backup` when the blob is missing or its size or checksum differs. It also refuses when
`BACKUP_ACCOUNT` is empty.

## Revert documents to the backup

The revert tool, `restore-originals.js`, copies the original from the archive back over the bucket
object and marks each document's `pdfTitle` record `restored`. A revert is in four steps and
nothing changes until the last. It is dry-run by default.

Before starting:

- Stop the title worker. The tool re-reads each document's lease before it writes and refuses a
  leased row, but a worker that leases between those checks can still race.
- Get the owner to grant Data Reader on `originals` and `manifests` and Data Contributor on
  `restore` to the identity you run as. The tool picks its identity from `AZURE_CLIENT_ID`. The same
  process also reads and writes Cosmos, so run it on the devbox with the environment's object-store
  settings from the backup env file.
- The tool needs `STORAGE_BACKEND=minio` and an empty `MINIO_KEY_PREFIX`, because blob names are the
  stored `s3Key`. It refuses to run otherwise.

Choose the documents with exactly one of `--id <docId>`, `--ids <file>` (one id per line),
`--project <projectId>` or `--all-changed` (every document, keeping rows that need work). The
examples use `--ids ids.txt`. Every mode also takes `--max N` and `--concurrency N` (default 8).

1. Download the manifest from the verify run and run `plan`. The path is
   `<env>/<runId>/objects.jsonl.gz`. The tool logs the manifest's sha256; compare it with the
   manifest line in `summary.json`.

   ```
   az storage blob download --auth-mode login --account-name <account> -c manifests -n <env>/<runId>/objects.jsonl.gz -f objects.jsonl.gz
   node src/scripts/restore-originals.js plan --all-changed --manifest objects.jsonl.gz --out ids.txt
   ```

   `plan` writes one line per row (a row is one bucket key and the selected documents that store
   it) with a decision. `--out` saves the ids of the rows that need work, so later steps act on the
   same set.

   | Decision | Meaning |
   |---|---|
   | `restore` | The bucket object differs from the backup, by size, MD5 or ETag |
   | `record-only` | The object already matches but a record still says titled. A rerun finishes a run that stopped after the write |
   | `unchanged` | Nothing to do |
   | `refused` | The row is not touched. Reasons include `no-backup`, `backup-not-verified:<status>`, `missing-in-bucket`, a lease or in-flight title, and `record-original-differs` |

2. Rehydrate. Archived blobs cannot be read. This copies each `restore` row into the `restore`
   container at Cool tier, standard priority. Run it once without `--live`, then with it:

   ```
   node src/scripts/restore-originals.js rehydrate --ids ids.txt --manifest objects.jsonl.gz --account <account> --live
   ```

   Rerunning is safe: pending and ready copies are skipped and failed ones start again.

3. Wait, then check. Standard rehydration takes up to 15 hours. `status` counts rows as `absent`,
   `pending`, `ready` and `failed`. It exits 2 while any row is not ready:

   ```
   node src/scripts/restore-originals.js status --ids ids.txt --manifest objects.jsonl.gz --account <account>
   ```

4. Apply. The dry run prints `would write N rows; rerun with --live --confirm N`. Run it, then
   repeat with `--live --confirm N`, using that N. A missing or different count writes nothing and
   exits 1.

   ```
   node src/scripts/restore-originals.js apply --ids ids.txt --manifest objects.jsonl.gz --account <account>
   node src/scripts/restore-originals.js apply --ids ids.txt --manifest objects.jsonl.gz --account <account> --live --confirm <N>
   ```

   Rows are written one at a time. For each row the tool:

   1. Downloads the rehydrated blob and checks its size, MD5 and sha256 against the manifest.
   2. Re-reads the documents and skips the row if one has been leased since the plan.
   3. Sends a signed PUT with `If-Match` set to the ETag seen at plan time and a `Content-MD5`
      header. If the object changed since the plan, the row is reported as `changed` and skipped.
   4. Reads the whole object back and checks size, MD5 and sha256. A mismatch is `failed:
      read-back-mismatch` and the record is left alone.
   5. Updates each stale record: `pdfTitle.status` is `restored`, `reason` is `archive-restore`,
      `title`, `titledLength` and `titledSha256` are null, and `at` is set. The original fields are
      kept.

Exit codes: 0 clean; 1 any row refused, changed or failed, or an id not found; 2 rows still
rehydrating. Each row logs `[restore] <mode> key=<key> docs=<ids> outcome=<o> reason=<r>`, then a
summary line.

Nothing is deleted. The tool never deletes from the bucket or the archive. The bucket keeps the
replaced file as an older version for 60 days, and the rehydrated copies in `restore` are removed by
the lifecycle rule after 30 days. Take the record `restored` status as "this is the original": the
title job offers the file for titling again only if the document is eligible, so keep the title
worker stopped until that is wanted.

Remove the grants from the identity when the revert is finished.

## Restore drill

The drill proves that archived content comes back intact. It copies a random sample of backup blobs
into `restore`, waits for rehydration, compares each file's sha256 with its metadata, and deletes
the copies. Use 20 blobs on test and 10 on prod. It runs as the writer identity, in two phases up to
15 hours apart.

1. Start. Writes the list to `--drill-list` (live only) and starts the copies:

   ```
   node src/scripts/backup-originals.js drill --account $ACCT --drill-list /home/demi/backup-run/drill.jsonl --sample 20 --live
   ```

2. Check, after rehydration ends. With `--live` it deletes each copy that matches. Exit 0 means all
   matched, 2 means some are still rehydrating (rerun later), 1 means a mismatch or a failed copy:

   ```
   node src/scripts/backup-originals.js drill --account $ACCT --drill-list /home/demi/backup-run/drill.jsonl --check --live
   ```

Copies left in `restore` are deleted by the lifecycle rule 30 days after creation.

## Costs

Estimates from the design, at about two write operations per object. Prices were not re-read from
the Azure price API after the design was written. Archive has a 180-day minimum storage charge.

| Data | Objects | Writes | Storage per month | 180-day minimum |
|---|---|---|---|---|
| 200 GB | 100,000 | $4.60 | $0.84 | $5.00 |
| 1 TB | 500,000 | $23 | $4.30 | $26 |

Prod holds 61,737 documents and 171.8 GB (measured 2026-10-05). The first year of Archive storage for
that is about USD 12.

Reverting costs about $0.001 for a 3 MB file. A full restore of 1 TB is about $22.50 for the
read-back and about $82 in operations, plus Cool storage while the copies are held. Egress back to
the object store is not priced.

## Known limits

- Rehydration takes up to 15 hours at standard priority. The tool does not use high priority; its
  price was not checked.
- Documents added after a backup have no backup blob. The title job refuses them. Rerun `copy` then
  `verify`: names that already exist are skipped.
- If an object changes after its backup, the title job's check fails with `md5-mismatch`. The backup
  blob cannot be overwritten.
- The revert tool refuses a row whose object is missing from the bucket, and a row whose record has
  an in-flight title.
- `If-Match` and `Content-MD5` on the signed PUT are assumed to be honoured by the object store.
  This has not been tested against it. If `If-Match` is ignored, the write is unconditional and only
  the plan checks and the lease re-check guard it.
- The `restored` status offers the file for titling again if the document is eligible.
- Blobs in `originals` and `manifests` cannot be deleted until retention ends. That includes the
  backup of a document that must be destroyed. Locking the retention policy would make this
  permanent for the policy's length, so it stays unlocked.
- The account lock also blocks deleting role assignments under the account. Remove it first.
- Every deploy of the devbox infrastructure drops a hand-attached writer identity.
- The writer grant must stay on while the drill check runs, because the check reads and deletes in
  `restore`.
- The prod devbox reaches the object store (an unsigned request answered HTTP 400, measured
  2026-10-05). Whether the prod credential can list `ozwdez` is not checked.

Related: [[Azure-Environments]] (cost), [[Operating-DEMI-in-Azure]] (deploy convention),
[[Bulk-Download-Operations]] (devbox `demi-run`).
