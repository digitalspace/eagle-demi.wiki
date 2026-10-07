# Document backup

An Azure Blob Storage archive holds a copy of every stored document original. It exists so a
document can be put back if a job overwrites the original in the object store. This page covers the
account, who can touch it, how to take a backup, and how to check one document. Reverting documents
and the restore drill are in [[Document-Backup-Restore]].

Scripts are in `src/scripts/`: `backup-originals.js` (backup and drill) and `restore-originals.js`
(revert). Infrastructure is `azure/modules/document-backup.bicep` with one param file per
environment. The PDF title job refuses to write a document unless `src/helpers/backup-check.js`
finds a matching backup blob.

## Status

Measured 2026-10-06 and 2026-10-07, test only.

| Step | State |
|---|---|
| Account deployed on test (`c4b0a8-test-rg`) | Done, nine setting checks pass |
| Copy and verify of a 255-object sample on test | Passed 2026-10-05, 0 gaps |
| Copy rerun skips existing blobs | Passed |
| Restore drill read-back check | Passed 2026-10-06, 20 of 20 matched |
| Full copy of the test bucket | Passed 2026-10-06: 69,153 objects, 207.0 GB, 0 failed, verify 0 gaps |
| Revert tool reads (`plan`, `status`, dry runs) | Ran 2026-10-06; needs two identities, see [[Document-Backup-Restore]] |
| Revert tool writing back to the object store | Not run. Unit tests use fakes only |
| Grant removal (step 7 under Run a backup) | Run on test 2026-10-07 in the order identity detach, lock, role assignments, `grantWriter=false`. Afterwards the writer held none of its three assignments, the lock was back as `CanNotDelete`, and the devbox carried no writer identity |
| Anything on prod | Nothing deployed |

## What is backed up and where

One storage account per environment, named `eaglebak<env><suffix>`. Test is
`eaglebaktestvymaysch2agd`. The account is StorageV2, geo-redundant (Standard_GRS), Canada Central,
with no public network access, a private endpoint, shared keys off and TLS 1.2. A `CanNotDelete`
lock named `eagle-backup-nodelete` is on the account. Blob and container soft delete keep deleted
items 30 days. Azure blob versioning is off.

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
`minio-access-key` and `minio-secret-key` when it runs, as `demi-identity-<env>`. It holds no secret
value. Define `ACCT` as the account name and `WRITER_CLIENT_ID` as the writer identity's client id.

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
   run-command call, so start it detached and write to a log. Run as written on test 2026-10-06
   in 93 minutes at about 37 MB/s: `total=69566 present=255
   copied=68898 bytes=204986000381 missingInSource=413 mismatch=0 failed=0`, and 28,393 objects
   (131.0 GB) excluded. The dry run took 52 seconds.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && . /home/demi/backup-run/env.sh && export AZURE_CLIENT_ID=$WRITER_CLIENT_ID && setsid nohup node src/scripts/backup-originals.js copy --bucket <bucket> --account $ACCT --bucket-list /home/demi/backup-run/bucket.jsonl --rows /home/demi/backup-run/rows.jsonl --missing-out /home/demi/backup-run/missing.txt --exclude-prefix DO_NOT_DELETE_restic_backup/ --live > /home/demi/backup-run/full-copy.log 2>&1 &'
   ```

   Follow the log with `tail -n 2 /home/demi/backup-run/full-copy.log`. The summary line has
   `total`, `copied`, `present`, `missingInSource`, `mismatch` and `failed`. `missingInSource` lists
   Cosmos keys with no object in the bucket (413 on test); they go to `--missing-out`. Rerun the
   same command to resume: names that already exist are skipped, so nothing is copied twice. Optional
   flags: `--concurrency N` (default 8), `--limit N`.

   Each object is hashed while it is read. The blob is committed only if its MD5 equals the source
   ETag and the size matches, and only if no blob of that name exists. An ETag with a `-N` suffix
   (multipart upload) is also checked by reading the source twice and comparing sha256.

5. Verify. Run as the writer, with `--live` so the manifest is written to `manifests`. Run as
   written on test 2026-10-06 in 33 seconds: exit 0, `bucket=69153/207039917276
   blobs=69153/207039917276 cosmosKeys=61684 cosmosBacked=61271 missingInSource=413 gaps=0`, manifest
   `test/2026-10-06T22-39-24-502Z/objects.jsonl.gz`.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && . /home/demi/backup-run/env.sh && export AZURE_CLIENT_ID=$WRITER_CLIENT_ID && node src/scripts/backup-originals.js verify --env <env> --account $ACCT --bucket-list /home/demi/backup-run/bucket.jsonl --rows /home/demi/backup-run/rows.jsonl --bucket-missing /home/demi/backup-run/missing.txt --exclude-prefix DO_NOT_DELETE_restic_backup/ --live'
   ```

   Exit 0 means no gaps: every bucket key has a blob of equal size and checksum, counts and byte
   totals match, every Cosmos key has a blob or is in the missing list, and every blob is in
   Archive with a sha256. Exit 1 means gaps; the log names them. The log line gives the `runId`.
   Without `--live` nothing is written to `manifests`.

6. Start the restore drill if one is wanted ([[Document-Backup-Restore]]). It needs the writer
   identity, so start it before step 7. Reading its result needs the identity again, up to 15 hours
   later.

7. Turn the grant off, in this order. Account locks block deleting role assignments, so the lock
   goes first.

   1. Detach the identity: the same ARM PATCH as step 2 with `null` in place of `{}`. Stop the VM if
      it was stopped before the run (`az vm deallocate`).
   2. Delete the lock:
      `az lock delete -n eagle-backup-nodelete -g <rg> --resource-name $ACCT --resource-type Microsoft.Storage/storageAccounts`
   3. Delete the grants: `az role assignment delete --ids <the three writerGrantIds>`
   4. Redeploy with `grantWriter=false`, the step 1 command with that value. This puts the lock back.

   Run on test 2026-10-07 in this order. Afterwards the role assignment list held none of the
   writer's three assignments, the lock was back as `CanNotDelete`, and the devbox carried no writer
   identity. Deleting the lock needs a person with the owner role. The CLI run under automation was
   refused, so the owner runs the lock delete line (sub-step 2) and automation does the rest.

8. Check the writer holds nothing. `az role assignment list --assignee` needs a Graph token that the
   devbox login does not have, so ask ARM directly with a `principalId` filter. Run on test
   2026-10-06 from a workstation login; it lists the assignment names while the grant is on:

   ```
   az rest --method get --url "https://management.azure.com/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.Storage/storageAccounts/<account>/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&\$filter=principalId eq '<writerPrincipalId>'" --query "value[].id"
   ```

   The answer is an empty list. The same call with `demi-identity-<env>`'s principal id shows the
   one reader assignment on `originals`.

Blobs written by a run cannot be deleted until retention ends (about a month on test).

## Check that a document is backed up

Three ways, from least to most access. Way 1 ran on test 2026-10-06 as `demi-identity-test` and
answered `unchanged`; ways 2 and 3 are not yet run as written.

1. Ask the revert tool. `plan` is read-only and needs the manifest (step 1 in
   [[Document-Backup-Restore]]). The row for the document says `unchanged` when the bucket object
   matches its backup, `restore` when it differs, and `refused` with reason `no-backup` when the
   manifest has no verified entry for its key:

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

## Costs

Estimates from the design, at about two write operations per object. Prices were not re-read from
the Azure price API after the design was written. Archive has a 180-day minimum storage charge.
Reverting is priced in [[Document-Backup-Restore]].

| Data | Objects | Writes | Storage per month | 180-day minimum |
|---|---|---|---|---|
| 200 GB | 100,000 | $4.60 | $0.84 | $5.00 |
| 1 TB | 500,000 | $23 | $4.30 | $26 |

Prod holds 61,737 documents and 171.8 GB (measured 2026-10-05). The first year of Archive storage for
that is about USD 12.

## Known limits

- Documents added after a backup have no backup blob. The title job refuses them. Rerun `copy` then
  `verify`: names that already exist are skipped.
- If an object changes after its backup, the title job's check fails with `md5-mismatch`. The backup
  blob cannot be overwritten.
- Blobs in `originals` and `manifests` cannot be deleted until retention ends. That includes the
  backup of a document that must be destroyed. Locking the retention policy would make this
  permanent for the policy's length, so it stays unlocked.
- The account lock also blocks deleting role assignments under the account. Remove it first.
- Every deploy of the devbox infrastructure drops a hand-attached writer identity.
- The prod devbox reaches the object store (an unsigned request answered HTTP 400, measured
  2026-10-05). Whether the prod credential can list `ozwdez` is not checked.

Related: [[Azure-Environments]] (cost), [[Operating-DEMI-in-Azure]] (deploy convention),
[[Bulk-Download-Operations]] (devbox `demi-run`).
