# ADR-014: Sync-out to Eagle

## Status

Accepted 2026-10-08. The product owner made the decision.

Amended 2026-10-19: sync-out sends more than one kind of row. The outbox, kind registry and echo
bullets below cover every kind that moves from Eagle to DEMI, one Flip slice at a time.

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
- **Kind registry.** `src/sync-out/kinds.js` lists each kind with its repository, the names of the
  consumers that send it, and its reconcile hook. Two kinds are registered. `commentPeriod`
  reconciles through `reconcile-engage.js`. `document` reconciles through the pending hook
  (`src/sync-out/pending.js`), which lists the rows that owe a send and queues them again on
  `--repair`. The `reconcileEngage` timer runs every kind's hook. A Flip adds one line here and its
  consumer.
- **Consumer registry.** `src/sync-out/index.js` lists consumers per kind, each with `name`,
  `enabled()`, `wants(row)` and `send(row)`. Both kinds have a consumer named `eagle`, so the worker
  picks the consumer by the message's kind and name. `src/sync-out/eagle.js` sends comment periods.
  `src/sync-out/eagle-document.js` sends documents.
- **Document kind.** It sends updates only. The consumer takes a DEMI-owned row that already holds an
  Eagle id and never creates an Eagle document. It writes the fields with `PUT /document/{id}`, then
  calls publish or unpublish when the row's public level differs from Eagle's. The consumer is off
  unless `SYNC_OUT_EAGLE_ENABLED` and `SYNC_OUT_EAGLE_DOCUMENT_ENABLED` are both `true`; the second
  defaults to false.
- **Removing Eagle.** Delete `src/sync-out/eagle.js` and `eagle-document.js`, their lines in the
  registry, the `eagle` names in `kinds.js`, the `syncOut.eagle` settings and their bicep app
  settings, and the Eagle half of `reconcile-engage.js`.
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
  no copy: it lists document rows whose `syncVersion` is past the one sent, and `--repair` queues them.

## Consequences

- A failed Eagle write is retried, then the worker moves it to a poison queue and logs the line the
  alert reads. A failed ENGAGE push gets an HTTP error that ENGAGE can log.
- A second system that needs these rows, or a kind moved to DEMI, is one more registry line.
- `staff` is a bypass role in eagle-api (`JWT_BYPASS_ROLES` in `api/helpers/auth.js`). The
  `demi-sync-out` secret is therefore broad write access to Eagle and lives only in Key Vault.
- A staff edit in eagle-admin to an ENGAGE-owned period is overwritten by the next send or
  `--repair`.
- When the Angular line retires, deleting the Eagle consumers is the only change.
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
