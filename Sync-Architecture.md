# Sync Architecture

This page is the authority on **how records get into DEMI**. If another page contradicts it, this
page is right.

## The decision

**eagle-api pushes to DEMI on write, authenticated.** It is not a MongoDB change-stream worker and
not a poller; both were considered and rejected below.

```
Track  ──(static file, no live feed)──▶ DEMI Cosmos ──(indexers, PT5M)──▶ Azure AI Search
Eagle  ──(push on write)─────────────▶      ▲
                                            └── seed / --reconcile, run by hand
```

Nothing writes back into Eagle Mongo. Eagle's MongoDB is being retired; until then its projects and
document metadata are mirrored into DEMI Cosmos, and indexing runs against Cosmos.

## The push

`PUT /api/eagle/projects/{eagleId}` and `PUT /api/eagle/documents/{eagleId}` take it, both behind
`authMiddleware`, `requireWrite` and `requireEagleMirror` — the last pins every `/eagle/*` write to
eagle-api alone — and audited on every call. The wire contract — bodies, responses and error
codes, and the mirror's auth gate — is in [[Connecting-an-Application-to-DEMI]].

The body carries the **raw Eagle record**, so DEMI holds the merge and transform rules and a push
and a re-seed produce the same row. DEMI, not the push, decides identity, visibility and extraction
state, and any enrichment block already on the row survives.

On the eagle-api side the caller is `api/helpers/demiPush.js`, called from the project and document
controllers on every write, publish and unpublish. It is **fire and forget**: nothing awaits it, so
a DEMI outage never fails an Eagle write. It retries once on a network error or a 5xx, gives up on
any 4xx, and logs the failure. It makes no call at all unless both `DEMI_API_BASE` and
`DEMI_APIM_KEY` are set, which is how the push stays off in an environment that has no DEMI.

Document pushes also carry `labels`: the resolved `List` names for the record's `type`,
`milestone`, `projectPhase` and `documentAuthorType` ObjectId references, so DEMI stores each label
beside its id and needs no mirror of the `List` collection.

A project push also resolves fields Mongo cannot serve on its own: each legislation block's
`applicableRegulation` becomes `{_id, name, item}`, its `proponent` reference becomes `proponentId`
and `proponentName`, `pins` becomes `[{_id, name, province}]`, and `featuredDocuments` becomes a
plain id list. DEMI's project merge flattens these onto the top-level record — see
`EAGLE_ONLY_FIELDS` and `PUSH_ONLY_FIELDS` in `src/merge/project.js`. `proponentId` is also what
lets `and[proponent]=<ObjectId>` be expressed as a filter — see [[Search-Index-Reference]].

The merge reads every `legislation_YYYY` key on the pushed project, so a new Act needs no change in
`src/merge/project.js`. `flattenEagleProject` picks one block as the project's content:

1. The block named by `currentLegislationYear`, when it matches `legislation_YYYY` and is not
   empty. It is used whether or not it has a `name`.
2. Otherwise the only non-empty block that has a `name`.
3. Otherwise, with no top-level `name` and at least one `legislation_YYYY` key present, the merge
   throws an error with status 400 and the push is rejected. With a top-level `name`, or with no
   `legislation_YYYY` key at all, the record is used as it stands.

## Other mirrored kinds

`demiPush.js` also pushes four more record kinds, one call each, all fire-and-forget and all gated
the same way. Each takes the raw Eagle record; DEMI stores it under `sources.eagle` and derives the
mirror row's `read[]`/`isPublished` from it, the same as project and document:

| Kind | Eagle model | DEMI route | Cosmos container | Partition key |
|---|---|---|---|---|
| `commentPeriod` | `CommentPeriod` | `PUT /api/eagle/commentperiods/{eagleId}` | `commentPeriods` | `/projectId` (the DEMI project id) |
| `comment` | `Comment` | `PUT /api/eagle/comments/{eagleId}` | `comments` | `/periodId` |
| `organization` | `Organization` | `PUT /api/eagle/organizations/{eagleId}` | `lists` (`kind: 'Organization'`) | `/kind` |
| `projectNotification` | `ProjectNotification` | `PUT /api/eagle/notifications/{eagleId}` | `notifications` | `/id` |

Five more kinds mirror Eagle users, groups and inspections. eagle-api sends a kind only when
`DEMI_PUSH_OPT_IN_KINDS` names it. The routes are not yet wired: the handlers exist, the routes,
swagger entries and containers do not.

| Kind | DEMI route | Cosmos container | Partition key |
|---|---|---|---|
| user | `PUT /api/eagle/users/{eagleId}` | `users` | `/id` |
| group | `PUT /api/eagle/groups/{eagleId}` | `groups` | `/projectId` |
| inspection | `PUT /api/eagle/inspections/{eagleId}` | `inspections` (`kind: 'Inspection'`) | `/inspection` |
| inspection element | `PUT /api/eagle/inspection-elements/{eagleId}` | `inspections` (`kind: 'InspectionElement'`) | `/inspection` |
| inspection item | `PUT /api/eagle/inspection-items/{eagleId}` | `inspections` (`kind: 'InspectionItem'`) | `/inspection` |

The three inspection kinds share one container and one partition, the inspection's DEMI id, and
are told apart by `kind`. A child that arrives before its parent gets a 503, which eagle-api
retries once. Each row's `read[]` is capped by its parent: a group and an inspection by the
project, an element by its inspection, an item by its element. A project level change re-derives
its groups and inspections. eagle-api does not publish these kinds, so `reconcile-eagle.js`
checks each row against the rule applied to its stored Eagle read and its stored parent, and
reports `aclMismatch` and `missingParent`. Field levels:
[[Attribute-Level-Access]].

A comment period's `read[]` is `constrainToProject`-ed against its parent project's, the same
formula documents use, so a period can never out-rank its project. A comment period whose parent
project is not yet in DEMI is refused with a 404, same as a document push with no parent.

The 404 body does not say why the parent was refused. The log does: each refusal writes one warning,
`[parent-admit] parent not admitted`, with the parent's Eagle id (`eagleId`), the refused record's
Eagle id (`childId`), and one reason per container checked (`project` and `notification`, or
`period` for a comment). The `childId` values can be collected into an ids file for a targeted
repush. The reasons are:

| Reason | Meaning |
|---|---|
| `missing` | No row with that id. |
| `hidden` | The row exists but has no `read[]` or is DEMI-sealed (level 0 with `sealedAt`). |
| `eagle-sealed` | The row is at level 0 without `sealedAt`: an Eagle push carrying `compliance` sealed it. It heals on its own next push. |
| `visible` | The row was written after the push checked for it. |
| `unknown` | The check failed or took longer than 2 s. A `could not classify parent` warning carries the error. |
| `malformed-ref` | The parent reference is not a 24-character hex id. No lookup is made and the reference is not logged. |

Finding the reason costs one extra read, made only when a push is refused. A warning
`[parent-admit] hidden notification passed its children to a same-id project` means a hidden
notification let a Track project with the same id take the child.

A level-0 row without `sealedAt` was sealed by an Eagle push, not by DEMI, and takes the read of its
next push; only a DEMI seal outlasts a push. Until a project sealed that way is pushed again, its
children are admitted at its Eagle read minus `compliance`, and each admission logs
`[parent-admit] project stored sealed by an Eagle push, admitted at its Eagle read`.

A read that held only `compliance` is stored as `['sysadmin']`, the same as
`['compliance', 'sysadmin']`, so only a privileged caller reads the row, never the project team.
When a project or a parent caps a row to level 1, a read made only of privileged roles is kept as
is instead of being widened to `team` (`capRead`).

A fifth kind, `config`, mirrors eagle-api's public config instead of a record. It differs from the
four above: there is no Eagle `_id` to key it by, so the route takes a fixed id
(`PUT /eagle/config/public`, `config` container, item `public`) and the body is the payload itself,
not a `{ doc }` envelope. It fires from `GET /api/config` on a change, not from a write controller —
Config has no write path in eagle-api. See [[ADR-012-Public-Config-Surface]].

### Updates: publish gate and announce

Updates (Eagle `RecentActivity`) arrive on `PUT /api/eagle/updates/{eagleId}` into the `updates`
container, partitioned on `/id`. Besides `read[]`, an Update can carry `status`
(`draft`, `published`, `archived`) and `publishDate`. Callers below staff level (IDIR and public)
see a row that has a `status` only while `status` is `published` and its `publishDate` has passed.
The gate reads `publishDate` alone, so Cosmos can serve it from the index. The mirror stores
`dateAdded` as `publishDate` when eagle-api sends none, and `src/scripts/backfill-update-publish-date.js`
fills rows written before that; a gated row with no `publishDate` stays hidden. A row with no
`status` follows `read[]` alone. The gate is evaluated when each query runs, with nothing
stamped on rows: Cosmos reads add it in `src/repositories/updates.js`, and keyword searches and
counts over the `activities` index add the OData version of it.

An Update can never out-rank its parent project (ADR-004 §4, the same rule as documents and
periods). At push time, `src/controllers/nosql/update.js` resolves the Update's parent through
`readParent` (`src/helpers/update-parent.js`), which reads the project and the notification with
that Eagle id unfiltered; a notification wins the id. When the parent sits at a lower level than
Eagle's `read[]` minus `compliance`, the Update's `read[]` is capped to the parent's level
(`readUnder`); otherwise it keeps Eagle's own. A notification parent caps the same way. A parent an
Eagle push sealed (level 0, no `sealedAt`) caps at its own Eagle read minus `compliance`, not at
sealed; a DEMI-sealed parent caps to sealed. Eagle's own ACL, minus `compliance`, is kept underneath
as `sources.eagle.read` so a later project change can re-derive from it. An Update with no parent
DEMI holds keeps Eagle's `read[]` minus `compliance`. The effect matches eagle-api's
`parentReadMatch`, which hides a record whose parent the caller cannot read.

An Update with a missing Eagle `read` (absent or null), whose `status` is null and whose `active` is
`true` takes its parent's ceiling read as is (`inheritsParentRead`, `updateRead`). Legacy 2017
migration rows look like this. eagle-api serves rows with no `read` field but hides `read: []`, so
DEMI does the same. Reconcile skips Eagle rows with an empty or missing `read`, so these rows never show as
`aclMismatch`.

When a project's visibility changes, `cascadeProjectVisibility`
(`src/controllers/nosql/project.js`) recaps that project's Updates the same way it recaps documents
and periods, through `src/helpers/update-acl.js`. The helper re-queries `updates.projectId`,
skips rows whose id belongs to a notification (a notification wins that id space over a same-id
Track project, so its Updates were never capped by the project), and patches `read[]` and
`isPublished` on the rest. A legacy open Update (missing `read`, null `status`, `active: true`)
inherits the project's ceiling read here too.

Every RecentActivity read in `src/controllers/search.js` also drops, at query time, any Update whose
parent project the caller cannot read — `unreadableProjects`, called from `updateProjects`. This
covers rows written before this gate shipped without needing a repush. Known gap: the `count` field
on a filtered list, and the count behind the `activities` keyword index, are not re-filtered the same
way, so they can still include a hidden row.

Sorts on `publishDate` (the home strip, and `sortBy=publishDate` on the list) run on `dateAdded`
while the app setting `UPDATES_PUBLISH_DATE_FALLBACK` is on, because a Cosmos ORDER BY leaves out
rows that lack the field. It is on by default. Turn it off (bicep parameter
`updatesPublishDateFallback = false`) once a dry run of the backfill reports `undated=0`.

DEMI emails an Update through eagle-notify at most once. Before sending, a writer takes a claim
with a conditional patch on the row. The patch succeeds only if the row is still published, past
its publish time, and not claimed yet. Because Cosmos checks this at write time, an Update archived
or rescheduled after the timer listed it is not sent, and the email carries the row as it is at
claim time. A claim records `notifiedBy: 'demi'`, `notifyClaimedAt` and `notifyAttempts`, and a
successful send records `notifySentAt`.

When eagle-notify answers 4xx, DEMI records `notifyFailedAt` and never retries: the same body would
be refused again. When it answers 5xx or does not answer, the claim stays as a 30-minute lease. Once
the lease runs out, the timer can take the claim over and try again, up to 3 attempts in total. The
same rule recovers a run that was stopped in the middle of a send.

The push announces a published Update only when it is inside the 7-day notify window: an
unclaimed row counts from `publishDate`, a dead claim from `notifyClaimedAt`. A push outside the
window still mirrors the row — a bulk repush of old Updates carries them all — but leaves it
unclaimed, so it is never emailed by the push or by the timer. eagle-api does not push again when
a scheduled Update's `publishDate` arrives, so the `announceUpdates` timer
(`src/scripts/announce-updates.js`) handles that case. Every 5 minutes it takes up to 20 rows,
retries first, and handles them together:

- withdrawn Updates with a DEMI claim whose cancellation has not gone out yet;
- DEMI claims whose lease ran out with no send, no refusal and fewer than 3 attempts;
- unclaimed published Updates whose `publishDate` has passed, oldest first.

The 7-day window runs from `notifyClaimedAt` for a claimed row and from `publishDate` for an
unclaimed one. Each list is a query on plain comparisons of indexed fields, read page by page until
it has enough rows, for at most 10 pages. Rows without a `status` are listed only to retry a DEMI
send. `ANNOUNCE_UPDATES_SCHEDULE` comes from the bicep
parameter `announceUpdatesSchedule`. When that parameter is empty, the schedule is `0 */5 * * * *`
where `notifyApiBase` is set and there is no timer where it is not.

Some claims are not DEMI sends. A pushed record that carries Eagle's own `notifiedAt` fills an empty
claim and is marked `notifiedBy: 'eagle'`. The public-read backfill claims every live Update it
carries and marks it `notifiedBy: 'backfill'`, but leaves scheduled Updates for the timer.

Withdrawing an Update (unpublishing or archiving it) sends one cancellation whenever DEMI holds the
claim (`notifiedBy: 'demi'`), even when no send was confirmed, because a send with no answer may
still have gone out. A claim with no `notifiedBy` predates this bookkeeping and is treated like a
backfill claim: no cancellation. The time is recorded in `notifyCancelledAt`, also when eagle-notify
refuses the cancellation. A cancellation with no answer is left unrecorded, and the timer retries it.
A cancellation never gives the claim back, so publishing the Update again sends nothing. Moving `publishDate` into
the future after the email went out sends nothing either: no cancellation, and no second email when
the new date passes.

`List` has no write controller in eagle-api — list items change only by migration — so it has no
push and no `PUT /eagle/lists/*` route. `lists` (the `kind: 'List'` rows) is filled and kept current
only by the backfill; see [[Search-Index-Reference]] and [[Public-Read-Backfill]].

Wire contract, request/response shapes and the credential this push authenticates with:
[[Connecting-an-Application-to-DEMI]].

## Why not a change-stream worker

eagle-search runs one (`eagle-search/worker/`), and it works: Mongo change streams, a resume token,
freeze-on-error, and `operationType: 'delete'`. It would have to be re-homed, given Mongo
credentials, and deployed into OpenShift — investment in a database intended for deletion. More
importantly, most of what that worker does, DEMI does not need. See below.

## Why not a poller

`src/seed/sources.js` already reads eagle-api over HTTPS rather than Mongo, and eagle-api's
authenticated `GET /api/search` returns the unpublished records `/api/public/search` hides, so a
poller was cheap to build. It fails on deletes.

## Deletes

**eagle-api hard-deletes.** `findOneAndDelete`, no tombstone. A deleted record leaves nothing
behind: no row to poll, no flag to notice, and no push to send. A deleted document therefore stays
in DEMI and stays searchable.

The only thing that can catch that is an id-set reconciliation between eagle-api and Cosmos. A
Functions timer (`reconcileEagle`, prod only) runs one nightly; the seed's `--reconcile` mode does
the same thing by hand.

`src/scripts/reconcile-eagle.js` covers `projects`, `documents`, `commentPeriods`, both `lists`
kinds, `notifications` and `updates` on every run. It reports drift and deletes nothing. `comments`
is swept only with its `--comments` flag — one eagle-api round trip per comment period — so the
nightly timer, which calls it with no flags, does not sweep comments. A comment period or comment
whose parent is unpublished or gone is reported separately under `unresolvedParent`, not counted as
drift, because the backfill and the seed both drop those rows too.

## What DEMI does NOT cascade

This is the biggest difference from eagle-search, and it is worth stating precisely because copying
that design in would be a large, security-sensitive mistake.

| Change | eagle-search | DEMI |
|---|---|---|
| Project `read[]` changes | re-transform every child document **and every chunk** | re-write child document `read[]` only |
| Project renamed | re-stamp `projectName` on every document and chunk | **nothing** — names resolved live |
| Document `read[]` changes | re-stamp every chunk of that document | **nothing** |

**Chunk visibility in DEMI is derived from the parent DOCUMENT at query time.** Both chunk paths in
`src/controllers/search.js` fetch the parent documents under the caller's own access and drop any
chunk whose parent is not among them, logging the withheld count. A caller who cannot see the
document cannot see its text, and the chunk's own `read[]` is treated as an ingest-time snapshot
that may lag. A stale chunk ACL therefore cannot leak text on its own — which is the property
eagle-search buys with `resync.js`, `stamp.js`, `awaitParents` and the `narrows` gate.

**Do not port that machinery into DEMI.** It has no counterpart here.

Project names are resolved live by `labelWithProjectNames` under the caller's own access, so a
rename cascades nothing either.

## What DEMI does cascade

Documents **are** gated on their own stamped `read[]` in the index, so a project's ACL change must
reach them. `cascadeProjectVisibility` in `src/controllers/nosql/project.js` does this, on either
publish transition, so a re-publish restores the documents a previous unpublish narrowed. It runs
on `updateProject` and on a project push whose `isPublished` changed.

The formula is `constrainToProject` (`src/repositories/documents.js`) — the intersecting version of
eagle-search's `worker/transform.js`, with the same fail-closed branches. A document's own narrowing
survives and the cascade cannot widen an ACL. `ownRead` is captured lazily on the first cascade, so
every later one re-derives from the seeded value rather than from an already-narrowed one. The
derived ACLs are written to Cosmos and to the documents index in the same pass, because no document
list is a live read.

The seed enforces the same invariant before it writes: `transformDocument` narrows each document
against its project's `read[]` (notification-parented rows have no project row and stay verbatim),
and `verifyItems` fails the run — dry run included — on any document that is public under a
non-public project.

## The Track side

**There is no live Track feed.** DEMI's Track data is `src/data/track_projects_enriched.json` — 382
records, snapshot 2026-07-29, read off disk by `src/seed/sources.js`.

The route Track would call already exists. DEMI's project `id` **is** the Track project id — `GET
/api/projects` returns `id: "1", trackProjectId: 1` — so `PUT /api/projects/<trackProjectId>` is
the existing update route, behind `authMiddleware` + `requireWrite`, and `createProject` rejects a
project with no `trackProjectId`. Track needs only a key, which DEMI can issue.

What closing this would take, and who has to answer it, is [[ADR-009-Track-Feed]] — including the
finding that the namespace question cannot be settled by DNS, because the OpenShift domain is a
wildcard.

## The seed, for context

`src/scripts/seed-nosql.js` is the only bulk Eagle→Cosmos path: full-corpus, dry-run by default,
run by hand on the devbox VM ([[Operating-DEMI-in-Azure]] § Reach the data plane), invoked by no
workflow, keeping no cursor. It reads
eagle-api's **public** HTTP API at `EAGLE_API_BASE`, not Mongo, and `--reconcile` deletes DEMI rows
whose upstream is gone, under a ceiling. It preserves extraction state, so re-running it does not
orphan chunks.

It is the disaster-recovery path for `projects` and `documents`, both of which are fully
regenerable from public endpoints plus two checked-in files. `chunks` is not — see
[[Azure-Environments]] for the backup posture.

## See also

- [[Identity-Model]] — which id means what, and the Eagle-only project rule
- [[Sources-and-Status]] — every source and surface, each in one state
- [[Architecture]] — containers, the merge, the ACL model
- [[Public-Read-Backfill]] — filling the four containers, and the `misfiledParent` repair
- [[ADR-002-Async-Processing-MongoDB-Queue]] — why there is no queue
