# Document Intake

The intake pipeline takes a document from a browser, scans it for malware and releases it to
storage. The decision is in [[ADR-015-Malware-Scanning-on-Intake]]; the code is in `eagle-demi`.

## Flow

1. The client calls `POST /intake/uploads` (see Start an upload). The call creates a `documents`
   row with `scanStatus: 'pending'` and `read: []`.
2. The response carries `documentId`, `uploadUrl` and `expiresAt`. The link is a user-delegation
   SAS for `incoming/<documentId>` and lasts 15 minutes. The client PUTs the file to it.
3. Defender for Storage scans the blob on upload. It writes the blob index tags
   `Malware Scanning scan result` and `Malware Scanning scan time UTC`.
4. The timer `intakeScanSweep` in `demi-api-fc-<env>` runs every 5 minutes. It reads the tags of
   each `pending` row's blob with `demi-intake-<env>`.
5. The sweep applies the result (table under Scan results).

## Start an upload

`POST /intake/uploads` needs a write role (`sysadmin`, `staff`, `demi-admin` or
`demi-service-write`). A read-only credential gets 403. The body takes only these keys; any other key
answers 400.

| Key | Meaning |
|---|---|
| `projectId` | Required. The parent: a project id or a notification id. 404 when the caller cannot see it. |
| `fileName` | Required, at most 255 characters. Its extension becomes `fileExt` when it is 1 to 8 lowercase letters or digits, else `fileExt` is empty. |
| `fileSize` | Bytes, 0 to 2147483648. For `fields.documentSource` `UPDATE` the most is 10 MiB. |
| `requestedRead` | The `read` list the row takes on release, capped at the parent's. Level 1 when absent. 400 when it seals (level 0) or publishes (level 4). |
| `publishOnRelease` | `true` publishes on release when the parent is public. 403 when the caller could not read the document at `requestedRead`. |
| `fields` | Document metadata: `documentFileName`, `displayName`, `documentSource` (`PROJECT`, `PROJECT-NOTIFICATION`, `COMMENT`, `UPDATE`), `milestoneId`, `typeId`, `documentAuthorTypeId`, `projectPhaseId`, `dateUploaded`, `datePosted`, `description`, `legislation`, `documentAuthor`. Another key, or a key the caller may not write, answers 400. |

## Resources

| Resource | Name | Notes |
|---|---|---|
| Storage account | `demiin<env><hash>` | Defined in `azure/modules/document-intake.bicep`. Shared keys off. Public blob endpoint on, because the browser uploads to it. Private endpoint for the API app. Blob soft delete on. |
| Containers | `incoming`, `quarantine`, `deadletter` | Uploads land in `incoming`. Rejected files are copied to `quarantine`. Defender skips `quarantine` and `deadletter`. |
| Identity | `demi-identity-<env>` | The API identity, limited by the access rule below. |
| Identity | `demi-intake-<env>` | Second identity on the API app. Reads blob tags in the sweep and writes the quarantine copy. It cannot write a tag. |
| Alerts | `demi-intake-scan-cap-75-<env>`, `demi-intake-scan-cap-100-<env>`, `demi-intake-sweep-silent-<env>` | Notify `demi-alerts-<env>`. See Scan cap. |

## Defender settings

Set on the intake account by `Microsoft.Security/defenderForStorageSettings`.

| Property | Value |
|---|---|
| `isEnabled` | true |
| `overrideSubscriptionLevelSettings` | true |
| `malwareScanning.onUpload.isEnabled` | true |
| `malwareScanning.onUpload.capGBPerMonth` | `intakeCapGBPerMonth`: 5 on test, 25 on prod |
| `filters.excludeBlobsWithPrefix` | `quarantine`, `deadletter` |
| `filters.excludeBlobsLargerThan` | 2147483648 bytes (2 GiB) |
| `malwareScanning.blobScanResultsOptions` | `blobIndexTags` |
| `sensitiveDataDiscovery.isEnabled` | false |

Defender does not scan a file over 2 GiB. The sweep rejects it as `too-large` the first time it sees
the blob, without waiting for a tag. Every other DEMI storage account has Defender off
([[Azure-Environments]]).

## Scan results

The sweep matches the value of the `Malware Scanning scan result` tag, and matches its key without
regard to case. Only the exact value `No threats found` is clean. Other values match by prefix.

| Tag value | Row `scanStatus` | `scanRejectReason` | File |
|---|---|---|---|
| `No threats found` | `clean` | none | Streamed to the primary store (`STORAGE_BACKEND`: NRS or the documents account) at `<projectId>/<id without hyphens>.<ext>`, then deleted from `incoming`. The row takes a `read` list (see Release). |
| Starts with `Malicious` | `rejected` | `malicious` | Copied to `quarantine`. |
| Starts with `Not scanned` | `rejected` | `not-scanned` | Copied to `quarantine`. |
| Starts with `Scan failed` or `Error` | `rejected` | `scan-error` | Copied to `quarantine`. |
| Any other value | `rejected` | `unknown-result` | Copied to `quarantine`. |

The sweep sets `scanStatus`, `scanResult` (the raw tag value), `scanRejectReason`, `scannedAt`,
`scanSizeBytes` and `malwareNames`. `scannedAt` is the sweep run time, not the scan time.
`malwareNames` is always empty, because tags carry no malware names.

A rejected row has `read: []` and `isPublished: false`. It is hidden from every read except the
status, list and abandon routes below.

## Release

A clean row takes the `read` list in `requestedRead`, capped at the parent's current `read`. A
`requestedRead` never publishes, so only `publishOnRelease` does.

- With `publishOnRelease` and a public parent, the row is published, as `PUT /documents/:id/level`
  would. With a parent that is not public, the row keeps its capped level and gets
  `publishRefused: 'project-not-public'`.
- When the publish write fails, the row keeps its capped level and gets
  `publishRefused: 'publish-failed'`.
- After the release, the row is indexed and queued for sync-out and for extraction. A failure in
  those steps is logged and does not undo the release.

The parent is a project or a notification. A notification caps a child's `read` the same way.

## Upload status

`GET /intake/uploads/:id` is for the uploader. It needs a sign-in but no write role. It returns
`documentId`, `scanStatus`, `scanRejectReason`, `scannedAt` and `createdAt`.

It answers 404 for a row without a `scanStatus`, so it never reads an ordinary document. It also
answers 404 when the caller cannot see the row. For a pending or rejected row that means its parent.
For a released row it means the row's own `read` list, as for `GET /documents/:id`. It answers 503
when intake is off.

The sweep writes a row only while it is `pending`, so a repeated run changes nothing. A clean tag
whose `Malware Scanning scan time UTC` is older than the blob's last write is ignored until the new
bytes are scanned. A missing or unreadable scan time leaves the row `pending`.

## Upload list

`GET /intake/uploads?projectId=<id>` lists a parent's uploads that are waiting for a scan or were
rejected. It needs a write role (`sysadmin`, `staff`, `demi-admin` or `demi-service-write`) and
answers 403 to any other credential.

| Rule | Behaviour |
|---|---|
| Filter | `projectId` is required: a project id or a notification id. It is the only query parameter; any other answers 400. |
| Rows | `pending` and `rejected` rows created in the last 30 days, newest first, at most 500. `clean` rows are ordinary documents and are not listed. |
| Visibility | A row is listed only when the caller could read it at its `requestedRead`. A parent the caller cannot see answers `[]`. |

Each row carries `id`, `displayName`, `scanStatus`, `scanRejectReason`, `publishOnRelease`,
`createdAt`, `scannedAt`, `documentSource`, `datePosted`, `type`, `milestone`, `legislation` and
`documentAuthor`. A row has no other field, because the route reads past the document ACL. The route
answers 503 when intake is off.

## Abandon an upload

`POST /intake/uploads/:id/abandon` settles an upload the client gave up on. It needs a write role and
takes no body. The caller must also be able to read the document at its `requestedRead`, as the list
route requires.

| Case | Answer |
|---|---|
| The row is `pending` and no file reached `incoming` | 200 with `scanStatus: 'rejected'` and `scanRejectReason: 'no-upload'`. The route writes an `intake.abandon` audit row. |
| The file has arrived | 409 with `scanStatus: 'pending'`. The scan decides. |
| The row is not `pending`, or another writer settled it first | 409 with the current `scanStatus`. |
| No such upload, an unseen parent, or a row the caller could not read once released | 404 |

The route moves and deletes no file. A file that arrives later through the still-valid upload link
is moved to `quarantine` by the next sweep (late-upload pass below).

## Sweep

The timer `intakeScanSweep` runs every 5 minutes (`INTAKE_SWEEP_SCHEDULE`). Each run has three passes.

1. Result pass. It walks `pending` rows oldest first, in pages of 100, and stats each blob in
   `incoming` before reading its tags.
   - A row with no blob stays `pending` until 20 minutes after `createdAt`: the 15-minute link plus 5 minutes of grace.
     It is then rejected as `no-upload`.
   - A blob over 2 GiB is rejected as `too-large`. A blob with no result tag stays `pending`.
   - The pass stops after 500 rows or 20 minutes per run. It logs the rows left as a warning with
     `rowsLeft`, and they wait for the next run.
   - A failed tag read leaves the row `pending` and logs an error. It never rejects the row.
2. Timeout pass. It rejects rows still `pending` after 6 hours (`INTAKE_PENDING_TIMEOUT_HOURS`). A
   row with a blob is rejected as `timeout`, and a row with none as `no-upload`.
3. Late-upload pass: it moves a blob that arrived after its row was rejected as `no-upload` to
   `quarantine`. It looks only at rows created in the last 80 minutes, and the row stays rejected.

The `documents` container indexes `/scanStatus/?`, `/createdAt/?` and `/scannedAt/?`. The result
pass needs the first two for its query and its ordering.

A result reaches the row up to about 5 minutes after the scan ends. Scanning takes up to 3 hours, so
the timeout pass's rejection is final.

| `scanRejectReason` | Meaning |
|---|---|
| `timeout` | The file arrived and no result came. The file is copied to `quarantine`. When the row has no `s3Key`, the object at its derived key is removed, so a release that copied the file and then failed leaves nothing in the object store. |
| `no-upload` | The link was issued and never used. The result pass sets it once the row is 20 minutes old (the 15-minute link plus 5 minutes) and has no blob. The timeout pass and the abandon route set it too. |
| `too-large` | The blob is over 2 GiB, which Defender does not scan. The file is copied to `quarantine`. The row has no `scannedAt`. |
| `not-an-image` | The row's `documentSource` is `UPDATE`, the scan was clean, and the file is not a JPEG, PNG, WebP or GIF of at most 10 MiB whose first bytes and extension agree. The file is copied to `quarantine`. |

## Access rule

The API identity `demi-identity-<env>` holds `Storage Blob Data Contributor` on the intake account
with an ABAC condition. Both parts must hold.

- A blob read is allowed only in `incoming`, and only when the blob's
  `Malware Scanning scan result` tag equals `No threats found`. The condition matches the key
  case-sensitively. Listing is not restricted.
- Writes and deletes are allowed only in `incoming`.

The condition has no clause for tag writes. The role has no `blobs/tags/write` action and the upload
link carries write permission only, so neither the API identity nor a holder of the link can set a
tag. A tag test on a write would also refuse every upload, because no upload carries tags.

The identity also holds `Storage Blob Delegator`, which signs the upload links.

`demi-intake-<env>` holds these assignments:

- `Storage Blob Data Contributor` on the account, with a condition that allows writes only in
  `quarantine`.
- `Storage Blob Data Owner` on the `incoming` container, with a condition that denies tag writes
  (`blobs/tags/write` and writes that carry tags). Owner supplies the tag read that Contributor
  lacks.
- `Storage Blob Delegator`, without a condition.

Neither assignment can write a tag, so the sweep cannot mark a blob clean. A wrong sweep decision
cannot release an unscanned file: the API identity's read of `incoming` gets 403 until the clean tag
exists. Defender for Storage is the only writer of the scan tag.

Azure accepts a condition only if its role grants every action the condition names
(`InvalidRoleAssignmentCondition` otherwise). Owner grants `blobs/tags/write`, so only the Owner
grant can deny it. Azure accepts a container-scoped Owner grant whose condition has no OR branch.

## App settings

`azure/modules/api-function-flex.bicep` sets these on `demi-api-fc-<env>`. When intake is off, bicep
still sets every one, each with an empty value.

With `INTAKE_STORAGE_ACCOUNT` empty, the app does not register the `intakeScanSweep` timer. The four
intake routes stay registered and answer 503 with `{"error": "Document intake is not enabled in this
environment."}`. They are `POST /intake/uploads`, `GET /intake/uploads`, `GET /intake/uploads/:id` and
`POST /intake/uploads/:id/abandon`.

| Setting | Value when intake is on |
|---|---|
| `INTAKE_STORAGE_ACCOUNT` | the intake account name |
| `INTAKE_INCOMING_CONTAINER` | `incoming` |
| `INTAKE_QUARANTINE_CONTAINER` | `quarantine` |
| `INTAKE_QUARANTINE_CLIENT_ID` | client id of `demi-intake-<env>` |
| `INTAKE_SWEEP_SCHEDULE` | `0 */5 * * * *` |
| `INTAKE_PENDING_TIMEOUT_HOURS` | `6` |
| `INTAKE_CAP_GB_PER_MONTH` | `intakeCapGBPerMonth`, the same cap Defender uses |

## Scan cap

Defender stops scanning for the rest of the month at the cap.

The sweep logs this line on every run. `scannedBytes` is the sum of `scanSizeBytes` over rows whose
`scannedAt` is in the current UTC month. `capBytes` is `INTAKE_CAP_GB_PER_MONTH` in bytes. The cap
alerts read the newest such line:

```
[intake] month-to-date scannedBytes=<N> capBytes=<M>
```

One alert fires when `scannedBytes` reaches 75% of `capBytes` (severity 2), one at 100%
(severity 1). Both run hourly and notify `demi-alerts-<env>`.

`demi-intake-sweep-silent-<env>` checks every 30 minutes and fires when no such line has appeared
for 2 hours. The sweep is then not running, so pending uploads are neither decided nor timed out and
the cap alerts cannot fire. It also fires once on resume if the code deploy comes over 2 hours after
the infra pass.

At the cap, new uploads get no scan result and the sweep rejects them after 6 hours, so the pipeline
fails closed. To recover, raise `intakeCapGBPerMonth` in the environment's bicepparam and rerun infra
([[Deploying-DEMI-Infrastructure]]).

## Cost

Eagle prod staff uploads, measured 2026-10-14: mean 1.06 GB and 130 files a month, peak 5.28 GB.
The account costs about 9.80 USD a month plus 0.15 USD per GB scanned.

| Environment | Expected | At the cap |
|---|---|---|
| Test | about 9.80 USD a month | 10.55 USD |
| Prod | about 9.96 USD a month, peak month about 10.60 USD | 13.55 USD |

## Resume

Intake is on in test and off in prod. `deployDocumentIntake` is true in `azure/main.test.bicepparam`
and false in `azure/main.prod.bicepparam`, which also sets `intakeCapGBPerMonth = 25`, no
`intakePrivateEndpointSubnetId` and no upload origins. In prod every `INTAKE_*` app setting is empty,
so the sweep is not registered and the intake routes answer 503. The foundation deploy creates every
intake resource when the module is on.

Infra goes before the code that reads it. Test first, then prod.

1. Pick a private endpoint subnet with free IPs. Set `intakePrivateEndpointSubnetId` in the
   environment's bicepparam, or get the landing-zone subnet enlarged. The documents account
   endpoint follows the same pattern with `documentPrivateEndpointSubnetId`; test puts it in
   `snet-demi-pe-test`. Subnet state
   (measured 2026-10-14):
   - `c4b0a8-test-cond-ext-pe-subnet` (10.46.52.32/28, test default) is full: 7 endpoints hold all 11
     usable IPs.
   - `privateEndpoint` (10.46.52.144/28, same vnet) has 3 free IPs and is the test intake subnet.
   - The prod subnet has 5 free IPs.
2. Set `deployDocumentIntake = true` for the environment.
3. Run the infra pass. Test: `gh workflow run infra.yaml --ref main -f foundation=true`. Prod: a manual run on the release tag, `gh workflow run infra.yaml --ref <tag> -f foundation=true`; it uses the `prod-infra` environment, which needs the prod set-up in [[Deploying-DEMI-Infrastructure]]. The apply sets `INTAKE_STORAGE_ACCOUNT` on `demi-api-fc-<env>` and the run ends with `scripts/check-api-functions.sh <env>`.
4. If the check warns that `intakeScanSweep` is not registered, re-run the API code deploy, then the check, because the function registers only at a code deploy. Test uses `azure-deploy-staging-api.yaml` on `main`. Prod uses `gh workflow run azure-deploy-prod.yaml --ref <tag> -f version=<tag>` with `<tag>` the live tag, because the prod environment accepts only `v*` tag refs.
5. Apply the documents datasource:
   `scripts/demi-devbox.sh apply --env <env> --datasources demi-documents-ds --yes`. On prod, set
   `DS_RG=<resource group of the Cosmos account>` too; without it the script stops with "set DS_RG"
   unless exactly one resource group in the subscription holds Cosmos accounts.
6. Prove the pipeline with an EICAR test file built at run time, never committed. Upload it and a
   clean file through `POST /intake/uploads` and watch `GET /intake/uploads/:id`. The EICAR file
   must be tagged `Malicious`, sit in `quarantine`, and its row must be `rejected`. The clean file
   must reach the primary store with its row `clean` and no blob left in `incoming`.

Defender for Storage writes the keys `Malware Scanning scan result` and
`Malware Scanning scan time UTC`, with a capital S in `Scanning`. Microsoft's documentation spells
the result key with a lowercase s. The access condition matches the key case-sensitively, so it
uses the capital S.

The EICAR run also verifies the rest of the API identity's condition. If a clean release returns
403, check that the key in the condition matches the tag on the blob.

Before prod:

- Replace the Storage Blob Data Owner grant with a custom role that holds only `blobs/tags/read`.
- The first prod foundation deploy reindexes the `documents` container online.

## See also

- [[ADR-015-Malware-Scanning-on-Intake]] — why Defender, why one account
- [[Azure-Environments]] — Defender state on the other accounts, spend
- [[Architecture]] — document storage
