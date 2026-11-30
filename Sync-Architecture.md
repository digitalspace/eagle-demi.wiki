# Sync Architecture

This page is the authority on **how records get into DEMI**. If another page contradicts it, this
page is right.

## The decision

**eagle-api pushes to DEMI on write, authenticated.** It is not a MongoDB change-stream worker, which
would re-home Mongo credentials into OpenShift for a database being retired. It is not a poller either,
because eagle-api hard-deletes and a poller never sees a deletion.

```
Track   ──(5-min poll, nightly sweep)──▶ DEMI Cosmos ──(indexers, PT5M)──▶ Azure AI Search
Track   ──(push on write)─────────────▶      ▲   │
Eagle   ──(push on write)─────────────▶      ▲   │
ENGAGE  ──(push on write)─────────────▶      │   └──(sync-out queue)──▶ eagle-api HTTP API
                                             └── seed / --reconcile, run by hand
```

Nothing in DEMI writes Eagle Mongo. DEMI writes ENGAGE-owned comment periods into Eagle only
through eagle-api's HTTP API ([sync-out](#sync-out-from-engage-to-eagle)). Eagle's projects and
document metadata are mirrored into DEMI Cosmos, and indexing runs against Cosmos.

## The push

`PUT /api/eagle/projects/{eagleId}` and `PUT /api/eagle/documents/{eagleId}` take it, audited on every
call. Bodies, responses, error codes and the mirror's auth gate are in
[[Connecting-an-Application-to-DEMI]].

The body is the **raw Eagle record**, so a push and a re-seed produce the same row. DEMI, not the push,
decides identity, visibility and extraction state, and any enrichment block already on the row survives.

The eagle-api caller is `api/helpers/demiPush.js`, called from the project and document controllers on
every write, publish and unpublish. It is **fire and forget**, so a DEMI outage never fails an Eagle
write. It retries once on a network error or a 5xx, gives up on any 4xx except a missing-parent 404
(parked and retried, see [[Eagle-Mirror-Reference]]), and logs the failure.

Without both `DEMI_API_BASE` and `DEMI_APIM_KEY` it makes no call.

Document pushes carry resolved `List` labels, so DEMI needs no mirror of the `List` collection.

A project push also resolves fields Mongo cannot serve on its own: each legislation block's
`applicableRegulation` becomes `{_id, name, item}`, its `proponent` reference becomes `proponentId`
and `proponentName`, `pins` becomes `[{_id, name, province}]`, and `featuredDocuments` becomes a
plain id list. DEMI's project merge flattens these onto the top-level record — see
`EAGLE_ONLY_FIELDS` and `PUSH_ONLY_FIELDS` in `src/ownership/project.js`. `proponentId` is also what
lets `and[proponent]=<ObjectId>` be expressed as a filter — see [[Search-Index-Reference]].

The merge reads every `legislation_YYYY` key on the pushed project, so an added Act needs no code
change. `flattenEagleProject` picks one block as the project's content:

1. The block named by `currentLegislationYear`, when it matches `legislation_YYYY` and is not
   empty. It is used whether or not it has a `name`.
2. Otherwise the only non-empty block that has a `name`.
3. Otherwise, with no top-level `name` and at least one `legislation_YYYY` key present, the merge
   throws an error with status 400 and the push is rejected. With a top-level `name`, or with no
   `legislation_YYYY` key at all, the record is used as it stands.

Other mirrored kinds, refusal codes, the parked retry and the migration re-push rule:
[[Eagle-Mirror-Reference]].

## Sync-out from ENGAGE to Eagle

ENGAGE pushes each engagement to `PUT /api/engage/engagements/{engagementId}`. DEMI stores it as a
comment period it owns (`sourceSystem: 'engage'`) and queues the row for every enabled consumer. The
Eagle consumer writes the period into eagle-api. Why: [[ADR-014-Sync-Out]]. Fields, join rules and
reconcile: [[ENGAGE-Rows-Reference]]. The request: [[Connecting-an-Application-to-DEMI]].

- **Queue.** A Storage queue named by `SYNC_OUT_QUEUE`, with a `<queue>-poison` queue beside it. A
  message carries the kind, the consumer name, the row id, the project id and the attempt number, never row
  data. Empty `SYNC_OUT_QUEUE` registers no worker and queues nothing.
- **Worker.** The `syncOutWorker` storage queue trigger (`api/index.js`) calls `src/sync-out`. It
  re-reads the row, so the newest state is sent whatever the message order.
- **Consumer.** `src/sync-out/eagle.js` signs in to Keycloak as `demi-sync-out` with client
  credentials. It sends `PUT /commentperiod/{id}` when the row has an `eagleId`; otherwise it finds a
  period under the project with the same `metURL` and updates it, or sends `POST /commentperiod` and
  stores the new `eagleId`. A deleted row sends `DELETE`.
- **Other kinds.** `document`, `organization` and `project` go through the same queue and worker.
  Each consumer is named `eagle` and has its own switch beside `SYNC_OUT_EAGLE_ENABLED`. What each
  kind sends and how a create works: [[ADR-014-Sync-Out]].
- **Pending rows.** `node src/scripts/sync-out-pending.js --kind <kind>` lists the rows still owed,
  and `--repair` queues them again. A row that used all its attempts waits for `--repair`.
- **Parent first.** A document create fails while its parent project is missing from Eagle, with the
  warn line `not yet in Eagle`, and the retry rules above apply. A Track parent with no `eagleId`
  fails with the error line `has no eagleId, nothing sent`.
- **Create claim.** A claim written to the row before the lookup stops two deliveries from both
  creating the period. It holds for 180 s and is renewed just before the `POST`.
- **Create guards.** A row with no `metURL` is never created in Eagle: it is recorded `skipped` and
  logged as an error. A `metURL` match that DEMI already holds as an Eagle-owned row is not adopted:
  the row is recorded `conflict` with the `candidateEagleId`, and `reconcile-engage` reports it.
- **Project move.** The consumer records the Eagle project it sent under in
  `syncOut.eagle.projectId`; before the first send it reads the project from the Eagle copy in
  `sources.eagle`. When the row's `eagleProjectId` differs, it deletes the Eagle period and creates
  one under the new project, because eagle-api's `PUT` keeps a period's project.
- **Idempotency.** `syncVersion` is the row's version, and every ENGAGE write raises it. After a send
  the worker records it as `syncOut.eagle.sentVersion`, and a message for a row already sent at that
  version or later is skipped. If the version rose during the send, the worker queues a resend that
  skips this check. `sentVersion` never moves back.
- **Retry.** A failed send is queued again with a visibility timeout of 30 s, doubled per attempt, up
  to host.json's `maxDequeueCount` (3).
- **Last attempt.** It does not throw, whether it failed in the send or before it (an unreadable
  message, a failed row read). It records `failed` on the row, moves the message to `<queue>-poison`
  itself and logs `[sync-out] job failed` once, which fires the alert `demi-sync-out-failed-<env>`.
- **Settled elsewhere.** When a newer send is recorded, or another delivery holds a live create claim,
  the last attempt records nothing and logs a warning. A host redelivery of a last attempt that already
  failed at the same version is dropped with a warning, unless the message is a resend or a `--repair`
  message.
- **Held.** A send that resolves `held` records nothing, so the version stays owed. Creates, and DEMI-native comment periods, resolve `held` while `SYNC_OUT_EAGLE_NATIVE_ENABLED` is off.
- **Failed enqueue.** Ingest logs it and the push still succeeds. `reconcile-engage.js --repair`
  queues the row again.
- **Echo.** eagle-api pushes the period back through `PUT /api/eagle/commentperiods/{eagleId}`. The
  mirror writes only the Eagle-owned fields onto an ENGAGE-owned row and queues nothing.
- **Flags.** `SYNC_OUT_EAGLE_ENABLED=true` turns the Eagle consumer on; the queue can run with it off. All settings: [[ENGAGE-Rows-Reference#settings]].

### Rollback

1. Set `SYNC_OUT_EAGLE_ENABLED=false`.
2. Run the ENGAGE backfill job so each engagement carries its current Eagle period id as
   `trackingId`.
3. Switch ENGAGE back to pushing to Eagle.

Step 1 stops all four kinds. To stop one kind, set its switch to `false`; that stops every send of
the kind, PUTs of staff-linked documents and organizations included. Comment periods have no switch
of their own.

Held or dropped rows go out again only through
`node src/scripts/sync-out-pending.js --kind <kind> --repair`, after the switch is back on. The
timer never repairs.

## Deletes

**eagle-api hard-deletes** (`findOneAndDelete`, no tombstone). A deleted record leaves no row to poll,
no flag and no push, so a deleted document stays in DEMI and stays searchable.

Only an id-set reconciliation between eagle-api and Cosmos catches that. A Functions timer
(`reconcileEagle`, prod only) runs one nightly; the seed's `--reconcile` mode does the same by hand
([[Seeding]]).

`src/scripts/reconcile-eagle.js` covers `projects`, `documents`, `commentPeriods`, both `lists` kinds,
`notifications` and `updates` on every run. It reports drift; only an operator run with `--drop-orphans` deletes orphan periods, never the nightly timer.

[[Eagle-Mirror-Reference#drift-classes]] has the classes and the stored report. `comments` is swept only with
`--comments` (one eagle-api round trip per comment period), so the nightly timer skips it. A comment
period or comment whose parent is unpublished or gone is reported under `unresolvedParent`, not as
drift, because the backfill and the seed drop those rows too.

## What DEMI does NOT cascade

This is the biggest difference from eagle-search. Copying that design in would be a large,
security-sensitive mistake.

| Change | eagle-search | DEMI |
|---|---|---|
| Project `read[]` changes | re-transform every child document **and every chunk** | re-write child document `read[]` only |
| Project renamed | re-stamp `projectName` on every document and chunk | **nothing** — names resolved live |
| Document `read[]` changes | re-stamp every chunk of that document | **nothing** |

**Chunk visibility in DEMI is derived from the parent DOCUMENT at query time**
([[Deep-Search-Queries#the-parent-document-is-the-chunk-gate]]). The chunk's own `read[]` is an
ingest-time snapshot that may lag, so a stale chunk ACL cannot leak text. That is the property
eagle-search buys with `resync.js`, `stamp.js`, `awaitParents` and the `narrows` gate.

A document write that moves a copied parent field re-stamps its chunks through a queue. With neither `CHUNK_RESTAMP_QUEUE` nor `CHUNK_RESTAMP_INLINE` set it is skipped; [[Chunk-Parent-Field-Backfill]] repairs it.

## What DEMI does cascade

Documents **are** gated on their own stamped `read[]` in the index, so a project's ACL change must
reach them.

`cascadeProjectVisibility` in `src/domain/project-cascade.js` re-derives the ACL on the
project's index row, documents, comment periods and comments, groups, inspections and updates. It runs
on either publish transition, so a re-publish restores what an unpublish narrowed. It also runs on
`updateProject` and on a project push whose `isPublished` changed.

The formula is `constrainToProject` (`src/repositories/documents.js`), the intersecting version of
eagle-search's `worker/transform.js` with the same fail-closed branches. A document's own narrowing
survives and the cascade cannot widen an ACL. `ownRead` is captured on the first cascade, so every later
one re-derives from the seeded value. The derived ACLs go to Cosmos and the index in one pass, as no document list is a live read.

The seed enforces the same invariant. `transformDocument` narrows each document against its project's
`read[]`, except notification-parented rows (no project row). `verifyItems` fails the run
on a public document under a non-public project.

## The Track side

Track sends each change to DEMI ([Track push](#track-push)). Two Functions timers also pull from Track,
as the catch-up path for anything a push missed. Both read `GET /api/v1/projects` from epictrack-api with
the Track client credentials (`TRACK_API_BASE`, `TRACK_CLIENT_ID`, `TRACK_CLIENT_SECRET`) and write the
Track-owned fields onto DEMI's project rows:

| Timer | Schedule setting | Does |
|---|---|---|
| `syncTrackProjects` | `SYNC_PROJECTS_SCHEDULE`, `0 */5 * * * *` in test and prod | Projects only, in poll mode: applies changed rows, heals no links, mints no short codes for Eagle-only projects, pulls no work phases or works. A run with no change writes nothing. Logs `[track-projects-poll] …` |
| `syncTrackTeams` | `SYNC_TEAMS_SCHEDULE`, `0 0 11 * * *` UTC in prod, `0 0 10 * * *` in test | The nightly backstop: the same project mirror with link heal, short codes and work phases, plus the team and credential sync. With `TRACK_WORKS_SYNC` on it also mirrors works ([Track works](#track-works)). With `ASSESSMENT_PASS` on it then dates assessments ([Assessment pass](#assessment-pass)). Logs `[track-teams] …` |

Each timer has a Log Analytics alert rule in `azure/modules/observability.bicep`, on the workspace
`demi-logs-<env>`. Both are severity 2 and notify the action group `demi-alerts-<env>`. A rule is
deployed only when its schedule setting is set.

| Alert rule | Evaluates | Fires when |
|---|---|---|
| `demi-track-projects-poll-<env>` | every 5 min | no `[track-projects-poll] mode=live` line in the last 20 min; or a poll line with `failures=` above 0; or a `[track-projects-poll] run failed` line |
| `demi-track-teams-<env>` | hourly | no `[track-teams] mode=live` line in the last 26 h; or a line with `failures=` above 0; or a `[track-teams] nightly run failed` line |

Cosmos has no sync status field and the admin API has no sync endpoint. The log line is the only
evidence of a run.

A timer is registered only when its setting is set.

Track is the source for a project's name, description,
`proponentName`, type and address (`SOURCE_FIRST` in `src/ownership/project.js`). An edit to one reaches the DEMI row
by Track's push or, failing that, by the five-minute poll, and eagle-public reads DEMI directly.
Eagle wins `projectState`, so the poll sets it from Eagle's `status` on a row whose Eagle copy has one.

A field staff saved with `PUT /projects/:id` stops following Track and Eagle. Held fields are the fields
Track feeds, `centroid`, `currentPhaseName` and `phaseHistory`. The PUT stamps each held field it changes
in `staffEditedAt`, and the poll, the seed (`--reconcile` included) and the Eagle push keep the stored
value, an absent one included. One exception: a re-seed that unlinks a row from its Eagle project drops a
stamped `phaseHistory`. Clearing a stored valid `centroid` is stamped. A `POST /projects` over a stored
row stamps again only fields that are already stamped and adds no new stamp. No route clears a stamp.

The poll line carries `held=`, the rows with at least one staff-saved Track field the feed disagrees with,
and `stateMoved=`, the rows whose `projectState` changed. When `stateMoved` is above 0 the poll also logs
one line, `[track-projects] projectState moves "<from>" -> "<to>" x<count>`, with the pairs joined by `; `.

A push from eagle-api carries no Track phases or works, so `mergeEaglePush` in
`src/domain/project-push.js` puts the stored `phases` and `works` back on a row that has a Track
block. Without that, every Eagle save would erase them until the next nightly run. The merge rebuilds
`legislationTransitions` from the carried works.

### Track push

Track calls DEMI once per changed record, and DEMI writes each record on its own. The routes sit behind `authMiddleware`, `requireWrite` and `requireTrackWriter`, and swagger documents them under `/api/track`.

| Record | Routes | DEMI writes |
|---|---|---|
| Project | `POST /track/projects`, `PUT /track/projects/{id}`, `DELETE /track/projects/{id}` | The project row's Track-owned fields, under the nightly sync's merge rules. A project DEMI does not hold is created at level 1. A delete unpublishes the row and keeps it. |
| Work | `POST /track/projects/{pid}/works`, `PUT` and `DELETE /track/projects/{pid}/works/{id}` | The work document. A delete leaves a tombstone that holds the work's stamps. |
| Phase | `POST /track/projects/{pid}/phases`, `PUT` and `DELETE …/phases/{id}` | The phase inside its work document. |
| Event | `POST /track/projects/{pid}/events`, `PUT` and `DELETE …/events/{id}` | The event inside its work document. |

A work document is one item in the Cosmos container `works`, with id `track-<workId>` and partition key `projectId`. After a work, phase or event lands, DEMI patches the project row only where a derived field changed: `legislationTransitions`, `assessments`, `phaseIds` or `activeWork`.

Every record except a project delete carries `pushedAt`, in epoch milliseconds and at most five minutes ahead. A record older than the stored stamp answers `409 STALE_PUSH`.

The poll and the nightly run compare against their own start time and never write a stamp. Both leave a row a newer push wrote as it is. The `[track-teams]` line counts those rows as `stale=`.

| Setting | Bicep parameter | Effect |
|---|---|---|
| `WORKS_WRITE` | `worksWrite` | Off: the work, phase and event routes answer `409 NOT_BACKFILLED`, and the nightly run writes no work documents. On: both write the `works` container. The project routes work either way. |
| `WORKS_READ` | `worksRead` | On: a project read composes `works` and `phases`, and the derived fields, from the `works` container. Off: it reads the arrays on the project row. |
| `WORKS_READ_SOURCES` | `worksReadSources` | Which stored works a `WORKS_READ` read keeps, as a comma list of `track`, `sheet` and `demi`. Default `track`. Tokens are trimmed, lowercased and de-duplicated. Any other token stops the app at start. Track works hide a spreadsheet work only when `track` is listed. With `WORKS_READ` off the setting does nothing. |
| `DEMI_TRACK_PRINCIPALS` | `trackPrincipals` | Registry principals that may call the routes. Default `apim:track`. Set but empty refuses everyone. |

Track reaches the routes through APIM at `/machine/track/...` with `Ocp-Apim-Subscription-Key`. The `azure/modules/apim.bicep` subscription `track` arrives as the registry principal `apim:track`. The caller must hold `demi-service-write` and carry no project scope, so any other credential gets 403.

A call with no `apim:track` registry row gets 401. A sysadmin creates the row with `POST /api/admin/api-keys` and the body `{"name": "...", "id": "apim:track", "roles": ["demi-service-write"], "allowWrite": true}`. The row holds no key material.

On the Track side, `demi_push.py` in `epictrack-api` sends after each committed write when `DEMI_PUSH_URL` (APIM's `/machine` base URL) and `DEMI_PUSH_KEY` are both set. With either unset Track sends nothing, and the timers are the only path.

Turn the push on per environment in this order:

1. Deploy the infra.
2. Run `src/scripts/build-phase-catalog.js`, which resolves `src/data/phase-catalog-map.json` against the `List` rows and Track's phase codes. Then run `src/scripts/build-works-catalog.js`, which resolves `src/data/works-catalog-map.json` against the `List` rows and the stored phase catalog.
3. Set `WORKS_WRITE`.
4. Let the nightly run finish, which fills the `works` container.
5. Run `src/scripts/check-works-parity.js` until its `[works-parity]` line reads `failures=0` and `storedMismatch=0`.
6. Set `WORKS_READ`.
7. Create the `apim:track` row, then set `DEMI_PUSH_URL` and `DEMI_PUSH_KEY` on Track.

### Track works

The nightly `syncTrackTeams` run mirrors each project's Track works into `works[]` when `TRACK_WORKS_SYNC` is `true`. The Bicep parameter is `trackWorksSync` in `azure/main.bicep`, and it defaults to `false`. Test and prod set it `true`.

| Part | Rule |
|---|---|
| Work types | Track `WorkTypeEnum` ids 1, 2, 3, 5, 6, 7, 9, 10, 11, 15, 16. Ids 4, 8, 12, 13, 14 stay out. |
| Reads | `GET /works` once. Per mirrored work: `GET /works/<id>/phases`, then `GET /milestones/workphases/<phase id>/events` for each phase. Outcome names: `GET /outcome-configurations/?configuration_id=<id>`, once per event configuration. On dev and test, also per mirrored work: `GET /works/<id>/staff-roles?is_active=true`. Track is read only. |
| Work keys stored | `trackWorkId`, `workTypeId`, `workType`, `title`, `eaAct`, `startDate`, `isActive`, `workState`, `decisionDate`, `anticipatedDecisionDate`, `outcome`, `phases`, `milestones`. |
| Milestone keys stored | `name`, `position`, `eventType`, `actualDate`, `anticipatedDate`, `outcome`, `numberOfDays`. `eventType` is the Track event type id, an integer. |
| Never stored | Staff text: notes, reason, decision maker. Phone numbers, and any staff field beyond the four in the Staff row. Events whose configuration is `HIDDEN` are dropped. Only the keys above are copied, so other Track columns stay out. |
| Outcome | The outcome of the last phase's `END` milestone that has one. |
| Staff | On dev and test only. Each work's team (`eao_team`) and its active staff: the work lead and the responsible EPD from the work row, then each active `staff-roles` row. One entry per person and role, holding `name`, `role`, `username` and `email`. `username` is the IDIR id suffixed `@idir`, or null. The entries are keyed by work and held in one `track-staff` document per project in the `works` container; work documents carry no staff. The `GET /workplans` route reads it ([[Workplans-Screen]], Payload). |
| Budget | 10 minutes for the works pull, inside the 30 minute Function cap. Once spent, no further project's works are read and those projects keep their stored `works`. |
| Failure | A failed read for one project logs `[seed] project <id> works` and leaves that project's stored `works`. |
| Staff failure | A failed `staff-roles` read keeps that work and its stored staff entry. The `[seed] works pull` line counts these as `staffFailures=`. |
| Log | `trackWorks=` and `trackWorksFailed=` on the `[track-teams]` line. |

A run that reads no works, whether the flag is off or the Track feed is down, leaves stored `works` in place. The five-minute poll never reads works.

`build-works-catalog.js` takes `--dry-run`, which prints the resolved catalog and `[works-catalog] mode=dry-run written=… unchanged=… missing=…`. A live run writes nothing while `missing` is above 0. Both builders exit 1 when `missing` is above 0.

After a live nightly run with `WORKS_WRITE` and `TRACK_WORKS_SYNC` on, the run compares the stored Track works with what it pulled. It logs one `[works-parity]` line with five counts:

| Count | Meaning |
|---|---|
| `trackMismatch` | Projects whose stored Track works differ from the pull, or that the pull holds works for and DEMI stored none. |
| `projects` | Projects compared. |
| `skipped` | Projects not compared: the comparison failed, a push landed after the pull started, or the pull failed a project or ran out of time. |
| `absentFromPull` | Projects with stored Track works that a complete pull did not return. |
| `notWritten` | Pulled projects the mirror did not write: Track did not list the project, or the mirror skipped it for a native-id clash or an API row. |

The same merge also sets these project fields:

- `eacSigned` and `eacExpires` come from Track only (`eac_signed`, `eac_expires`), on every project mirror run.
- `legislationTransitions` holds one `{fromYear, toYear, date}` per change of Act in `legislationYearList`. The date is the `actualDate` of the assessment work's "Project Transitioning FROM" milestone for that year, or null. It is rebuilt only on a run that reads works.

`works` and these three fields are public ([[Attribute-Level-Access]]).

### Assessment pass

The nightly `syncTrackTeams` run ends with the assessment pass, `src/scripts/date-assessment-phases.js`, when `ASSESSMENT_PASS` is `true`. The Bicep parameter is `assessmentPass` in `azure/main.bicep`, and it defaults to `false`. Test and prod set it `true`.

| Part | Rule |
|---|---|
| Order | Last step, after the project mirror and the credential sweep, because it reads the Track `phases` and `works` the mirror wrote. |
| Reads | Every project row, the `projectPhase` rows of the `List` container, and per project its documents (`projectPhaseId`, `datePosted`) and comment periods. A row counts only when it is public and no field the pass reads is dialled below level 4. |
| Writes | `documentPhases`, `assessments`, `phaseIds` and `activeWork` on the project row. A row whose four fields come out the same is not written. Writes are etag-guarded. |
| Dry run | A dry-run night counts the rows it would write and writes none. |
| Off | Logs `[track-teams] assessment pass skipped: ASSESSMENT_PASS is off`. |
| Failure | A failed project write, or a pass that throws, adds to `failures=` on the `[track-teams]` line, so the `demi-track-teams-<env>` alert fires. The steps before it keep their results. |
| Log | Its own `[assessment-phases] mode=… projects=… written=… unchanged=… failures=…` line. |

`documentPhases` is staff-only (`defaultVis: 2`). Each Eagle push or Track mirror keeps the stored `documentPhases` and derives `assessments` again from it.

The phase timeline is Eagle first (`src/merge/assessments.js`). A phase dated from Eagle documents replaces Track's phase of the same stage. A tie in rank sorts the documents phase first. `activeWork.currentPhase` is the current block's Eagle phase name when the work is under the current Act and the row has one, else Track's open phase. A Track work with no Act counts as the 2018 Act, so it never takes the Eagle phase of another Act.

Document phases are kept, so a project's `phaseIds` can include their ids. A phase filter in search can then match more projects.

A Track project's DEMI `id` **is** its Track project id, so `PUT /api/projects/<trackProjectId>`
is the existing update route, behind `authMiddleware` + `requireWrite`. [[Identity-Model]] owns
the id a create gets. Track does not call the route; [[ADR-009-Track-Feed]] holds the options
considered for the feed.

## The seed

`src/scripts/seed-nosql.js` is the only bulk Eagle→Cosmos path. It is the disaster-recovery path for
`projects` and `documents`, which regenerate from public endpoints plus two checked-in files; `chunks`
do not (backup posture: [[Azure-Environments]]). Running it, and its gates: [[Seeding]].

## See also

- [[Identity-Model]] — which id means what, and the Eagle-only project rule
- [[Sources-and-Status]] — every source and surface, each in one state
- [[Architecture]] — containers, the merge, the ACL model
- [[Public-Read-Backfill]] — filling the four containers, and the `misfiledParent` repair
- [[ADR-002-Async-Processing-MongoDB-Queue]] — the superseded Mongo queue design
