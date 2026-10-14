# Document Intake

Reference for the pipeline that takes a new document from a browser, scans it for malware, and
releases it to storage. The decision is in [[ADR-015-Malware-Scanning-on-Intake]]. The pipeline is
defined in the `eagle-demi` repository; this page does not record which environment runs it.
`deployDocumentIntake` is true in `azure/main.test.bicepparam` and false in
`azure/main.prod.bicepparam`.

## Flow

1. The client calls `POST /intake/uploads` with `projectId`, `fileName` and optionally
   `requestedRead`. The call creates a `documents` row with `scanStatus: 'pending'` and
   `read: []`.
2. The response carries `documentId`, `uploadUrl` and `expiresAt`. The link is a user-delegation
   SAS for `incoming/<documentId>` and lasts 15 minutes. The client PUTs the file to it.
3. Defender for Storage scans the blob on upload. It writes the blob index tag
   `Malware Scanning scan result` and publishes `Microsoft.Security.MalwareScanningResult` to the
   Event Grid topic `demi-intake-<env>`.
4. The subscription `intake-scan-result` calls the function `intakeScanResult` in
   `demi-api-fc-<env>`. Delivery stops after 5 attempts or 60 minutes.
5. The function applies the result (table under Scan results).

## Resources

| Resource | Name | Notes |
|---|---|---|
| Storage account | `demiin<env><hash>` | Defined in `azure/modules/document-intake.bicep`. Shared keys off. Public blob endpoint on, because the browser uploads to it. Private endpoint for the API app. Blob soft delete on. |
| Containers | `incoming`, `quarantine`, `deadletter` | Uploads land in `incoming`. Rejected files are copied to `quarantine`. Defender skips `quarantine` and `deadletter`. |
| Event Grid topic | `demi-intake-<env>` | Public network access on, local auth off. Defender publishes from outside the VNet. |
| Identity | `demi-identity-<env>` | The API identity. Limited by the access rule below. |
| Identity | `demi-intake-<env>` | Second identity on the API app. Writes the quarantine copy. |
| Alerts | `demi-intake-scan-cap-75-<env>`, `demi-intake-scan-cap-100-<env>`, `demi-intake-sweep-silent-<env>` | Notify `demi-alerts-<env>`. See Scan cap. |

The subscription passes `Microsoft.Security.MalwareScanningResult` events only. The topic grants
`EventGrid Data Sender` to `intakeDefenderPrincipalId`. That parameter is set to the
subscription's `storageDataScanner` identity in `azure/main.test.bicepparam` and
`azure/main.prod.bicepparam`, to be confirmed by the EICAR test on test. With a wrong principal
Defender cannot publish and no event arrives.

## Defender settings

Set on the intake account by `Microsoft.Security/defenderForStorageSettings`.

| Property | Value |
|---|---|
| `isEnabled` | true |
| `overrideSubscriptionLevelSettings` | true |
| `malwareScanning.onUpload.isEnabled` | true |
| `malwareScanning.onUpload.capGBPerMonth` | `intakeCapGBPerMonth`: 5 on test, 25 on prod |
| `filters.excludeBlobsWithPrefix` | `quarantine`, `deadletter` |
| `filters.excludeBlobsLargerThan` | 2147483648 bytes (2 GB) |
| `malwareScanning.blobScanResultsOptions` | `blobIndexTags` |
| `malwareScanning.scanResultsEventGridTopicResourceId` | the topic above |
| `sensitiveDataDiscovery.isEnabled` | false |

A file over 2 GB is not scanned. The sweep rejects it. Every other storage account in DEMI has
Defender off ([[Azure-Environments]]).

## Scan results

| Result | Row `scanStatus` | `scanRejectReason` | File |
|---|---|---|---|
| `No threats found` | `clean` | none | Streamed to the NRS object store at `<projectId>/<id>.<ext>`, then deleted from `incoming`. The row takes its `requestedRead` list. |
| `Malicious` | `rejected` | `malicious` | Copied to `quarantine`. |
| `Error` | `rejected` | `scan-error` | Copied to `quarantine`. |
| `Not scanned` | `rejected` | `not-scanned` | Copied to `quarantine`. |
| Any other value | `rejected` | `unknown-result` | Copied to `quarantine`. |

The function sets `scanStatus`, `scanResult` (the Defender value), `scanRejectReason`, `scannedAt`,
`scanSizeBytes` and, on a rejection, `malwareNames`. A rejected row has `read: []` and
`isPublished: false`. Rejected rows are hidden from every read except the status route below. No
admin list of rejected rows exists.

## Upload status

`GET /intake/uploads/:id` is for the uploader. It returns `documentId`, `scanStatus`,
`scanRejectReason`, `scannedAt` and `createdAt`. It answers 404 for a row without a `scanStatus`,
so it never reads an ordinary document, and 503 when intake is off.

The function writes a row only while it is `pending`, so a repeated event changes nothing. A clean
event for a blob overwritten after the scan is ignored; the new bytes get their own scan.

## Sweep

The timer `intakeScanSweep` runs every 30 minutes (`INTAKE_SWEEP_SCHEDULE`). It rejects rows still
`pending` after 6 hours (`INTAKE_PENDING_TIMEOUT_HOURS`). Scanning takes up to 3 hours and event
delivery up to 1 more, so a rejection by the sweep is final.

| `scanRejectReason` | Meaning |
|---|---|
| `timeout` | The file arrived and no result came. The file is copied to `quarantine`. |
| `no-upload` | The link was issued and never used. |

A result that arrives for a row the sweep rejected is ignored and logged as
`intake late result ignored`.

## Access rule

The API identity `demi-identity-<env>` holds `Storage Blob Data Contributor` on the intake account
with an ABAC condition. All three parts must hold.

- A blob read is allowed only in `incoming`, and only when the blob's `Malware Scanning scan
  result` tag equals `No threats found`. Listing is not restricted.
- Writes and deletes are allowed only in `incoming`.
- No write may set the `Malware Scanning scan result` tag.

The identity also holds `Storage Blob Delegator`, which signs the upload links.
`demi-intake-<env>` holds `Storage Blob Data Contributor` and `Storage Blob Delegator` without a
condition, so it can read an untagged file to copy it to `quarantine`.

## App settings

Set on `demi-api-fc-<env>` by `azure/modules/api-function-flex.bicep`. When
`INTAKE_STORAGE_ACCOUNT` is empty, the app registers neither intake function and
`POST /intake/uploads` answers 503.

| Setting | Value |
|---|---|
| `INTAKE_STORAGE_ACCOUNT` | the intake account name |
| `INTAKE_INCOMING_CONTAINER` | `incoming` |
| `INTAKE_QUARANTINE_CONTAINER` | `quarantine` |
| `INTAKE_QUARANTINE_CLIENT_ID` | client id of `demi-intake-<env>` |
| `INTAKE_SWEEP_SCHEDULE` | `0 */30 * * * *` |
| `INTAKE_PENDING_TIMEOUT_HOURS` | `6` |
| `INTAKE_CAP_GB_PER_MONTH` | `intakeCapGBPerMonth`, the same cap Defender uses |

## Scan cap

Defender stops scanning for the rest of the month when the cap is reached.

The sweep `intakeScanSweep` logs this line on every run, every 30 minutes. `scannedBytes` is the
sum of `scanSizeBytes` over rows whose `scannedAt` is in the current UTC month. `capBytes` is
`INTAKE_CAP_GB_PER_MONTH` in bytes. The cap alerts read the newest such line:

```
[intake] month-to-date scannedBytes=<N> capBytes=<M>
```

One alert fires when `scannedBytes` reaches 75% of `capBytes` (severity 2), one at 100%
(severity 1). Both run hourly and notify `demi-alerts-<env>`.

`demi-intake-sweep-silent-<env>` checks every 30 minutes and fires when no such line has appeared
for 2 hours. The sweep is then not running, so pending uploads are not timed out and the cap
alerts cannot fire. It fires once during rollout, between infra pass 1 and the first code deploy.

At the cap, new uploads receive no scan result. The sweep rejects them after 6 hours, so the
pipeline fails closed. To recover, raise `intakeCapGBPerMonth` in the environment's bicepparam and
rerun infra ([[Operating-DEMI-in-Azure]]).

## Cost

Measured from Eagle prod staff uploads, 2026-10-14: mean 1.06 GB and 130 files a month, peak
5.28 GB in 2025-05. The account costs about 9.80 USD a month plus 0.15 USD per GB scanned.

| Environment | Expected | At the cap |
|---|---|---|
| Test | about 9.80 USD a month | 10.55 USD |
| Prod | about 9.96 USD a month, peak month about 10.60 USD | 13.55 USD |

## Rollout order

Infra goes before the code that reads it. Test first, then prod.

1. Run infra pass 1 with the subscription off:
   `DEPLOY_INTAKE_SUBSCRIPTION=false scripts/deploy-infra.sh <env> --foundation --live`. The
   subscription cannot exist before the function does.
2. Deploy the API code (eagle-demi PR #603). The infra is PR #602.
3. Run infra pass 2 without the variable. It defaults to true and creates the subscription.
4. Apply the documents datasource:
   `scripts/demi-devbox.sh apply --env <env> --datasources demi-documents-ds`.
5. Prove the pipeline with an EICAR test file built at run time, never committed. The file must
   be tagged `Malicious`, sit in `quarantine`, and its row must be `rejected`. A clean PDF must
   reach the object store with its row `clean` and no blob left in `incoming`.

## See also

- [[ADR-015-Malware-Scanning-on-Intake]] — why Defender, why one account
- [[Azure-Environments]] — Defender state on the other accounts, spend
- [[Architecture]] — document storage
