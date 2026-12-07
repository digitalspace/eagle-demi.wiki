# Document backup

An Azure Blob Storage archive holds a copy of every stored document original. It exists so a
document can be put back if a job overwrites the original in the object store.

A sweep in the API app keeps the archive current by copying each original it lacks. The sweep reads
whichever store is primary: NRS for `STORAGE_BACKEND=minio`, the documents account for `azure`. An operator run
copies the whole NRS bucket and proves the copy complete.

This page covers the account, who can touch it, the sweep, how to take a backup, and how to check one
document. Reverting and the restore drill are in [[Document-Backup-Restore]].

Scripts are in `src/scripts/`: `backup-originals.js` (backup, drill) and `restore-originals.js`
(revert). The sweep is `src/jobs/backup-sweep.js`, and it reuses the copy code of `backup-originals.js`.

Infrastructure is `azure/modules/document-backup.bicep`, one param file per environment.
The PDF title job refuses to write a document unless `src/helpers/backup-check.js` finds a matching
backup blob; the API's gate settings (`BACKUP_ACCOUNT`, `BACKUP_CONTAINER`) are on in test and prod.

The `copy` mode also loads the documents account, which is not the backup account. See "Bulk load into the documents account" in [[Operating-DEMI-in-Azure]].

## What is backed up and where

One storage account per environment, named `eaglebak<env><suffix>`. Test is
`eaglebaktestvymaysch2agd`; prod is `eaglebakproduvtikwlcqtpg`. The account is StorageV2,
geo-redundant (Standard_GRS), Canada Central, with no public network access, a private endpoint, shared keys off and TLS 1.2. A `CanNotDelete`
lock, `eagle-backup-nodelete`, is on the account. Soft delete for blobs and containers keeps
items 30 days. Azure blob versioning is off.

| Container | Holds | Tier | Retention |
|---|---|---|---|
| `originals` | One blob per object, named by `s3Key` | Archive | 730 days prod, 30 days test, unlocked |
| `manifests` | `<env>/<runId>/objects.jsonl.gz` and `summary.json` from each `verify` run | Cool | Same as `originals` |
| `restore` | Rehydrated copies for the drill and for reverts | Cool | None. A lifecycle rule deletes blobs 30 days after creation |

The retention policy blocks deleting or overwriting a blob in `originals` until it expires. It stays
unlocked on purpose: a locked policy cannot be shortened, so a document that must be destroyed could
not be. Extend the policy before it expires if the originals are still needed.

Each backup blob carries metadata keys `sourcebucket`, `sourceetag`, `md5`, `sha256`, `size`,
`documentids` (cut short; the manifest has the full list) and `copiedat`.
`sourcebucket` names the NRS bucket while `STORAGE_BACKEND=minio`, and the documents container
(`documents-<env>`) when it is `azure`.

Left out: every key under `DO_NOT_DELETE_restic_backup/`, a separate backup repository in the
bucket that is not a document store. Pass `--exclude-prefix DO_NOT_DELETE_restic_backup/` to `copy` and `verify`.

## Who can write and read

| Identity | Access | When |
|---|---|---|
| `eagle-backup-writer-<env>` | Storage Blob Data Contributor on `originals`, `manifests` and `restore` | Only during a run. Removed after it |
| `eagle-backup-sweep-<env>` | Storage Blob Data Contributor on `originals` only. A role-assignment condition denies blob delete | Always. Only the sweep timers in the API app use it |
| `demi-identity-<env>` (API) | Storage Blob Data Reader on `originals` | Always. Reads blob properties for the title job's check. Archived content cannot be read |
| Anyone doing a revert | Data Reader on `originals` and `manifests`, Data Contributor on `restore` | Granted by the owner per incident |

No person holds standing access. The sweep identity is not a person: it is attached to the API app, and
only the sweep code uses it.

Reads, writes and deletes go to the audit workspace
`demi-audit-<env>`. The activity-log alert `eagle-backup-changes-<env>` fires once for each
finished (Succeeded or Failed) Administrative operation on the account whose name is in an
allow-list, and sends it to the action group `demi-alerts-<env>`. The list covers:

- storage account write, delete and key regeneration
- blob service and container write and delete
- immutability policy write, delete, lock and extend
- legal hold set and clear
- lifecycle management policy write and delete
- private endpoint connection write and delete
- role assignment write and delete
- resource lock write and delete
- diagnostic setting write and delete

Azure Policy evaluations, Defender for Storage settings writes, Event Grid subscription writes and
the platform's private endpoint proxy validate action do not fire it. A Bicep deploy of the module
still sends several mails, one per resource it writes. A subscription owner can still turn shared
keys on or grant themselves a role; the alert reports it, nothing blocks it.

Never change a blob's tier in place: that makes it readable to the API reader.

## Sweep summary and alert

Each sweep run logs one summary line in the API app's logs:

```
[backup-sweep] pass=recent rows=1 keys=1 deferred=0 copied=1 present=0 held=0 missingInSource=0 mismatch=0 failed=0
```

`pass` is `recent` or `full`. `rows` and `keys` count the Cosmos rows read and the distinct stored
files they name. `deferred` counts files left for a later run because the run's time budget ended.
The other counters are the same as in the `copy` summary of an operator run, plus `held` (see Known limits).

The alert `demi-backup-sweep-<env>` fires when a summary line has `failed` above 0. It also fires when no
summary line arrives for 3 hours while the sweep schedule is set. It sends mail through the action group
`demi-alerts-<env>`.

## Deploy the sweep

1. Deploy `document-backup.bicep` by hand, as in step 1 of Run a backup. The param files set
   `grantSweepWriter=true`, so this creates `eagle-backup-sweep-<env>` and its grant on `originals`.
2. Deploy `main.bicep` with `backupSweepSchedule` and `backupSweepFullSchedule` set. It looks up the
   identity by name, so the deploy fails if step 1 has not run.

Setting `grantSweepWriter` back to `false` does not remove the grant.

## Run a backup

A run copies every object in the bucket to `originals`, then proves the copy is complete. It runs on
the devbox `demi-devbox-<env>`.
Every script is a dry run unless given `--live`.

The landing-zone policy adds the private DNS record (10.46.50.41 on prod) some minutes after the
endpoint exists. Until then the devbox resolves the public IP and every blob call fails with
`403 AuthorizationFailure`. Check `getent hosts <account>.blob.core.windows.net` before the dry run.
Run-command on the devbox returns a stale instance view when a run-command name is reused; use a new
name per run.

Subscriptions and groups are in each param file's header. Test is subscription
`7897ceb1-9a86-4639-87d7-7f9ff67142b3`, group `c4b0a8-test-rg`. Prod is subscription
`be5924ac-1083-4a1b-be92-7b444882cfd9`, group `rg-demi-prod`. The owner deploys prod from a tag
checkout.

Before the run, put the object-store settings in an env file on the devbox, such as
`/home/demi/backup-run/env.sh`. It exports `MINIO_HOST`, `MINIO_PORT`, `MINIO_USE_SSL` and
`MINIO_BUCKET_NAME` (values are in the app settings of `demi-api-fc-<env>`), and sets
`MINIO_ACCESS_KEY` and `MINIO_SECRET_KEY` by reading the Key Vault `demi-kv-<env>` secrets
`minio-access-key` and `minio-secret-key` when it runs, as `demi-identity-<env>`. It holds no secret
value. Define `ACCT` as the account name and `WRITER_CLIENT_ID` as the writer identity's client id.

1. Turn the writer grant on. Deploy the module with `grantWriter=true`:

   ```
   az deployment group create -n eagle-document-backup-<env> -g <rg> \
     -f azure/modules/document-backup.bicep -p azure/document-backup.<env>.bicepparam -p grantWriter=true
   ```

   Save the outputs (`az deployment group show ... --query properties.outputs`):
   `writerIdentityId`, `writerClientId`, `writerPrincipalId` and the three `writerGrantIds`. A later
   deploy empties `writerGrantIds`, and step 7 needs them.

2. Attach the writer identity to the devbox. `az vm identity assign` fails when the VM carries a
   landing-zone identity from another subscription. Send only the writer identity with an ARM PATCH.
   Start a stopped VM first (`az vm start`).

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

   The list keeps every key. Pass `--exclude-prefix` to `copy` and `verify`, not `list-bucket`, so
   `summary.json` records the excluded totals.

4. Copy, as the writer identity (`AZURE_CLIENT_ID=$WRITER_CLIENT_ID`). Run it once without `--live`
   and read `planned` and `failed`, then add `--live`. A full copy outlasts one run-command call, so
   start it detached and write to a log.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && . /home/demi/backup-run/env.sh && export AZURE_CLIENT_ID=$WRITER_CLIENT_ID && setsid nohup node src/scripts/backup-originals.js copy --bucket <bucket> --account $ACCT --bucket-list /home/demi/backup-run/bucket.jsonl --rows /home/demi/backup-run/rows.jsonl --missing-out /home/demi/backup-run/missing.txt --exclude-prefix DO_NOT_DELETE_restic_backup/ --live > /home/demi/backup-run/full-copy.log 2>&1 &'
   ```

   Follow the log with `tail -n 2 /home/demi/backup-run/full-copy.log`. The summary line has
   `total`, `copied`, `present`, `missingInSource`, `mismatch` and `failed`. `missingInSource` counts
   Cosmos keys with no object in the bucket; they go to `--missing-out`. Rerun to resume, because
   existing names are skipped.

   Flags: `--concurrency N` (default 8), `--limit N`, `--tier <Hot|Cool|Cold|Archive>` (default
   `Archive`), `--sync-state <container>`.

   `--tier` sets the access tier of each blob `copy` writes. A value outside the list stops the run.

   `--sync-state` names the container that holds the store sync records. For each copied blob,
   `copy` writes a record there and no metadata on the blob. With `--live`, the run stops if that
   container does not exist.

   `verify` reports a blob outside Archive as `not-archive`. It reports a blob without metadata as
   `no-sha256`, `content-md5` and `md5-mismatch`. Leave both flags off for a run that `verify` must
   pass.

   Each object is hashed while read. The blob is committed only if its MD5 equals the source ETag,
   the size matches and no blob of that name exists. An ETag with a `-N` suffix (multipart upload) is
   also checked by reading the source twice and comparing sha256.

5. Verify. Run as the writer, with `--live` so the manifest is written to `manifests`.

   ```
   sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && . /home/demi/backup-run/env.sh && export AZURE_CLIENT_ID=$WRITER_CLIENT_ID && node src/scripts/backup-originals.js verify --env <env> --account $ACCT --bucket-list /home/demi/backup-run/bucket.jsonl --rows /home/demi/backup-run/rows.jsonl --bucket-missing /home/demi/backup-run/missing.txt --exclude-prefix DO_NOT_DELETE_restic_backup/ --live'
   ```

   Exit 0 means no gaps: every bucket key has a blob of equal size and checksum, totals match, every
   Cosmos key has a blob or is in the missing list, and every blob is in Archive with a sha256. Exit 1
   means gaps, named in the log with the `runId`. Without `--live` nothing reaches
   `manifests`.

   Exit 1 is expected once the title job has run. A titled document's bucket object differs from its
   backup blob, so `verify` reports `size-mismatch` and `md5-mismatch` for its key. It also reports
   the keyless `bytes` gap when the titled files change the byte total.

   The keyless `count` gap appears only when the bucket and `originals` hold different numbers of
   objects.

   The log prints only the first 20 gap keys. The full list is `gapKeys` in
   `<env>/<runId>/summary.json` in `manifests`, one `key: reason` string per keyed gap. The API
   identity has no role on `manifests`, so read the file as the writer, before step 7.

   Reconcile every gap key against its Cosmos row ([[PDF-Titles]]). A title explains the key only
   when `pdfTitle.status` is `titled` and `pdfTitle.sourceKey` equals `s3Key`. Then the backup blob's
   size equals `pdfTitle.originalLength` and the bucket object's size equals `pdfTitle.titledLength`.

   `export-rows` writes only `id`, `s3Key`, `fileSize` and `read`, so `rows.jsonl` has no `pdfTitle`;
   read `id`, `s3Key` and `pdfTitle` from Cosmos.

   A gap key on a row that is not `titled` has no explanation: the title job expects the stored file
   to equal the original, so the sizes should match. Stop and ask the owner. When every gap key is
   titled, the `bytes` gap equals the sum of (bucket size minus blob size) over those keys.

6. Start the restore drill if one is wanted ([[Document-Backup-Restore]]). It needs the writer
   identity, so start it before step 7. Reading its result needs it up to 15 hours later.

7. Turn the grant off, in this order. Account locks block deleting role assignments, so the lock
   goes first.

   1. Detach the identity: the step 2 ARM PATCH with `null` in place of `{}`. Deallocate the VM if
      it was stopped before the run (`az vm deallocate`).
   2. Delete the lock:
      `az lock delete -n eagle-backup-nodelete -g <rg> --resource-name $ACCT --resource-type Microsoft.Storage/storageAccounts`
   3. Delete the grants: `az role assignment delete --ids <the three writerGrantIds>`
   4. Redeploy with `grantWriter=false`, the step 1 command with that value. This puts the lock back.

   Deleting the lock needs a person with the owner role. Automation's CLI was refused on test, so
   the owner runs sub-step 2 and automation does the rest.

8. Check the writer holds nothing. `az role assignment list --assignee` needs a Graph token that the
   devbox login lacks, so ask ARM with a `principalId` filter:

   ```
   az rest --method get --url "https://management.azure.com/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.Storage/storageAccounts/<account>/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&\$filter=principalId eq '<writerPrincipalId>'" --query "value[].id"
   ```

   The answer is an empty list. With `demi-identity-<env>`'s principal id it shows the one reader
   assignment on `originals`.

Blobs written by a run cannot be deleted until retention ends.

## Check that a document is backed up

Three ways, from least to most access.

1. Ask the revert tool. `plan` is read-only and needs the manifest ([[Document-Backup-Restore]]
   step 1). The document's row says `unchanged` when the bucket object
   matches its backup, `restore` when it differs, and `refused` with reason `no-backup` when the
   manifest has no verified entry for its key:

   ```
   node src/scripts/restore-originals.js plan --id <docId> --manifest objects.jsonl.gz
   ```

2. Search the manifest. Each line of `objects.jsonl.gz` has key, size, checksums, document ids, copy
   time and status, which must be `ok`.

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
`no-backup` when the blob is missing, or `BACKUP_ACCOUNT` is empty. A size mismatch gives
`size-mismatch`, a checksum mismatch `md5-mismatch`, and a blob outside the Archive tier `not-archive`.

## Replace a stale backup blob

A backup blob is stale when the bucket object still has its original bytes but the blob holds other
bytes. To replace one, delete it, then run `copy` again.

**Never delete a blob whose size equals the Cosmos `fileSize`.** That blob is the original. The
bucket object is larger because a job changed it after the backup.

1. Classify each gap key by three sizes: the bucket object (`bucket.jsonl`), the Cosmos `fileSize`
   (`rows.jsonl`) and the blob (`az storage blob show`, as in check 3 above).

   | Bucket size | Blob size | Meaning | Action |
   |---|---|---|---|
   | Differs from `fileSize` | Equals `fileSize` | The blob is the original; the object changed | Keep the blob |
   | Equals `fileSize` | Differs | The blob is stale | Replace it |
   | Any other mix, or no `fileSize` | Any | Cause unknown | Stop and ask |

2. For a stale blob, check that its retention has ended. A blob under retention cannot be deleted.
3. Save the blob's properties and metadata with `az storage blob show`. Soft delete keeps the blob
   30 days, and the saved properties show what it held.
4. Get the owner's approval to delete. The owner names the keys.
5. Delete the blob as the writer identity (Run a backup, steps 1 and 2 grant it):

   ```
   az storage blob delete --auth-mode login --account-name <account> -c originals -n <s3Key>
   ```

6. Run `copy` with `--live`, then `verify` (Run a backup, steps 4 and 5). `copy` skips names that
   have a blob, so only the deleted keys are copied.
7. Turn the grant off (Run a backup, step 7).

## Costs

Archive has a 180-day minimum storage charge. A year of the prod archive (68,168 objects, 204.6 GB,
measured 2026-10-07) costs about USD 14. Estate cost is in [[Azure-Environments]]; revert
costs are in [[Document-Backup-Restore]].

Defender for Storage is off on each backup account, as `document-backup.bicep` sets, although the subscription plan has malware scanning on. Each account also has a `StorageAntimalwareSubscription` Event Grid system topic outside Bicep, likely left from account creation.

## Known limits

- The sweep has two timers in the API app. A recent pass runs every 5 minutes over rows changed in
  the last 2 hours. A full pass runs daily at 03:30 over every row and compares a name listing of
  `originals`.
- Until a pass copies it, a new document has no backup blob and the title job refuses it with
  `no-backup`. The job offers that row again after 1 hour ([[PDF-Titles]]).
- The sweep refuses to run on `minio` with a non-empty `MINIO_KEY_PREFIX`, because blob names are
  the stored `s3Key`. `azure` has no prefix.
- The sweep reads rows with system access, which never includes sealed documents. The sweep does not
  back them up. The operator copy covers them, because it works from the bucket listing.
- The sweep never copies a row whose title is `titled`, `needs-review` or in flight for its current
  file, because the stored file may differ from the original. It counts the file as `held` and logs
  an error. `held` should stay 0.
- After retention ends (730 days prod, 30 days test), nothing but the copy code stops the sweep
  identity from overwriting an archive blob. The copy sets `ifNoneMatch '*'`. A role-assignment
  condition cannot block an overwrite, because no attribute says whether the blob exists.
- If an object changes after its backup, the title job's check fails, and it tests size first. A
  changed size gives `size-mismatch`, and the row is refused and offered again after 24 hours
  ([[PDF-Titles]]). Only a same-size change gives `md5-mismatch`, which sets the row to
  `needs-review`; the backup blob cannot be overwritten.
- Blobs in `originals` and `manifests` cannot be deleted until retention ends, including the backup
  of a document that must be destroyed. The policy stays unlocked for that reason.
- Every devbox infrastructure deploy drops a hand-attached writer identity, so no infrastructure
  deploy may run during an operator run.

Related: [[Azure-Environments]] (cost), [[Operating-DEMI-in-Azure]] (deploy),
[[Bulk-Download-Operations]] (`demi-run`).
