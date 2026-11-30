# Runbook: re-seed test DEMI, manual commands

These are the hand-run commands for [[Runbook-Test-Reseed-from-Prod]]. Use them when `scripts/reseed-test.sh` is not available, and for the steps the tool leaves manual: A3 (objects live copy), S7 (A6), and the A7 answers below. The approvals, the freeze list and the rollback table are on the tool page.

## A7 alternatives

The tool reads Track test through the API. Two other answers to A7 run only by hand, with the S2 and S3 commands below.

| A7 answer | Change to the S2 and S3 command |
|---|---|
| Track test through the API | None |
| The 2026-08-31 JSON snapshot | Drop the `TRACK_API_BASE`, `TRACK_CLIENT_ID` and `TRACK_CLIENT_SECRET` exports, the secret read and its guard. With any of the three empty the seed reads `src/data/track_projects_enriched.json` (382 projects) and logs nothing about it |
| Prod Track | Export the prod values of `trackApiBase` and `trackClientId` from `azure/main.prod.bicepparam` and `KEYCLOAK_URL` for the prod realm. The operator supplies the secret; keep it out of the command text |

## Steps

Seed commands run on the devbox: [[Operating-DEMI-Data-Plane#reach-the-data-plane]]. Run every `demi-devbox.sh` command from the `eagle-demi` repo. The `run` command never pulls the repo.

- Until the change is on `main`, use a second checkout of the branch at `/home/demi/eagle-demi-keepids`. The clone is `--depth 1`, so fetch the branch by name, then run `yarn install --frozen-lockfile`.
- After the merge, start the command with `git pull --ff-only` and use `/opt/eagle-demi`.

Every seed command sets `RECONCILE_LOG`. Without it the reconcile log goes to `/home`, which the `demi` user cannot write, and the run aborts.

The devbox shell has no app settings, so each command exports what it needs. The seed takes its Keycloak issuer from `KEYCLOAK_URL` and defaults to the dev realm, so without the test URL the Track token call returns 401. The object backfill defaults to `localhost:9000` unless the `MINIO_*` values are set.

### 1. Baseline (S1)

Record these counts in a scratch folder to compare after the run.

```bash
scripts/demi-devbox.sh drift --env test
curl -s https://test.projects.eao.gov.bc.ca/demi-projects/6abf251529e23409d1307085
curl -s https://test.projects.eao.gov.bc.ca/demi-search/config
```

Also record the per-container counts (a `COUNT` query per container through `demi-run`), `/admin/index-progress`, and the `/admin/reconcile` output. Save the Pacific Link row and the `EXTENDED_PROJECT_PAGES` value from the config.

Expect `drift` to exit 0 and the config value to be `{"6abf251529e23409d1307085": "pacific-link"}`. Stop if `drift` fails: fix the index first ([Runbook-Search-Outage](https://github.com/digitalspace/eagle-demi/blob/main/docs/runbook-search-outage.md)).

### 2. Seed dry run (S2)

The dry run reads prod and Track test, keeps Pacific Link and writes nothing. The Track secret comes from Key Vault `demi-kv-test`, secret `track-client-secret`; never print or save it.

The keep file lists Pacific Link's id. Add the id of any DEMI document whose `projectId` is `eagle-6abf251529e23409d1307085`; the baseline found none.

```bash
scripts/demi-devbox.sh run --env test -- 'cd /home/demi/eagle-demi-keepids && export RECONCILE_LOG=/home/demi/reconcile-s2.ndjson KEYCLOAK_URL=https://test.loginproxy.gov.bc.ca/auth KEYCLOAK_REALM=eao-epic EAGLE_API_BASE=https://projects.eao.gov.bc.ca/api/public TRACK_API_BASE=https://epictrack-api-c8b80a-test.apps.gold.devops.gov.bc.ca TRACK_CLIENT_ID=demi-track-reader && TRACK_CLIENT_SECRET=$(az keyvault secret show --vault-name demi-kv-test -n track-client-secret --query value -o tsv) && export TRACK_CLIENT_SECRET && [ -n "$TRACK_CLIENT_SECRET" ] || (exit 2) && { printf "%s\n" 6abf251529e23409d1307085 > /home/demi/keep-ids.txt; setsid nohup node src/scripts/seed-nosql.js --reconcile --keep-ids /home/demi/keep-ids.txt > /home/demi/s2-dry.log 2>&1 < /dev/null & echo started; }'
```

The guard stops the run with exit 2 when the secret is empty. It sits in a subshell, `(exit 2)`: a bare `exit` ends the whole payload, and the wrapper's `echo DEMI_EXIT` never runs.

Check after about an hour. To wait inside one command, loop on `pgrep -x node`. Do not use `pgrep -f <script>` inside a `bash -c` that names the script: it matches itself and never exits.

```bash
scripts/demi-devbox.sh run --env test -- 'tail -n 5 /home/demi/s2-dry.log'
scripts/demi-devbox.sh run --env test -- 'grep -E "Track projects|wouldDelete|wouldKeep|kept|surplusHeld|refused|VERIFICATION|reconcile:" /home/demi/s2-dry.log | tail -n 40'
```

Expect all of these:

- A `<n> Track projects` line where `n` is not 382. 382 is the snapshot file's length, so 382 means Track test was not read. A 401 in the log means the Keycloak exports are missing.
- No gate failure.
- `wouldDelete` per container is recorded. `6abf251529e23409d1307085` is in `wouldKeep` and not in `wouldDelete`.
- A ceiling refusal, if any, is recorded with the number it asks for.

The ceiling is `max(50, 2% of the container, --max-surplus)`. It counts kept rows, so a run that refuses needs `--max-surplus` of at least `wouldDelete + wouldKeep` for the larger container, and A2.

At the measured numbers no `--max-surplus` is needed. Rerun S2 just before S3, as a prod change can move them.

Stop if the log shows no Track count, a gate failure, or Pacific Link in `wouldDelete`. Check that the registry built from Track test has no row whose `epic_guid` is the Pacific Link id. If one exists, A9 decides.

### 3. Seed live (S3)

Needs S2, A1, A4 and A9, and A2 only when S2 refused. Use the S2 command with log names `s3-live` and this node line:

```bash
RECONCILE_LOG=/home/demi/reconcile-s3.ndjson node src/scripts/seed-nosql.js --reconcile --live --keep-ids /home/demi/keep-ids.txt > /home/demi/s3-live.log 2>&1
```

Keep the S2 exports, secret read and guard. Add `--max-surplus <n>` with the A2 value only when S2 refused. Expect these:

- `failures` is empty and the Track count is not 382.
- The reconcile log lists the Pacific Link id as `kept`.
- `/demi-projects/6abf251529e23409d1307085` still returns `tags`.

Record the reconcile log path. Stop on any failure; a run that refuses over the ceiling deleted nothing. See [[Runbook-Test-Reseed-from-Prod#roll-back-and-recover]].

### 4. Track works, phases and assessments

Needs S3. The live seed rebuilds each project row from eagle-api and never writes `works`, `phases`, `legislationTransitions`, `phaseIds` or `activeWork`. It derives `assessments` again from a row with no phases.

On test all of these stay empty until the next `syncTrackTeams` run, which is 10:00 UTC (`SYNC_TEAMS_SCHEDULE` `0 0 10 * * *`). Rules for the run: [[Sync-Architecture#track-works]] and [[Sync-Architecture#assessment-pass]].

To fill them now, run the script by hand. It also runs the Keycloak team and role sync, so a live run grants and revokes `project:<id>` roles as the timer does. Drop `--live` for a dry run that writes nothing.

The secrets come from Key Vault `demi-kv-test`, secrets `track-client-secret` and `role-sync-client-secret`; never print or save them. `demi-run` supplies `COSMOS_ENDPOINT`. The script is on `main`, so use `/opt/eagle-demi` after `git pull --ff-only`. Without `WORKS_WRITE=true` the run reads Track and exits 0 but saves no works or staff.

```bash
scripts/demi-devbox.sh run --env test -- 'cd /opt/eagle-demi && git pull --ff-only && export KEYCLOAK_URL=https://test.loginproxy.gov.bc.ca/auth KEYCLOAK_REALM=eao-epic TRACK_API_BASE=https://epictrack-api-c8b80a-test.apps.gold.devops.gov.bc.ca TRACK_CLIENT_ID=demi-track-reader KEYCLOAK_ADMIN_CLIENT_ID=demi-role-sync WORKS_WRITE=true TRACK_WORKS_SYNC=true ASSESSMENT_PASS=true && TRACK_CLIENT_SECRET=$(az keyvault secret show --vault-name demi-kv-test -n track-client-secret --query value -o tsv) && KEYCLOAK_ADMIN_CLIENT_SECRET=$(az keyvault secret show --vault-name demi-kv-test -n role-sync-client-secret --query value -o tsv) && export TRACK_CLIENT_SECRET KEYCLOAK_ADMIN_CLIENT_SECRET && [ -n "$TRACK_CLIENT_SECRET" ] && [ -n "$KEYCLOAK_ADMIN_CLIENT_SECRET" ] || (exit 2) && { setsid nohup node src/scripts/sync-track-teams.js --live > /home/demi/track-teams-live.log 2>&1 < /dev/null & echo started; }'
scripts/demi-devbox.sh run --env test -- 'timeout 3300 bash -c "while pgrep -x node >/dev/null; do sleep 30; done"; grep -E "\[track-teams\] mode=|\[assessment-phases\] mode=" /home/demi/track-teams-live.log | tail -n 4'
```

Expect the `[track-teams] mode=live` line to show `failures=0` and `trackWorks` above 0, and the `[assessment-phases] mode=live` line to show `failures=0`. The assessment pass alone is `node src/scripts/date-assessment-phases.js --live` with the same exports.

Then check a project that Track holds, such as `5` (Angus), after the run from the timer or by hand. Its `phases`, `works` and the `trackWorkIds` of `assessments` are empty before the run and non-empty after it.

Measured 2026-10-29, Angus had 10 phases, 1 work and `trackWorkIds` `[[89]]`. Pacific Link is no check: its `trackProjectId` is null.

```bash
curl -s https://test.projects.eao.gov.bc.ca/demi/api/projects/5 | jq '{phases: (.phases | length), works: (.works | length), trackWorkIds: [.assessments[]?.trackWorkIds]}'
```

### 5. Public reads (S4)

Needs S3. This fills lists, organizations, notifications, updates, comment periods and comments, in that order ([[Public-Read-Backfill]]). The script adds and updates rows and never deletes.

Dry run first, which is the default:

```bash
scripts/demi-devbox.sh run --env test -- 'cd /home/demi/eagle-demi-keepids && EAGLE_API_BASE=https://projects.eao.gov.bc.ca/api/public timeout 3000 node src/scripts/seed-public-reads.js 2>&1 | tail -n 40'
```

Then the live run. A fresh `--state` file makes every stage run again; the default state file skips stages an earlier seed finished.

```bash
scripts/demi-devbox.sh run --env test -- 'cd /home/demi/eagle-demi-keepids && export EAGLE_API_BASE=https://projects.eao.gov.bc.ca/api/public && setsid nohup node src/scripts/seed-public-reads.js --live --state /home/demi/reseed.state.json > /home/demi/s4-live.log 2>&1 < /dev/null & echo started'
```

Expect each stage to be `finished`, which needs zero errors and zero drops. For a stage that dropped rows, write down each dropped row's parent id and why.

### 6. Objects (S5)

Needs S4. Downloads read objects from bucket `zdspnb` by `s3Key`.

This step counts the documents whose object is missing there and copies them from the prod bucket. Steps and flags: [[Bulk-Download-Operations]].

Run the dry run first. It stats the target bucket only, with no prod key. The keys for `zdspnb` come from Key Vault `demi-kv-test`, secrets `minio-access-key` and `minio-secret-key`, read inside the same command:

```bash
scripts/demi-devbox.sh run --env test -- 'cd /home/demi/eagle-demi-keepids && export MINIO_HOST=nrs.objectstore.gov.bc.ca MINIO_PORT=443 MINIO_USE_SSL=true MINIO_BUCKET_NAME=zdspnb MINIO_KEY_PREFIX= && MINIO_ACCESS_KEY=$(az keyvault secret show --vault-name demi-kv-test -n minio-access-key --query value -o tsv) && MINIO_SECRET_KEY=$(az keyvault secret show --vault-name demi-kv-test -n minio-secret-key --query value -o tsv) && export MINIO_ACCESS_KEY MINIO_SECRET_KEY && [ -n "$MINIO_SECRET_KEY" ] || (exit 3) && { setsid nohup node src/scripts/backfill-objects.js > /home/demi/s5-dry.log 2>&1 < /dev/null & echo started; }'
```

The scan of 62,000 keys takes about 20 minutes. Then read the summary:

```bash
scripts/demi-devbox.sh run --env test -- 'timeout 3300 bash -c "while pgrep -x node >/dev/null; do sleep 30; done"; tail -n 4 /home/demi/s5-dry.log'
```

Record `scanned`, `present`, `noKey`, `planned` and `failed`. Run this dry run again after S3 and S4. With `planned` at 0 there is nothing to copy, A3 is not needed, and the step ends here.

If `planned` is above 0, get A3. The operator stages the prod key from secret `nr-object-store-credential` (`6cdc9e-prod`) into `/home/demi/.minio-env` by hand, runs the probe, then the live copy, and deletes the file afterwards. Exit 0 from the probe means the key can read the prod bucket; anything else stops the step.

```bash
sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && node src/scripts/backfill-objects.js --probe'
sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && node src/scripts/backfill-objects.js --since 1970-01-01 --live'
```

Run the live command detached with a log, as [[Bulk-Download-Operations]] shows. The summary must show `failed=0`. Record `missingInSource`: those keys are absent from prod too.

### 7. Test-only residue (S6)

Needs S4 and A5. The seed never deletes updates, notifications, comment periods, lists, organizations or comments, so test-only rows stay on the demo site. List the ids of public rows that prod does not publish:

```bash
node scripts/reseed-public-check.js residue --out DIR --keep-ids scripts/reseed-keep-ids.txt
```

The tool exists only on branch `feat/reseed-tool`: run it from a checkout of that branch. It writes `residue.json`, `ids-updates.txt` and `ids-comment-periods.txt` to `DIR`, without the rows of keep-file projects.

Without that checkout, use curl: the loop reads pages from `pageNum=0` at `pageSize=100` until the ids collected equal `searchResultsTotal`. Test refuses a larger anonymous `pageSize` on `CommentPeriod`. The keep file does not apply, so the check below covers every row.

```bash
ids() {
  local p=0 t=1; : > "$3"
  while [ "$(sort -u "$3" | wc -l)" -lt "$t" ]; do
    t=$(curl -s "$1?dataset=$2&pageNum=$p&pageSize=100&fields=_id" | python3 -c "import sys,json;d=json.load(sys.stdin)[0];r=d['searchResults'];r or sys.exit(1);print(*[x['_id'] for x in r],sep='\\n',file=open(sys.argv[1],'a'));print(d['meta'][0]['searchResultsTotal'])" "$3") || return 1
    p=$((p+1))
  done
  sort -u "$3" -o "$3"
}
for ds in RecentActivity ProjectNotification CommentPeriod; do
  ids https://projects.eao.gov.bc.ca/api/public/search $ds prod-$ds.txt || break
  ids https://test.projects.eao.gov.bc.ca/demi-search/search $ds test-$ds.txt || break
  comm -13 prod-$ds.txt test-$ds.txt > test-only-$ds.txt
done
```

Before any delete, check that no list holds a row whose `projectId` is `eagle-6abf251529e23409d1307085`, or whose eagle id is `6abf251529e23409d1307085` or `6abf251329e23409d130707e`. Never delete those. `residue.json` has each row with its title.

Delete the listed updates with a staff token for test. `DELETE /updates/:id` archives the row. `DELETE /comment-periods/:id` is for staff and runs only on ids A5 confirms.

```bash
curl -s -X DELETE -H "Authorization: Bearer $STAFF_TOKEN" https://test.projects.eao.gov.bc.ca/demi/api/updates/<id>
curl -s -X DELETE -H "Authorization: Bearer $STAFF_TOKEN" https://test.projects.eao.gov.bc.ca/demi/api/comment-periods/<id>
```

Notifications, lists, organizations and comments have no delete route. Record them as known residue.

Whether `DELETE /comment-periods/:id` removes an Eagle-sourced period, or only native ones, is unchecked: try one id and read it back.

### 8. Optional enrichment (S7)

Needs S3 and A6. Four fields are written only by an eagle-api push: `proponentId`, `applicableRegulation`, `featuredDocuments` and `eaglePushedAt`. They are empty on projects that are absent from test DEMI before the seed.

This step fills them for chosen demo projects with `epic-backfill-projects.py` from the EPIC workspace scripts folder. It writes test Mongo, then test DEMI. Dry run first; it reads prod Mongo through `oc` and writes nothing:

```bash
python3 epic-backfill-projects.py --missing 2>&1 | tail -n 60
```

The output ends with `dry run; pass --apply to write`. Record the counts and project ids, and check that `6abf251529e23409d1307085` is not in the set. Then apply for the chosen ids, as the operator:

```bash
python3 epic-backfill-projects.py --apply <id> [<id> ...]
```

Then, from the test eagle-api pod, push those projects to DEMI:

```bash
node scripts/demi-repush.js --kinds project --concurrency 1 --ids-file <file> --live
```

The step is done when a demo project's decisions tab shows its regulation link and the overview shows featured documents.

### 9. Verify (S8)

Needs S5 and S6, S7 if it ran, and the check in step 4. Open `https://test.projects.eao.gov.bc.ca` with the access-gate key seeded. Prod serves a different front end, so "matches prod" means equal to its public API counts.

| Route | Check |
|---|---|
| `/` | The Updates feed holds prod's latest items and no test titles |
| `/projects`, `/projects-list` | Count equals prod's public Project count; list each difference by id with its cause |
| `/project-notifications`, `/pn/:projId` | One prod notification project opens with its documents |
| `/p/:projId/overview` | For 5 projects the business names, name, proponent and phase match prod, or differ by a Track test value |
| `/p/:projId/documents` | Count equals prod's count |
| `/p/:projId/updates`, `/p/:projId/engagement` | Match prod |
| `/p/:projId/decisions` | Regulation link present; empty for projects new to test unless S7 ran |
| `/p/:projId/cp/:commentPeriodId/details` | One prod comment period shows its public comments |
| `/search` | Finds a recent prod document by title |
| `/search/content` | Works only for documents extracted before the seed; write that scope in the demo notes (A8) |
| `/p/6abf251529e23409d1307085` | Pacific Link page renders: masthead, tabs, route map with corridors loaded. Unchanged from the S1 snapshot |

Also check these:

- Three single downloads return 200, including one document posted in prod after the last object backfill. One 2-document bulk download completes.
- Map pins render.
- `/health/search-schema` returns 200, `drift --env test` exits 0, and `/admin/index-progress` shows 0 failures.
- Pacific Link is in `/projects`, `/search` for "Pacific Link" finds it, and its short link resolves to the page. The short-link path is unchecked.
