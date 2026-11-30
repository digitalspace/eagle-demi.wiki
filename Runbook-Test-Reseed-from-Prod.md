# Runbook: re-seed test DEMI from prod

This runbook refills test DEMI (`demi-cosmos-test`) from the prod eagle-api public API and the Track test API, so the test eagle-public site shows prod-like projects for a public demo. You drive it with `scripts/reseed-test.sh`, which reads prod and writes only to test.

The test project Pacific Link must survive the run. It is test Mongo project `6abf251529e23409d1307085`, DEMI row `eagle-6abf251529e23409d1307085`, with a staging-only extended page. The file `scripts/reseed-keep-ids.txt` lists it, and the seed flag `--keep-ids` spares it.

## Status

Every step has passed a dry run on the devbox. [[Runbook-Test-Reseed-Manual-Commands]] holds the hand commands as a fallback.

The tool lands on `main` with the `--keep-ids` change at A10. The re-seed waits for the business go: every live step, and the A10 merge, wait for it. Measured numbers are in [[#measured-2026-10-28]].

## Before you start

Each approval below is a decision for the DEMI owner unless the table says otherwise. Get them in this order of need.

| Approval | Decision | Needed before |
|---|---|---|
| A1 | Accept that `--reconcile` purges every test Eagle project and document that prod does not publish, with their chunks and search entries | S3 |
| A2 | The `--max-surplus` value. Not needed at the S2 dry-run numbers (ceiling 1,247 against 751 documents to delete); ask only if a rerun of S2 refuses | S3 |
| A3 | Stage the prod object-store key, run the live S5 copy, delete the key. Decide it after the object dry run that follows the live seed; skip it when that run shows no missing objects | S5 live |
| A4 | The freeze window, and whether to suspend the `eagle-cron-demi-sweep` cronjob in `6cdc9e-test` | S3 |
| A5 | Which test-only updates and comment periods S6 deletes; ENGAGE comment periods stay unless A5 says otherwise | S6 |
| A6 | A prod read to enrich the demo projects | S7 |
| A7 | Which Track source names projects: Track test through the API (default), the 2026-08-31 JSON snapshot, or prod Track. Owner or business decides | S2 |
| A8 | Content-search scope, or an extraction host for new documents | S8 |
| A9 | If Track test holds a project whose `epic_guid` is the Pacific Link id, keep that match or drop it for the run | S3 |
| A10 | Merge the `--keep-ids` change to eagle-demi `main` | S2 live |

Also in place before S3:

- Freeze these from S3 until the demo ends: test eagle-admin edits, ENGAGE test met-cron publishes, and other work that verifies on test. Each test eagle-api push overwrites seeded rows with test Eagle rows.
- Nobody stages Pacific Link content on test from S2 until S8 passes. That covers eagle-admin test edits and DEMI `PUT /projects/:id` tag edits.
- `az login` is current. Without it `demi-devbox.sh drift` fails, and `baseline` and `verify` skip it with a warning.
- Run the prod read off-hours. The seed reads the prod public API at up to 200 requests per minute, and prod limits per client IP, so only the devbox is throttled.
- Plan for about half a working day. Indexers catch up on a 5-minute schedule.

Merging the `--keep-ids` change to `main` redeploys the test API and mints a release tag, so merge it before the freeze.

## How the tool works

Run every command from the `eagle-demi` repo. Each remote call goes through `scripts/demi-devbox.sh run --env test`, and the tool has no `--env` flag. Prod is only read.

- Every step is a dry run unless you pass `--live`. A live step needs `--approved` with the letters in the step, and a passing dry run of the same step in the same run, at most 24 hours old.
- `seed`, `public-reads` and `objects` start a detached run on the VM. `scripts/reseed-test.sh wait <step>` waits, saves the summary under `${RESEED_STATE:-$XDG_STATE_HOME/demi-reseed}/<run>/` and prints the gate verdict. It exits 1 on a failed gate.
- Logs stay on the VM in `/home/demi/reseed/<run>/`. `scripts/reseed-test.sh logs <step>` prints a tail.
- Secrets are read from `demi-kv-test` inside the remote command. The tool prints no secret and writes none to a file.
- Each accepted live step is appended to `approvals.log` in the local run dir.
- Exit codes: 0 ok, 1 failed step or gate, 2 usage error or refused `--live`.

The VM deallocates itself at 19:00 Pacific and kills a detached run. `preflight` prints the minutes left.

`seed --live` refuses with fewer than 90 minutes left and `public-reads --live` with fewer than 30. `--past-shutdown-ok` overrides the refusal, and `approvals.log` records it.

## Steps

Pass `--run ID` to continue a run. Without it the tool uses the run `preflight` last created. Pass `--checkout PATH` if the devbox checkout is not `/opt/eagle-demi`.

### 1. Update the devbox checkout

Needs A10.

```bash
scripts/reseed-test.sh update
```

It runs `git pull --ff-only` in the checkout, then `yarn install --immutable` when `yarn.lock` changed. This is the only step that writes to the test VM. The depth-1 clone at `/opt/eagle-demi` cannot pass `preflight` without it.

### 2. Preflight (S0)

```bash
scripts/reseed-test.sh preflight
```

Gate: exit 0. It checks local `az`, `jq` and `curl`. On the VM, read only, it checks the checkout HEAD, that `seed-nosql.js` knows `--keep-ids` and `--summary`, that the three secrets are non-empty (lengths only), and that the run dir is writable.

It creates the run id.

### 3. Baseline (S1)

```bash
scripts/reseed-test.sh baseline
```

Gate: exit 0. It saves container counts, the public snapshot (Pacific Link row, `EXTENDED_PROJECT_PAGES`, prod and test counts) and `drift`. `drift` pulls `/opt/eagle-demi`, so the tool skips it with a warning for any other checkout.

Stop if `drift` fails: fix the index first ([Runbook-Search-Outage](https://github.com/digitalspace/eagle-demi/blob/main/docs/runbook-search-outage.md)). The baseline is the only record of the starting state, so keep it.

### 4. Seed dry run (S2)

Needs A7. The tool supports the default answer, Track test through the API. For the snapshot file or prod Track, use the manual page.

```bash
scripts/reseed-test.sh seed
scripts/reseed-test.sh wait seed
```

Gate: `wait seed` exits 0. It fails when `failures` is not empty, when `track.source` is not `api`, when a keep id matches a Track project (A9), or when a keep id is listed for delete. A reconcile that refused prints the `--max-surplus` it needs: at least `wouldDelete + wouldKeep` for the larger container.

The ceiling is `max(50, 2% of the container, --max-surplus)`. At the measured numbers no `--max-surplus` is needed. Run this step again just before S3, because a prod change can move the numbers.

### 5. Seed live (S3)

Needs A1, A4, A7, A9, and A2 when you pass `--max-surplus`.

```bash
scripts/reseed-test.sh seed --live --approved A1,A4,A7,A9
scripts/reseed-test.sh wait seed
```

Gate: the same as step 4. Add `--max-surplus N` and A2 only when the dry run refused. A run that refuses over the ceiling deleted nothing ([[#roll-back-and-recover]]).

### 6. Track works, phases and assessments

Needs a passing `seed --live` in the run. The tool does not run this step.

The live seed rebuilds each project row from eagle-api and never writes `works`, `phases`, `legislationTransitions`, `phaseIds`, `activeWork` or the legislation fields (`legislationYearList`, `currentLegislationYear`, `legislation_<year>`). It derives `assessments` again from a row with no phases, so those entries hold no Track works. On test the Track fields stay empty until the next `syncTrackTeams` run, and the legislation fields need the restore under [[#legislation-blocks]].

The timer run mirrors Track works and phases (`TRACK_WORKS_SYNC` is true on test) and ends with the assessment pass (`ASSESSMENT_PASS` is true). The test app sets `WORKS_WRITE` to true, which is what makes the timer save works. See [[Sync-Architecture#track-works]] and [[Sync-Architecture#assessment-pass]]. Pick one:

- Wait for the timer. On test `SYNC_TEAMS_SCHEDULE` is `0 0 10 * * *`, which is 10:00 UTC. No HTTP route starts it.
- Run it by hand on the devbox with the command below.

The script also runs the Keycloak team and role sync, so a live run grants and revokes `project:<id>` roles as the timer does. Drop `--live` for a dry run that writes nothing. The secrets come from Key Vault `demi-kv-test`, secrets `track-client-secret` and `role-sync-client-secret`; never print or save them. `demi-run` supplies `COSMOS_ENDPOINT`.

```bash
scripts/demi-devbox.sh run --env test -- 'cd /opt/eagle-demi && export KEYCLOAK_URL=https://test.loginproxy.gov.bc.ca/auth KEYCLOAK_REALM=eao-epic TRACK_API_BASE=https://epictrack-api-c8b80a-test.apps.gold.devops.gov.bc.ca TRACK_CLIENT_ID=demi-track-reader KEYCLOAK_ADMIN_CLIENT_ID=demi-role-sync WORKS_WRITE=true TRACK_WORKS_SYNC=true ASSESSMENT_PASS=true && TRACK_CLIENT_SECRET=$(az keyvault secret show --vault-name demi-kv-test -n track-client-secret --query value -o tsv) && KEYCLOAK_ADMIN_CLIENT_SECRET=$(az keyvault secret show --vault-name demi-kv-test -n role-sync-client-secret --query value -o tsv) && export TRACK_CLIENT_SECRET KEYCLOAK_ADMIN_CLIENT_SECRET && [ -n "$TRACK_CLIENT_SECRET" ] && [ -n "$KEYCLOAK_ADMIN_CLIENT_SECRET" ] || (exit 2) && { setsid nohup node src/scripts/sync-track-teams.js --live > /home/demi/track-teams-live.log 2>&1 < /dev/null & echo started; }'
scripts/demi-devbox.sh run --env test -- 'timeout 3300 bash -c "while pgrep -x node >/dev/null; do sleep 30; done"; grep -E "\[track-teams\] mode=|\[assessment-phases\] mode=" /home/demi/track-teams-live.log | tail -n 4'
```

Gate: the `[track-teams] mode=live` line shows `failures=0` and `trackWorks` above 0, and the `[assessment-phases] mode=live` line shows `failures=0`. The assessment pass alone is `node src/scripts/date-assessment-phases.js --live` with the same exports.

Verify after the run, from the timer or by hand. Use a project that Track holds, such as `5` (Angus). Its `phases`, `works` and the `trackWorkIds` of `assessments` are empty before the run and non-empty after it.

Measured 2026-10-29, Angus had 10 phases, 1 work and `trackWorkIds` `[[89]]`. Pacific Link is no check: its `trackProjectId` is null.

```bash
curl -s https://test.projects.eao.gov.bc.ca/demi/api/projects/5 | jq '{phases: (.phases | length), works: (.works | length), trackWorkIds: [.assessments[]?.trackWorkIds]}'
```

#### Legislation blocks

The live seed builds each Eagle record from eagle-api's public search endpoint. That endpoint returns a flattened record: the fields of the current legislation block sit at the top level, and `legislationYearList`, `currentLegislationYear` and the per-year `legislation_<year>` blocks are absent. After `seed --live` these fields are null on every test project row, at the top level and inside `sources.eagle`. The Track sync above never touches them.

Only the eagle-api machine push (`PUT /api/eagle/projects/:eagleId`, raw Eagle document) writes these fields. Test eagle-api does not push projects, because `DEMI_PUSH_OPT_IN_KINDS` lacks `project`, so nothing restores them.

After the Track sync, copy them from prod DEMI's public project reads (`https://projects.eao.gov.bc.ca/demi/api/projects/<id>`, same ids as test) into each test row, at the top level and in `sources.eagle`. Use a one-off script on the devbox under `demi-run`; it is dry by default and `--live` writes.

Measured 2026-11-02: 360 rows updated, 0 failures. The 40 Track-only rows have no `sources.eagle` and are skipped. Pacific Link is absent on prod and is skipped.

Gate: after the restore, `legislationYearList` is `[2018]`, `currentLegislationYear` is `"legislation_2018"` and `blocks` lists four names.

```bash
curl -s https://test.projects.eao.gov.bc.ca/demi/api/projects/5 | jq '{legislationYearList, currentLegislationYear, blocks: [keys[]|select(test("^legislation_"))]}'
```

### 7. Public reads (S4)

Needs a passing `seed --live` in the run. It fills lists, organizations, notifications, updates, comment periods and comments ([[Public-Read-Backfill]]). The live run uses a fresh state file, so every stage runs again.

```bash
scripts/reseed-test.sh public-reads
scripts/reseed-test.sh wait public-reads
scripts/reseed-test.sh public-reads --live
scripts/reseed-test.sh wait public-reads
```

Gate: `unfinished` is empty. A stage is unfinished when it has errors or dropped rows. For a stage that dropped rows, write down each dropped row's parent id and why.

### 8. Objects (S5)

Needs S4. Downloads read objects from bucket `zdspnb` by `s3Key`. Run the dry scan after the live seed and S4.

```bash
scripts/reseed-test.sh objects
scripts/reseed-test.sh wait objects
```

Gate: `failed` is 0. With `planned` at 0 there is nothing to copy and the step ends.

If `planned` is above 0, the tool prints the A3 commands: stage the prod key, probe, copy, delete the key. It never runs them. `scripts/reseed-test.sh manual` prints them again, and [[Bulk-Download-Operations]] has the flags.

### 9. Test-only residue (S6)

Needs S4 and A5. The seed never deletes updates, notifications, comment periods, lists, organizations or comments, so test-only rows stay on the demo site.

```bash
scripts/reseed-test.sh residue
scripts/reseed-test.sh residue --live --approved A5 --kind updates --ids IDS_FILE
scripts/reseed-test.sh residue --live --approved A5 --kind comment-periods --ids IDS_FILE
```

The first command lists the test-only rows and saves `ids-updates.txt` and `ids-comment-periods.txt`. It leaves out rows of the projects in the keep file. A5 decides which ids go into `IDS_FILE`.

The live commands need a `STAFF_TOKEN` environment variable that you mint. They delete on the test site only, and read each id back. Notifications, lists, organizations and comments have no delete route, so they stay as known residue.

### 10. Optional enrichment (S7)

Needs S3 and A6. It fills `proponentId`, `applicableRegulation`, `featuredDocuments` and `eaglePushedAt` for chosen demo projects. The tool does not run it. `scripts/reseed-test.sh manual` prints the commands, which are also in step 8 of the manual page.

### 11. Verify (S8)

Needs S5 and S6, S7 if it ran, and the check in step 6.

```bash
scripts/reseed-test.sh verify
```

Gate: exit 0. It compares counts with the baseline and checks that every prod project is on test and Pacific Link is unchanged. It requests three downloads, runs the schema, data and search probes, and runs `drift`.

It then prints the browser checklist. Work through it on `https://test.projects.eao.gov.bc.ca` with the access-gate key seeded. A8 covers the content-search scope.

`/health/search-data` returned 503 before any change. The tool reports a failure only if the probe passed at baseline.

### 12. Stop the VM

```bash
scripts/reseed-test.sh stop
```

It deallocates the VM and refuses while a step is running. A VM left running bills until the next 19:00 Pacific.

## Measured 2026-10-28

Dry runs on test and the devbox. Nothing was written to test or prod.

| Item | Value |
|---|---|
| Cosmos projects | 415 (Track 387, Eagle 28) |
| Cosmos documents | 62,326 |
| Public view (test) | projects 371, documents 61,647, comment periods 146, updates 662, notifications 13 |
| S2 documents `wouldDelete` | 751, ceiling 1,247 |
| S2 projects | 17 `wouldDelete`, Pacific Link `wouldKeep`, ceiling 50 |
| S2 Track projects | 386 from the API (the snapshot file has 382) |
| S4 would write | lists 218, organizations 816, notifications 18, updates 1,159, comment periods 144, comments 7,610 |
| S5 | 62,326 keys scanned, `planned` 0, `failed` 0 |
| S6 test-only rows | updates 20, notifications 7, comment periods 47 |
| Public projects | prod 359, test 371. Prod project `6aa1ab3bf51baaf88feaa894` (Berg Copper) is missing from test |
| `/health/search-data` | 503 before any change: `projects.currentPhaseNameId` and `projects.eacDecisionId` each 1 over max 0 |

## Roll back and recover

Take the baseline first. It is the only record of the starting state. Each seed run also writes a `reconcile-<step>.ndjson` of ids on the VM.

| Failure | Action |
|---|---|
| `seed` refuses over the ceiling | Nothing was deleted. `wait seed` prints the `--max-surplus` it needs. Get A2 and rerun |
| `seed` fails with `reconcile: N surplus ids still live upstream` | Nothing was deleted. The paged fetch skipped rows that eagle-api still serves, so they looked like surplus. The summary shows `keptLive` ids and `surplusHeld` for both containers, with `wouldDelete` 0. Rerun the seed. If it repeats, check eagle-api paging: sorted by `_id`, page size 100 |
| `seed` stops with `eagle-api ignored the id filter` | Nothing was deleted. The id lookup got items without the asked id, or a total above 1. eagle-api changed its search filter syntax. Do not run the tool until the lookup in `src/seed/sources.js` is fixed |
| `wait seed` reports `track.source` as `file` | The Track secret or exports did not reach the run. Fix them and rerun; do not go live |
| `wait` reports the VM rebooted, or the process died without a result | The run is gone. Start the step again |
| Prod public read blocked | The operator runs the command by hand from their own shell |
| Secret read fails on the devbox | The devbox identity has Key Vault Secrets User on `demi-kv-test`. If the read still fails, the operator supplies the value |
| Pacific Link missing after S3 | Push it back with `demi-repush --kinds project`, then restore its DEMI-only `tags` and short-link fields from the baseline row. This is the fallback, not a plan |
| Rows seeded from prod need undoing | Rerun `seed-nosql.js` and `seed-public-reads.js` with `EAGLE_API_BASE` set to test eagle-api |
| Chunks purged by S3 are needed back | Only an Azure support restore brings them back |
| S5 copied wrong objects | Nothing to undo. The step only adds objects |

The Cosmos account uses periodic backup: every 4 hours, kept 8 hours. A restore needs an Azure support ticket, so open it within 8 hours of S3. A test eagle-api push after the seed silently reverts rows to test values, which is why the freeze matters.
