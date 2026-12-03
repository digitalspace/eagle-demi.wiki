# Eagle Mirror Reference

What eagle-api mirrors into DEMI besides projects and documents, and how drift and refusals show up.
The push design is in [[Sync-Architecture]].

## Mirrored kinds

`demiPush.js` pushes four more record kinds, one call each, fire-and-forget and gated like project
and document. Each takes the raw Eagle record, stored under `sources.eagle`; DEMI derives the row's `read[]` and `isPublished` from it.

A DEMI write to a mirrored row takes it over: a later Eagle push changes only its Eagle copy, plus a comment period's staff fields.

| Kind (Eagle model of the same name) | DEMI route | Cosmos container | Partition key |
|---|---|---|---|
| `commentPeriod` | `PUT /api/eagle/commentperiods/{eagleId}` | `commentPeriods` | `/projectId` (the DEMI project id) |
| `comment` | `PUT /api/eagle/comments/{eagleId}` | `comments` | `/periodId` |
| `organization` | `PUT /api/eagle/organizations/{eagleId}` | `lists` (`kind: 'Organization'`) | `/kind` |
| `projectNotification` | `PUT /api/eagle/notifications/{eagleId}` | `notifications` | `/id` |

Five more kinds mirror users, groups and inspections, sent only when `DEMI_PUSH_OPT_IN_KINDS` names
the kind: `PUT /api/eagle/users/{eagleId}`, `/groups/`, `/inspections/`, `/inspection-elements/`
and `/inspection-items/`. Containers: [[Architecture]].

Eagle links inspections only downward, so a child finds its parent through the stored parent that lists it. A child that arrives before its re-listed parent gets a 503, which eagle-api retries once. A row's `read[]` is capped by its parent: group and inspection by the project, element by its inspection, item by its element.

eagle-api hard-deletes a group and pushes it with `isDeleted: true`; DEMI keeps the row, flagged and narrowed to level 2.

`reconcile-eagle.js` checks each row's stored Eagle read and parent, reporting `aclMismatch` and `missingParent`. Field levels: [[Attribute-Level-Access]].

A comment period's `read[]` is `constrainToProject`-ed against its parent project's, the formula
documents use, so a period never out-ranks its project. A comment period with no parent project in
DEMI is refused with a 404, as a document is.

The 404 body carries a `code` ([Refusal codes](#refusal-codes)), not the reason. The reason is in one log warning, `[parent-admit] parent not admitted`, with the parent's Eagle id (`eagleId`),
the refused record's Eagle id (`childId`), and one reason per container checked (`project` and
`notification`, or `period` for a comment). Collect the `childId` values for a targeted repush:

| Reason | Meaning |
|---|---|
| `missing` | No row with that id. |
| `hidden` | The row exists but has no `read[]` or is DEMI-sealed (level 0 with `sealedAt`). |
| `eagle-sealed` | The row is at level 0 without `sealedAt`: an Eagle push carrying `compliance` sealed it. |
| `visible` | The row was written after the push checked for it. |
| `unknown` | The check failed or took longer than 2 s. A `could not classify parent` warning carries the error. |
| `malformed-ref` | The parent reference is not a 24-character hex id. No lookup is made and the reference is not logged. |

The warning
`[parent-admit] hidden notification passed its children to a same-id project` means a hidden
notification let a same-id Track project take the child.

Only a DEMI seal outlasts a push. A level-0 row without `sealedAt` takes the read of its next push,
and until then its children are admitted at its Eagle read minus `compliance`. Each such admission
logs `[parent-admit] project stored sealed by an Eagle push, admitted at its Eagle read`.

A read of only `compliance`, or of `['compliance', 'sysadmin']`, is stored as `['sysadmin']`, so only
a privileged caller reads the row, never the project team. When a project or parent caps a row to
level 1, a read of privileged roles only is kept, not widened to `team` (`capRead`).

A fifth kind, `config`, mirrors eagle-api's public config, not a record. With no Eagle `_id`, the route
takes a fixed id (`PUT /eagle/config/public`, `config` container, item `public`) and the body is the
payload itself, not a `{ doc }` envelope. It fires from `GET /api/config` on change, because Config has
no write path in eagle-api ([[ADR-012-Public-Config-Surface]]).

### Updates: publish gate and announce

Updates (Eagle `RecentActivity`) arrive on `PUT /api/eagle/updates/{eagleId}` into `updates`
(partition `/id`). An Update can carry `status` (`draft`, `published`, `archived`) and `publishDate`
besides `read[]`. Callers below staff level (IDIR and public) see a row with a `status` only while
it is `published` and its `publishDate` has passed; a row with no `status` follows `read[]` alone.

The gate reads `publishDate` alone, so Cosmos can serve it from the index. The mirror stores
`dateAdded` as `publishDate` when none is sent, and `src/scripts/backfill-update-publish-date.js`
fills older rows. A gated row with no `publishDate` stays hidden.

The gate runs at query time, with nothing stamped on rows. Cosmos reads add it in
`src/repositories/updates.js`; keyword searches and counts over `activities` add its OData form.

An Update never out-ranks its parent (ADR-004 §4). At
push time, `src/controllers/nosql/update.js` resolves the parent through `readParent`
(`src/helpers/update-parent.js`), which reads the project and the notification with that Eagle id
unfiltered; a notification wins the id. When the parent sits below Eagle's `read[]` minus
`compliance`, the Update's `read[]` is capped to the parent's level (`readUnder`), else it keeps
Eagle's own.

- A parent an Eagle push sealed (level 0, no `sealedAt`) caps at its Eagle read minus `compliance`; a DEMI-sealed parent caps to sealed.
- An Update with no parent DEMI holds keeps Eagle's `read[]` minus `compliance`.
- Eagle's own ACL, minus `compliance`, stays as `sources.eagle.read`, so a later project change can
  re-derive from it.

This matches eagle-api's `parentReadMatch`, which hides a record whose parent the caller cannot read.

An Update with no Eagle `read` or an empty `read: []` takes its parent's ceiling read as is
(`inheritsParentRead`) in these cases:

- Status present (draft or published, not archived): a missing `read` and an empty `read: []` both
  take the parent's read. eagle-api sends `[]` for a missing read array, and when it sets a status it
  always writes a non-empty `read`, so `[]` with a status is a legacy draft.
- No status: only a truly missing `read`, with `active: true`, inherits. A no-status `read: []`
  stays `[]` (sysadmin only), matching Eagle, whose `$redact` pruned `read: []` before statuses
  existed.
- Archived: no or empty `read` stays `[]`, so only privileged roles see it.

A non-empty `read` is unchanged. `sources.eagle.read` keeps what Eagle sent: `null` for a missing
`read` and `[]` for an empty one. Reconcile skips such Eagle rows, so they never show as
`aclMismatch`.

When a project's visibility changes, `cascadeProjectVisibility` (`src/domain/project-cascade.js`)
recaps that project's Updates as it does documents and periods, through `src/helpers/update-acl.js`.
The helper re-queries `updates.projectId`, skips rows whose id belongs to a notification (which wins that id space), and patches `read[]` and `isPublished` on the rest. An
Update that `inheritsParentRead` admits inherits the project's ceiling read here too.

A DEMI Update the cascade leaves public also publishes its own private images (`publishOpenedImages`, then `publishFor` in `src/domain/update-images.js`), unless a re-read of the project shows it is no longer public.

Each image move is guarded by the image's etag; a changed image is skipped.

After the child rows cascade, `cascadeProjectVisibility` reads the project again; if its visibility moved, the cascade runs once more with the stored values, with no third pass.

`setLevel` judges the old level from the row its write replaced, so a retried write still runs its cascade. A non-sysadmin pull-back of a project from level 4 gets a 403. For a document, `staff` may pull it back with a non-empty `reason` (400 without one); other non-sysadmin callers get a 403.

A failed cascade marks the project with `cascadePendingAt` (`markCascadePending`). The marker is rewritten with a fresh etag when the row moved.

`src/scripts/find-public-under-closed.js` is read-only: it lists documents and Updates that are public
under a project that is not, with the options to run the cascade again for each project. Run it with
`scripts/demi-devbox.sh run --env <env> -- node src/scripts/find-public-under-closed.js`; the devbox checkout
must already hold the script, because `run` does not pull. It exits 0 when clean, 1 on rows, 2 on an error.

Every RecentActivity read in `src/controllers/search/datasets.js` also drops, at query time, any Update whose
parent project or notification the caller cannot read (`hiddenParentIds` in `src/repositories/updates.js`), so older
rows need no repush. Known gap: the `count` field on a filtered list, and the count behind the
`activities` keyword index, are not re-filtered, so they can include a hidden row.

Sorts on `publishDate` (the home strip, and `sortBy=publishDate`) run on `dateAdded` while
`UPDATES_PUBLISH_DATE_FALLBACK` is on (the default), because a Cosmos ORDER BY drops rows that lack
the field. Turn it off (bicep `updatesPublishDateFallback = false`) once a backfill dry run reports
`undated=0`.

DEMI emails an Update through eagle-notify at most once. A writer first takes a claim with a
conditional patch that succeeds only if the row is still published, past its publish time, and not
claimed. Cosmos checks this at write time, so an Update archived or rescheduled after the timer listed
it is not sent.

A claim records `notifiedBy: 'demi'`, `notifyClaimedAt` and `notifyAttempts`, and a successful send
records `notifySentAt`. A 4xx from eagle-notify records `notifyFailedAt` with no retry, since the same body is refused again.

When eagle-notify answers 5xx or does not answer, the claim stays as a 30-minute lease. After the
lease runs out, the timer can take the claim over, up to 3 attempts in total. The same rule recovers a
run stopped in the middle of a send.

The push announces a published Update only inside the 7-day notify window, counted from
`publishDate` for an unclaimed row and from `notifyClaimedAt` for a dead claim. A push outside the
window still mirrors the row but leaves it unclaimed, so neither the push nor the timer emails it.
A bulk repush of old Updates relies on this.

eagle-api does not push again when a scheduled Update's `publishDate` arrives. The `announceUpdates`
timer (`src/scripts/announce-updates.js`) covers that case. Every 5 minutes it takes up to 20 rows,
retries first, and handles them together:

- withdrawn Updates with a DEMI claim whose cancellation has not gone out yet;
- DEMI claims whose lease ran out with no send, no refusal and fewer than 3 attempts;
- unclaimed published Updates whose `publishDate` has passed, oldest first.

Each list is a query on plain comparisons of indexed fields, read for at most 10 pages until it has
enough rows. Rows without a `status` are listed only to retry a DEMI send.

`ANNOUNCE_UPDATES_SCHEDULE` comes from the bicep parameter `announceUpdatesSchedule`. When empty, it
is `0 */5 * * * *` where `notifyApiBase` is set, and there is no timer where it is not.

Some claims are not DEMI sends. A pushed record with Eagle's own `notifiedAt` fills an empty claim and
is marked `notifiedBy: 'eagle'`. The public-read backfill claims every live Update it carries
(`notifiedBy: 'backfill'`) and leaves scheduled ones for the timer.

Withdrawing an Update (unpublishing or archiving it) sends one cancellation whenever DEMI holds the
claim (`notifiedBy: 'demi'`), even when no send was confirmed, as an unanswered send may have gone
out. A claim with no `notifiedBy` is treated like a backfill claim: no cancellation.

- `notifyCancelledAt` records the time, also when eagle-notify refuses the cancellation.
- A cancellation with no answer is left unrecorded, and the timer retries it.
- A cancellation never gives the claim back, so publishing the Update again sends nothing.
- Moving `publishDate` into the future after the email went out sends nothing: no cancellation, and
  no second email when the rescheduled date passes.

## ENGAGE-owned comment periods

An Eagle push to a comment period with `sourceSystem: 'engage'` writes only the Eagle-owned fields,
and `reconcile-eagle.js` skips the row. Details: [[ENGAGE-Rows-Reference]].

## Refusal codes

A child push whose parent is not admitted gets a 404 with body `{ error, code }`. The `code` tells
eagle-api whether waiting can help:

| `code` | Cause | Retry helps |
|---|---|---|
| `PARENT_NOT_FOUND` | The parent id is valid but no admissible parent row exists. | Yes, once the parent lands. |
| `PARENT_REF_INVALID` | The parent reference is empty or not a 24-character hex id. | No. |

## Parked retry in eagle-api

`api/helpers/demiPush.js` parks a document, comment period, comment, group or inspection push that
gets `PARENT_NOT_FOUND`, and sends it again through the same mirror path, re-reading the row from
Mongo. Any other 4xx is dropped.

- A landed push of a project, notification or comment period in the same pod retries the records parked on it; otherwise the retry runs after 30 s, then 5 min.
- Parked records have their own map, capped at `DEMI_PUSH_QUEUE_MAX`; a full map drops the refused record.
- A record still refused after the second retry, or still parked at a clean shutdown, logs `push-dropped <kind> <id>: rejected 404 (parent not found)`. A pod killed without the shutdown path loses parked records silently.
- The durable backstop is the `push-missed-parent-in-demi` drift class.

## Drift classes

`src/scripts/reconcile-eagle.js` puts each drifted id into one class with `classify` from
`src/scripts/parity-map.js`. A class names the likely cause, and nothing is fixed. In the map, `format: 'csv'` entries pair rows on `key` minus `ignoreColumns`, and `keysOnly` compares the header and key set, not cell values. `[eagleName, demiName]` renames a field; `mapEagle` or `mapDemi` reshapes one side's rows.

| Class | Meaning |
|---|---|
| `demi-only` | DEMI row whose id is not an Eagle id: Track-only, or created in DEMI. |
| `list-id-other-env` | The same List row (name, type, legislation) sits on the other side under another id. |
| `parent-not-public` | Child missing in DEMI; its parent exists but is not public. |
| `orphan-parent-missing-in-eagle` | The parent ref is empty or malformed, or names a row in none of Eagle, DEMI and Track. |
| `push-missed-parent-in-demi` | Eagle child missing in DEMI, parent present in DEMI. A repush should fix it: feed the ids to `demi-repush.js --ids-file`. |
| `push-missed` | Any other missing row. |

`track-mastered` is field-level (DEMI takes the field from Track). Only `parity-eagle.js` produces it; id-set reconcile cannot, nor see field drift such as a changed update status. The run logs the
classes on a `[reconcile] classes ...` line.

`unpublishedOrDeleted` is report-only: `/api/public/{document,project}/{id}` answers `200 []` for a deleted row and for one that lost `public`. `dataset=CommentPeriod` gates on the period's own `read[]` with no parent join, so it lists periods under unpublished projects; reconcile parent-gates them.

## Stored report

`reconcile-eagle.js --store`, which the nightly timer passes, writes one row to the `config`
container. A failed write is logged; the run still ends.

| Field | Content |
|---|---|
| `ranAt` | Start of the run. |
| `<kind>` | `projects`, `documents`, `commentPeriods`, `lists`, `notifications`, `updates`, and `comments` when swept. |
| `<kind>.counts` | Count per class. |
| `<kind>.ids` | At most 200 ids per class. |
| `<kind>.truncated` | `true` when a class held more than 200. |

`GET /api/admin/reconcile` (admin) returns `{ success, storedAt, report }`. It answers 404 `no reconcile report stored` before the first run and 503 when the row is unreadable.

## Migration re-push rule

A migration writes Mongo directly, so nothing is pushed. Each push carries the whole record, so changing any field leaves DEMI behind until it is pushed again.

- A migration dated `20260923000000` or later that names a mirrored `_schemaName` carries a `DEMI:` header note naming `scripts/demi-repush.js` and each kind, or `DEMI: none` with a reason. `test/migrations/demi-mirror-note.test.js` enforces it.
- eagle-api never pushes `List` (no write controller or route). Its rows (`kind: 'List'` in `lists`) come only from `seed-public-reads.js --only lists`, which also removes List rows eagle-api does not serve ([[Public-Read-Backfill]]). A migration that renames List entries also re-pushes projects and documents, because their labels copy List names.
- `Config` needs no note: eagle-api pushes it again on the next `GET /api/config`.

Wire contract, request and response shapes and credential:
[[Connecting-an-Application-to-DEMI]]. Why the push is built this way: [[Sync-Architecture]].
