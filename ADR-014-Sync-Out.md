# ADR-014: Sync-out to Eagle

## Status

Accepted 2026-10-08. The product owner made the decision.

Amended 2026-10-19: sync-out sends more than one kind of row. The outbox, kind registry and echo
bullets below cover every kind that moves from Eagle to DEMI, one Flip slice at a time.

Amended 2026-11-02: sync-out also creates the documents, notifications, organizations, projects, comment
periods and Updates that DEMI made, under an Eagle id that DEMI mints.

## Context

ENGAGE (`met-api`) creates an engagement for a project and pushes it to eagle-api as a comment
period. The push goes to Eagle only. DEMI sees the period when eagle-api mirrors it
([[Sync-Architecture]]). A failed ENGAGE push leaves no trace on either side: the engagement exists
in ENGAGE, the period does not exist in Eagle, and nothing reports the gap.

eagle-public's Angular line still reads comment periods from eagle-api, so Eagle has to hold them
until that line retires. DEMI serves the React line and already holds a copy of every period.

## Decision

Engagements flow **ENGAGE → DEMI → Eagle**. DEMI is the source of truth for them.

- **Ingest.** ENGAGE calls `PUT /api/engage/engagements/{engagementId}`. The route is specific to
  ENGAGE ([[Connecting-an-Application-to-DEMI]]).
- **Outbox.** Each stored row is queued on an Azure Storage queue. The message carries the row's
  `kind`, the consumer name and the row ids. The worker re-reads the row through the kind's
  repository when it runs, so a late or repeated message sends the current state. A message with no
  `kind` is read as a comment period.
- **Version.** Every DEMI-side write raises the row's `syncVersion`: the ENGAGE ingest and every
  domain `writeRow`. The Eagle mirror does not. The worker sends a row whose version is past the one
  it last sent, and skips the rest.
- **Kind registry.** `src/sync-out/kinds.js` lists each kind with its repository and consumer names;
  `HOOKS` in `src/sync-out/reconcile.js` holds the reconcile hooks, and `reconcileOf(kind)` returns one.
  Seven kinds are registered: `comment`, `commentPeriod`, `document`, `notification`, `organization`,
  `project` and `update`. A Flip adds one line here and its consumer.
- **Kind reconcile.** Every kind reconciles through the pending hook (`src/sync-out/pending.js`),
  which lists the rows that owe a send and queues them again on `--repair`. `commentPeriod` first
  runs the ENGAGE checks in `reconcile-engage.js`. The `reconcileEngage` timer runs every kind's hook.
- **Consumer registry.** `src/sync-out/index.js` lists consumers per kind, each with `name`,
  `enabled()`, `wants(row)` and `send(row)`. Every kind has a consumer named `eagle`, so the worker
  picks the consumer by the message's kind and name. `src/sync-out/eagle.js` sends comment periods,
  `eagle-document.js` documents, `eagle-notification.js` notifications, `eagle-organization.js`
  organizations, `eagle-project.js` projects and `eagle-update.js` Updates.
- **Document kind.** The consumer writes a DEMI-owned row with `PUT /document/{id}`, then calls
  publish or unpublish when the row's public level differs from Eagle's.
- **Update kind.** The consumer sends Updates with `sourceSystem: 'demi'` to `/recentActivity/{id}`, and
  names the parent, comment period, notification, images and attachments by their Eagle ids. An Update
  whose named document, notification or comment period is not in Eagle yet, or whose document is still in
  the intake scan, is held, not failed: the version stays owed. When that record is sent, the engine
  queues the Updates held on it by name. A record the intake scan rejected, one DEMI does not hold, one
  deleted in DEMI, ENGAGE or Eagle, or an Eagle-owned one with no Eagle id fails the Update. The wake-up
  skips an Update with a stray Eagle id or one that failed at its current version; a new write or
  `--repair` sends those again.
- **Kind switches.** Documents, notifications, organizations, projects and Updates send only when
  `SYNC_OUT_EAGLE_ENABLED` and the kind's switch are both `true`: `SYNC_OUT_EAGLE_DOCUMENT_ENABLED`,
  `SYNC_OUT_EAGLE_NOTIFICATION_ENABLED`, `SYNC_OUT_EAGLE_ORGANIZATION_ENABLED`,
  `SYNC_OUT_EAGLE_PROJECT_ENABLED` or `SYNC_OUT_EAGLE_UPDATE_ENABLED`
  ([[ENGAGE-Rows-Reference#settings]]). `SYNC_OUT_EAGLE_COMMENT_ENABLED` exists, defaults `false`, and no
  consumer reads it. An Update that names a DEMI document or notification stays held while that kind's
  switch is off.
- **Create.** Creating a row DEMI made needs `SYNC_OUT_EAGLE_NATIVE_ENABLED`. For a DEMI-native
  comment period it gates every send, PUT and DELETE included; ENGAGE periods are not affected
  ([[Sync-Architecture]]).
- **Create trigger.** What starts a create depends on the kind:
  - Document: no Eagle id, or a minted id whose create never recorded a send.
  - Notification: no Eagle id, or an id that Eagle answers 404 for.
  - Project: no Eagle id, or a minted id that Eagle answers 404 for.
  - Organization: no Eagle id, or an id that Eagle answers 404 or an empty body for.
  - Update: no Eagle id, or an id that Eagle answers 404 for.
  - DEMI-native comment period: no recorded send, or an Eagle id that Eagle answers 404 or a zero
    match count for.
- **Minted id.** DEMI mints a 24-hex id and stores it on the row in the same write that claims it
  ([[Identity-Model#rows-demi-creates]]). It then POSTs with the id as `_id`, so the echo finds the row.
- **Duplicate id.** A 409 means Eagle already holds the id, so the consumer PUTs instead.
- **Document create.** The POST goes to eagle-api `POST /document/stored` as JSON and names the object
  DEMI stored, so no bytes are sent. The parent project must be in Eagle first
  ([[Sync-Architecture]]).
- **eagle-api POST.** For projects, organizations and comment periods it keeps a client `_id` and
  answers a duplicate with 409. It answers 400 to an `_id` that is not 24 lowercase hex.
- **Twin check.** After a create, the consumer looks for a DEMI row that the echo made under the
  Eagle id. It logs an error naming the row, which needs a hand merge.
- **Removing Eagle.** Delete `src/sync-out/eagle.js` and the `eagle-document.js`,
  `eagle-notification.js`, `eagle-organization.js`, `eagle-project.js` and `eagle-update.js`
  consumers, their lines in the registry, and the `eagle` names in `kinds.js`. Then delete the `syncOut.eagle` settings, their bicep app settings,
  and the Eagle half of `reconcile-engage.js`.
- **Minted marker readers.** `isMintedNative` and its callers, and the document `listSyncPending`
  query, read `syncOut.eagle.mintedId`. They stay in place and match nothing when sync-out mints
  no id.
- **Eagle writes go through eagle-api's HTTP API.** DEMI signs in as the Keycloak client
  `demi-sync-out`. Nothing writes Eagle Mongo directly.
- **Ownership by `sourceSystem`.** A row with `sourceSystem: 'engage'` belongs to ENGAGE. The Eagle
  mirror writes only the Eagle-owned fields onto it ([[ENGAGE-Rows-Reference]]).
- **Echo.** eagle-api pushes every record it writes back to DEMI. For a kind DEMI owns, the mirror
  answers that push with 2xx, keeps it to the Eagle-owned fields, leaves `syncVersion` alone and
  queues nothing, so the loop ends after one hop. It never refuses the echo: eagle-api would report
  the refusal as a failure of DEMI's own push.
- **Reconcile.** `reconcile-engage.js` compares ENGAGE rows with Eagle's copy and with ENGAGE's
  public list. `--repair` queues drifted rows again, and DEMI's copy wins. The pending hook compares
  no copy: it lists rows whose `syncVersion` is past the one sent, and `--repair` queues them.

## Consequences

- A failed Eagle write is retried, then the worker moves it to a poison queue and logs the line the
  alert reads. A failed ENGAGE push gets an HTTP error that ENGAGE can log.
- A second system that needs these rows, or a kind moved to DEMI, is one more registry line.
- `staff` is a bypass role in eagle-api (`JWT_BYPASS_ROLES` in `api/helpers/auth.js`). The
  `demi-sync-out` secret is therefore broad write access to Eagle and lives only in Key Vault.
- A staff edit to an ENGAGE-owned period through eagle-api is overwritten by the next send or
  `--repair`. DEMI's own write route refuses that edit with a 409.
- When the Angular line retires, the change is the one in the "Removing Eagle" bullet.
- The rollback order is in [[Sync-Architecture]].

## Alternatives rejected

- **A bridge from DEMI to Eagle outside DEMI.** It needs its own copy of the row rules and its own
  credentials to DEMI, and failures sit in a third place.
- **Cosmos change feed as the trigger.** The feed also fires on ACL cascades and on the echo from
  Eagle, and it needs a lease container. Storage queues already have a poison queue and an alert.
- **A generic `/ingest` route.** Each source has its own ownership rules and field names. A shared
  route needs a per-source switch inside it.
- **Writing Eagle Mongo from DEMI.** eagle-api stays the one writer of its database; its
  controllers set `read`, `isPublished` and the milestone.

## See also

- [[Sync-Architecture]] — the sync-out section and rollback
- [[ENGAGE-Rows-Reference]] — field ownership, join rules, reconcile report
- [[Identity-Model]] — the ENGAGE principal and the `demi-sync-out` client
- [[ADR-007-Service-to-Service-Credentials]] — the credential model both use
