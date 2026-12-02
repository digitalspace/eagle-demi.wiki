# Public-read backfill and repair

How to fill and repair the four containers behind [[ADR-011-Public-Read-Surface]] (`commentPeriods`,
`comments`, `notifications` and `lists`), and the eagle-api script that re-sends what the push
missed. The push covers only writes after cutover, and `List` has no eagle-api write controller, so
nothing pushes list items. Design: [[Sync-Architecture]]; query shape: [[Search-Index-Reference]].

## eagle-demi: `db:seed-public-reads`

`src/scripts/seed-public-reads.js` runs on the devbox: [[Operating-DEMI-Data-Plane#reach-the-data-plane]]
or the repo README's "Running anything against the database". It reads eagle-api over HTTPS
(`EAGLE_API_BASE`) and writes Cosmos (`COSMOS_ENDPOINT`, `COSMOS_NOSQL_DATABASE`) through the
`mirrorFromEagle` function the push handlers call, so a backfilled row equals a pushed row.

```bash
npm run db:seed-public-reads                      # dry run: fetches, counts, writes nothing
npm run db:seed-public-reads -- --live
npm run db:seed-public-reads -- --only lists      # dry run of the List stage, prune included
npm run db:seed-public-reads -- --live --only lists
npm run db:seed-public-reads -- --live --since 2026-01-01
npm run db:seed-public-reads -- --live --state ./repair.state.json
```

Stages run in dependency order, and `--only` selects among them without reordering:
`lists` → `organizations` → `notifications` → `updates` → `commentPeriods` → `comments`. Projects
are not this script's: run `db:seed-nosql` first.

The state file (`./seed-public-reads.state.json`, or `--state <path>`) records each finished stage,
and a later run skips it. The `comments` stage also records each period whose comments all wrote.
A stage that logged any error is not marked complete, so a rerun retries it in full.

### Lists eagle-api does not serve

After a List migration, run `--only lists` dry, read the output, then run it with `--live`.

After it writes, the `lists` stage removes stored `List` rows whose `eagleId` is not in the fetch. It
reads only the `List` partition, and only rows with an `eagleId` and `sourceSystem: 'eagle'`. Other
rows count as `notEagle` and stay. A dry run lists the rows in `wouldRemove` and removes nothing.

eagle-api's public search leaves out a List that is staff-only. Such a List shows up in `wouldRemove`
too. Check the list and the `eagle` source in the summary before `--live`.

The prune refuses, and reads nothing from Cosmos, when the fetch cannot show it saw every List: a row
failed to mirror, eagle-api sent no total, or it sent no Lists. It also refuses when more rows are
missing than the reconcile ceiling allows: 50, or 2% of the stored Lists.

A row is `held`, not removed, while other data still names its id: a document's `typeId`,
`milestoneId`, `projectPhaseId` or `documentAuthorTypeId`, a comment period's `milestone`, any field
of a project or a work, or the phase and works catalogs. Repoint those references, then run the stage
again.

A live run that refuses, holds a row or fails a delete leaves `lists` unfinished, and the state file
does not mark it complete. `scripts/reseed-test.sh public-reads` fails on each of these. Before each
delete, the row is written whole, one JSON line per row, to the log named by `log` in the summary.
The log can also hold a row whose delete failed. To restore a row, upsert its line into `lists`. Each
removal is audited as `list.delete`. Full rules: `docs/public-read-backfill.md` in eagle-demi.

`--only` overrides the state file. Naming a stage runs it even when it is marked done, which is how
you ask for a repair. `--only comments` also ignores the per-period checkpoint and re-walks every
period.

Rerunning `--only updates` rewrites existing rows. A legacy Update with a missing `read` (absent or
null) takes its parent's read on the rerun. `read: []` does not, because eagle-api hides it. See
[[Eagle-Mirror-Reference#updates-publish-gate-and-announce]].

A stage that skipped rows because their parent was not yet in DEMI is not checkpointed complete
either. A plain rerun retries those rows once the parent lands. The log line and the state file count
them as `dropped`, apart from `skipped`: a row outside `--since` was never wanted, a dropped row
still is.

A comment page with no `x-total-count` header, or a body shaped `[{total_items, results}]` instead of
a bare comment array, is an error, not a page of zero comments. Either shape means eagle-api broke
the `count=true` contract this stage depends on.

A comment period's parent is a project or a `ProjectNotification`. Eagle's `project` reference holds
either id, and a notification wins when both exist for the same id (`src/helpers/parent-admit.js`,
`pickParent`/`admitParent`). A period or comment whose parent is not in DEMI is skipped, not written
with no ACL.

## eagle-demi: `reconcile-eagle.js`

`src/scripts/reconcile-eagle.js` diffs the ids Eagle publishes against the rows DEMI holds, for
`projects`, `documents`, `commentPeriods`, both `lists` kinds, `notifications` and `updates` on
every run. It reports drift and deletes nothing.

```bash
node src/scripts/reconcile-eagle.js              # comment periods, lists, notifications, updates
node src/scripts/reconcile-eagle.js --comments   # and comments
```

`comments` is swept only behind `--comments`: the sweep costs one eagle-api request and one Cosmos
query per comment period. The nightly `reconcileEagle` timer passes no flags, so its alert line
reports `comments: skipped` rather than a false zero.

Two findings beyond the id-set diff:

- **`unresolvedParent`**: a period or comment Eagle publishes whose parent project is unpublished
  or gone. The seed drops these too, so they are reported separately and excluded from `drift=`.
- **`misfiledParent`**: a row that is mirrored but sits under a parent the admission rule would not
  choose. It catches the notification-vs-project collision: a Track project can carry a
  `ProjectNotification` id in `epic_guid`, so a period referencing that id may be filed under the
  Track project's partition and ACL. Both sides hold the id, so an id-set diff calls it clean.
  `misfiledParent` counts toward `drift=`.

The repair, in order:

```bash
npm run db:seed-nosql -- --live --only documents
npm run db:seed-public-reads -- --live --only commentPeriods,comments --state ./repair.state.json
```

Documents go first, because a document moves partition on its own re-seed. The period re-mirror then
moves the row to the notification partition, deletes the row left under the project, and cascades the
corrected access list to its comments. The comments stage follows because a comment stores its
period's `projectId` and nothing else rewrites it; a fresh `--state` path revisits periods an earlier
run checkpointed.

## Rate limits during a backfill or reconcile sweep

eagle-api allows 200 requests a minute per client (`ratelimit-policy: 200;w=60`), and a comment sweep
can spend that inside a minute. The shared fetch helper (`src/seed/sources.js`) waits a `429` out
rather than failing the run. Per response, it tries:

1. `retry-after`, if the response names one.
2. `ratelimit-reset` (seconds left in the current window).
3. The window length off `ratelimit-policy` (`200;w=60`).
4. A 5 s, 15 s, 60 s ladder, if none of the above is present.

Every wait is floored at 1 s and capped at 120 s, so a `ratelimit-reset: 0` cannot retry instantly
and a bad header cannot park the run for an hour. It gives up after 5 waits on the same request. Each
wait logs one line, so a run quiet for a minute at a time is throttled, not stuck.

## eagle-api: `scripts/demi-repush.js`

Rows seeded before eagle-api pushed lack the push-only enrichment a controller write adds: a
project's `applicableRegulation`, resolved `pins`, `featuredDocuments` and per-legislation proponent
labels. `api/helpers/demiPush.js` adds them and Mongo never stores them. Nothing re-pushes an
unedited record, so this script walks a Mongo collection and pushes every record through the helper
the controllers use.

```bash
node scripts/demi-repush.js --kind project                       # dry run, default
node scripts/demi-repush.js --kind project --concurrency 1 --ids-file <file> --live
node scripts/demi-repush.js --kind document --live --state ./repush.state.json
node scripts/demi-repush.js --kind commentPeriod --live --concurrency 1
```

- `--kind` takes `project` (default), `document`, `commentPeriod`, `comment`, `organization` or
  `projectNotification`. A live `project` run needs `--ids-file <file>` and `--concurrency 1`.
- `--since <ISO>` filters on the record's own update timestamp. `projectNotification` has none and
  refuses `--since`.
- `--concurrency` sets pushes in flight, default 4.
- `--state <path>` checkpoints the last settled `_id`; a rerun with the same path resumes after it.

The write is a PUT on the record id, so a repeated push is harmless.

Exit codes: `0` everything pushed, `1` the run itself failed, `2` bad arguments or `DEMI_API_BASE`/
`DEMI_APIM_KEY` not set, `3` the run finished with records DEMI did not accept (see the logged
`failed ids` and retry with `--state`, which resumes past the last clean batch).

A project re-push runs from an id file at `--concurrency 1`, because the default concurrency 4 hit
APIM's rate limit on test. At `--concurrency 1` from the same `--state` file it finished the
remaining records (376/376, measured 2026-09-08). Start a fresh environment's first repush at
`--concurrency 1`.

## See also

- [[Sync-Architecture]]: the push and the four mirrored kinds
- [[Search-Index-Reference]]: the Cosmos-served datasets these containers answer
- [[ADR-011-Public-Read-Surface]]: why reads and writes split across two systems
- `eagle-demi/docs/public-read-backfill.md`: the same detail, kept in the repo for a devbox session
  without a wiki checkout
