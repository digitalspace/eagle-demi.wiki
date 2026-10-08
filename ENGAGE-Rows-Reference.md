# ENGAGE Rows Reference

Comment periods that ENGAGE owns: who owns which field, how a push finds its row, what a delete
does, and what the two reconcile scripts do with them. Why the flow exists: [[ADR-014-Sync-Out]].
How the queue and worker run: [[Sync-Architecture]]. The ingest request: [[Connecting-an-Application-to-DEMI]].

An ENGAGE-owned row is a `commentPeriods` row with `sourceSystem: 'engage'` and an `engagementId`.
It is written by `PUT /api/engage/engagements/{engagementId}`
(`src/controllers/nosql/engage-comment-period.js`) and by the Eagle mirror
(`src/controllers/nosql/comment-period.js`).

## Field ownership

| Owner | Fields |
|---|---|
| ENGAGE | `projectId`, `engagementId`, `eagleProjectId`, `isMet`, `metURL`, `metURLAdmin`, `bannerUrl`, `metBannerImageUrl`, `informationLabel`, `instructions`, `dateStarted`, `dateCompleted`, `isDeleted`, `isPublished`, `read`, `sources.engage`, `engagePushedAt` |
| Eagle | `eagleId` (after the first Eagle push), `sources.eagle`, `eaglePushedAt`, and the staff fields the Eagle mirror copies (`staffFields` in `comment-period.js`), except `metURLAdmin` |
| Sync-out | `syncOut` (per-consumer `sentVersion`, `sentAt`, `status`, `error`, and a short-lived create claim), and `eagleId` once the consumer creates the Eagle period |

Rules that follow:

- An Eagle push to an ENGAGE-owned row writes only the Eagle column. It never changes dates, URLs,
  labels, `read`, `isPublished` or `isDeleted`.
- `read` comes from `engagement.isPublished`: `public`, `staff`, `sysadmin` when true, `staff`,
  `sysadmin` when false. It is then capped by the parent project's `read[]` (a notification parent
  is not capped). `isPublished` is true when the stored `read` holds `public`.
- Each source orders its own pushes. ENGAGE pushes are compared on `engagePushedAt` and Eagle
  pushes on `eaglePushedAt`, so one source's clock never refuses the other's push.
- A comment period whose `read` changed level re-derives the `read` of its comments.

## Finding the row

An ENGAGE push writes to the first of these that exists in the parent's partition:

1. the row whose `engagementId` matches the path;
2. the row whose `id` equals `engagement.trackingId` (an Eagle period ENGAGE already pushed, adopted
   on the first push);
3. the row `engage-<engagementId>`, created when none exists.

A row id never changes after creation. If the row found already carries a different `engagementId`,
the push is refused with `TRACKING_ID_CLAIMED`.

An Eagle push (`PUT /api/eagle/commentperiods/{eagleId}`) writes to the first of these:

1. the row stored under the Eagle id;
2. a row in the same partition whose `eagleId` equals it;
3. an ENGAGE-owned row on the same `metURL` that has no `eagleId` yet.

This is the id miss case: the echo of a period that sync-out has just created can reach DEMI before
sync-out stores the created period's `eagleId`. Join 3 ties the echo to the ENGAGE row. A row that already has
another `eagleId` is never taken. With no match, the Eagle push creates an ordinary Eagle row.

## Deletes

ENGAGE sends `engagement.isDeleted: true`. DEMI keeps the row as a tombstone: `isDeleted` is true
and `read` is capped to level 2 (staff). The comments under it follow. sync-out sends `DELETE` to
eagle-api when the row has an `eagleId`, and sends nothing when it has none. A later Eagle push
cannot clear the flag.

## What `reconcile-eagle` excludes

`reconcile-eagle.js` leaves ENGAGE-owned rows out of its comment period diff and out of
`--drop-orphans`, which deletes periods whose ENGAGE slug no longer resolves. The report counts them
as `engageOwned`. Drift classes: [[Eagle-Mirror-Reference#drift-classes]].

## `reconcile-engage`

```
node src/scripts/reconcile-engage.js [--repair] [--store] [--limit N]
```

It compares every ENGAGE-owned row with Eagle's copy and with ENGAGE's public engagement list.
Without `--repair` it writes nothing. `--store` saves the report under the cache id
`reconcile-engage-report`; `GET /api/admin/reconcile-engage` (admin) returns it. `--limit` caps the
rows checked against Eagle.

| Report field | Meaning |
|---|---|
| `neverSynced` | A live row with no `eagleId`. |
| `missingInEagle` | The row has an `eagleId` and Eagle holds no such period. |
| `drift` | Eagle's copy differs in `dateStarted`, `dateCompleted` (compared to the minute), `isPublished` or `metURL`; or the row is deleted and Eagle still holds the period (`isDeleted`). |
| `duplicates` | An Eagle project with more than one period on the same `metURL`. |
| `engageMissingInDemi` | ENGAGE lists an engagement that has a project and no DEMI row. |
| `demiMissingInEngage` | A published, live DEMI row that ENGAGE no longer lists. |
| `queued` | Rows `--repair` queued. |
| `warnings` | Checks that could not run, such as an unset setting or an HTTP error. |

`--repair` clears the row's sent version and queues the `neverSynced`, `missingInEagle` and `drift`
rows again, so DEMI's copy wins. It queues nothing when `SYNC_OUT_EAGLE_ENABLED` is not `true`. The
script never writes to Eagle itself. `engageMissingInDemi`, `demiMissingInEngage` and `duplicates`
are report only.

ENGAGE's public list shows published engagements only. The ENGAGE side is skipped when
`ENGAGE_API_BASE` is unset. The Eagle side is skipped when the sync-out Eagle settings are unset.

The nightly timer `reconcileEngage` runs with `--store` and never with `--repair`. It exists only
when `RECONCILE_ENGAGE_SCHEDULE` is set.

## Settings

| Setting | Meaning |
|---|---|
| `SYNC_OUT_QUEUE` | Queue name. Empty: no worker is registered and enqueue fails. |
| `SYNC_OUT_EAGLE_ENABLED` | `true` turns the Eagle consumer on. Anything else queues nothing for it. |
| `SYNC_OUT_MAX_ATTEMPTS` | Sends per message before the poison queue. Default 3. |
| `EAGLE_PROTECTED_API_BASE` | eagle-api's authenticated `/api` base. Not `EAGLE_API_BASE`, which is the public base the seed reads. |
| `EAGLE_KC_ISSUER`, `EAGLE_KC_CLIENT_ID`, `EAGLE_KC_CLIENT_SECRET` | Client-credentials login. The client id is `demi-sync-out`; the secret is a Key Vault reference. |
| `EAGLE_ENGAGE_MILESTONE` | Milestone id sent on every Eagle write. eagle-api stores an invalid id when it is missing. |
| `ENGAGE_API_BASE` | ENGAGE's API, read by both reconcile scripts. |
| `RECONCILE_ENGAGE_SCHEDULE` | NCRONTAB schedule of the `reconcileEngage` timer. |
| `DEMI_ENGAGE_PRINCIPALS` | Registry principals allowed to call the ingest. Default `apim:engage`. Empty refuses everyone. |
