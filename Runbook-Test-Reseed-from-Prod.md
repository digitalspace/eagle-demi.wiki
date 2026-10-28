# Runbook: re-seed test DEMI from prod

This runbook refills test DEMI (`demi-cosmos-test`) from the prod eagle-api public API and the Track test API, so the test eagle-public site shows prod-like projects for a public demo. The run reads only the public API and writes nothing to prod.

The test project Pacific Link must survive the run. It is test Mongo project `6abf251529e23409d1307085`, DEMI row `eagle-6abf251529e23409d1307085`, with a staging-only extended page. The seed flag `--keep-ids` keeps it: branch `feat-seed-keep-ids`, commit `9c50310b`, not yet on `main`.

## Status

The re-seed is on hold until the business gives a go. The dry runs are done (measured 2026-10-28), and nothing in test or prod changed.

Every live step waits for that go: S3 and later, and the merge of the `--keep-ids` change to `main`. Dry-run numbers are in [[#dry-run-results-2026-10-28]].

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
- `az login` is current. Without it `demi-devbox.sh drift` fails.
- Run the prod read off-hours. The seed reads the prod public API at up to 200 requests per minute, and prod limits per client IP, so only the devbox is throttled.
- Plan for about half a working day. Indexers catch up on a 5-minute schedule.

The `--keep-ids` change is a CLI flag with no runtime effect. A push to `main` still redeploys the test API and mints a release tag, so merge it before the freeze.

## Steps

Seed commands run on the devbox: [[Operating-DEMI-Data-Plane#reach-the-data-plane]]. The devbox `run` command never pulls the repo.

- Until the change is on `main`, use a second checkout of the branch at `/home/demi/eagle-demi-keepids`. The clone is `--depth 1`, so fetch the branch by name, then run `yarn install --frozen-lockfile`.
- After the merge, start the command with `git pull --ff-only` and use `/opt/eagle-demi`.

Every seed command sets `RECONCILE_LOG`. Without it the reconcile log goes to `/home`, which the `demi` user cannot write, and the run aborts.

The devbox shell has no app settings, so each command exports what it needs. The seed takes its Keycloak issuer from `KEYCLOAK_URL` and defaults to the dev realm, so without the test URL the Track token call returns 401. The object backfill defaults to `127.0.0.1:9000` unless the `MINIO_*` values are set.

Run all `demi-devbox.sh` commands from the `eagle-demi` repo as `scripts/demi-devbox.sh`.

### 1. Baseline (S1)

Record counts so you can compare after the run. Save everything to a scratch folder.

```bash
scripts/demi-devbox.sh drift --env test
curl -s https://test.projects.eao.gov.bc.ca/demi-projects/6abf251529e23409d1307085
curl -s https://test.projects.eao.gov.bc.ca/demi-search/config
```

Also record the per-container counts (a `COUNT` query per container through `demi-run`), `/admin/index-progress`, and the `/admin/reconcile` output. Save the Pacific Link row and the `EXTENDED_PROJECT_PAGES` value from the config.

Expect `drift` to exit 0 and the config value to be `{"6abf251529e23409d1307085": "pacific-link"}`. Stop if `drift` fails: fix the index first ([[Runbook-Search-Outage]]).

### 2. Seed dry run (S2)

The dry run reads prod and Track test, keeps Pacific Link and writes nothing. The Track secret comes from Key Vault `demi-kv-test`, secret `track-client-secret`; never print or save it.

The keep file lists Pacific Link's id. Add the id of any DEMI document whose `projectId` is `eagle-6abf251529e23409d1307085`; the baseline found none.

```bash
scripts/demi-devbox.sh run --env test -- 'cd /home/demi/eagle-demi-keepids && export RECONCILE_LOG=/home/demi/reconcile-s2.ndjson KEYCLOAK_URL=https://test.loginproxy.gov.bc.ca/auth KEYCLOAK_REALM=eao-epic EAGLE_API_BASE=https://projects.eao.gov.bc.ca/api/public TRACK_API_BASE=https://epictrack-api-c8b80a-test.apps.gold.devops.gov.bc.ca TRACK_CLIENT_ID=demi-track-reader && TRACK_CLIENT_SECRET=$(az keyvault secret show --vault-name demi-kv-test -n track-client-secret --query value -o tsv) && export TRACK_CLIENT_SECRET && [ -n "$TRACK_CLIENT_SECRET" ] || exit 2; printf "%s\n" 6abf251529e23409d1307085 > /home/demi/keep-ids.txt; setsid nohup node src/scripts/seed-nosql.js --reconcile --keep-ids /home/demi/keep-ids.txt > /home/demi/s2-dry.log 2>&1 < /dev/null & echo started'
```

The guard stops the run with exit 2 when the secret is empty. Without it the seed falls back to `src/data/track_projects_enriched.json` and logs nothing about it.

Check after about an hour. To wait inside one command, loop on `pgrep -x node`. Do not use `pgrep -f <script>` inside a `bash -c` that names the script: it matches itself and never exits.

```bash
scripts/demi-devbox.sh run --env test -- 'tail -n 5 /home/demi/s2-dry.log'
scripts/demi-devbox.sh run --env test -- 'grep -E "Track projects|wouldDelete|wouldKeep|kept|refused|VERIFICATION|reconcile:" /home/demi/s2-dry.log | tail -n 40'
```

Expect all of these:

- A `<n> Track projects` line where `n` is not 382. 382 is the snapshot file's length, so 382 means Track test was not read. A 401 in the log means the Keycloak exports are missing.
- No gate failure.
- `wouldDelete` per container is recorded. `6abf251529e23409d1307085` is in `wouldKeep` and not in `wouldDelete`.
- A ceiling refusal, if any, is recorded with the number it asks for.

The ceiling is `max(50, 2% of the container, --max-surplus)`. It counts kept rows, so a run that refuses needs `--max-surplus` of at least `wouldDelete + wouldKeep` for the larger container, and A2.

At the measured numbers no `--max-surplus` is needed. Rerun S2 just before S3, because a prod change can move them.

Stop if the log shows no Track count, a gate failure, or Pacific Link in `wouldDelete`. Also check that the registry built from Track test has no row whose `epic_guid` is the Pacific Link id. If one exists, A9 decides.

### 3. Seed live (S3)

Needs S2, A1, A4 and A9, and A2 only when S2 refused. Use the S2 command with these changes: log names `s3-live`, and the node line becomes:

```bash
RECONCILE_LOG=/home/demi/reconcile-s3.ndjson node src/scripts/seed-nosql.js --reconcile --live --keep-ids /home/demi/keep-ids.txt > /home/demi/s3-live.log 2>&1
```

Keep the exports, the secret read and the guard from S2. Add `--max-surplus <n>` only when S2 refused, with the A2 value. Expect these:

- `failures` is empty and the Track count is not 382.
- The reconcile log lists the Pacific Link id as `kept`.
- `/demi-projects/6abf251529e23409d1307085` still returns `tags`.

Record the reconcile log path. Stop on any failure: a run that refuses over the ceiling deleted nothing. See [[#roll-back-and-recover]].

### 4. Public reads (S4)

Needs S3. This fills lists, organizations, notifications, updates, comment periods and comments, in that order ([[Public-Read-Backfill]]). The script adds and updates rows and never deletes.

Dry run first, which is the default:

```bash
scripts/demi-devbox.sh run --env test -- 'cd /home/demi/eagle-demi-keepids && EAGLE_API_BASE=https://projects.eao.gov.bc.ca/api/public timeout 3000 node src/scripts/seed-public-reads.js 2>&1 | tail -n 40'
```

Then the live run. A fresh `--state` file makes every stage run again; the default state file skips stages an earlier seed finished.

```bash
scripts/demi-devbox.sh run --env test -- 'cd /home/demi/eagle-demi-keepids && export EAGLE_API_BASE=https://projects.eao.gov.bc.ca/api/public && setsid nohup node src/scripts/seed-public-reads.js --live --state /home/demi/reseed.state.json > /home/demi/s4-live.log 2>&1 < /dev/null & echo started'
```

Expect each stage to be `finished`. A stage finishes only with zero errors and zero drops. For a stage that dropped rows, write down each dropped row's parent id and why it was dropped.

### 5. Objects (S5)

Needs S4. Downloads read objects from bucket `zdspnb` by `s3Key`.

This step counts the documents whose object is missing there and, if any are, copies them from the prod bucket. Full steps and flags are in [[Bulk-Download-Operations]].

Run the dry run first. It stats the target bucket only and needs no prod key. The keys for `zdspnb` come from Key Vault `demi-kv-test`, secrets `minio-access-key` and `minio-secret-key`, read inside the same command:

```bash
scripts/demi-devbox.sh run --env test -- 'cd /home/demi/eagle-demi-keepids && export MINIO_HOST=nrs.objectstore.gov.bc.ca MINIO_PORT=443 MINIO_USE_SSL=true MINIO_BUCKET_NAME=zdspnb MINIO_KEY_PREFIX= && MINIO_ACCESS_KEY=$(az keyvault secret show --vault-name demi-kv-test -n minio-access-key --query value -o tsv) && MINIO_SECRET_KEY=$(az keyvault secret show --vault-name demi-kv-test -n minio-secret-key --query value -o tsv) && export MINIO_ACCESS_KEY MINIO_SECRET_KEY && [ -n "$MINIO_SECRET_KEY" ] || exit 3; setsid nohup node src/scripts/backfill-objects.js > /home/demi/s5-dry.log 2>&1 < /dev/null & echo started'
```

The scan takes about 20 minutes for 62,000 keys. Wait, then read the summary:

```bash
scripts/demi-devbox.sh run --env test -- 'timeout 3300 bash -c "while pgrep -x node >/dev/null; do sleep 30; done"; tail -n 4 /home/demi/s5-dry.log'
```

Record `scanned`, `present`, `noKey`, `missing` and `failed`. Run this dry run again after the live seed (S3 and S4). With `missing` at 0 there is nothing to copy, A3 is not needed, and the step ends here.

If `missing` is above 0, get A3. The operator stages the prod key from secret `nr-object-store-credential` (`6cdc9e-prod`) into `/home/demi/.minio-env` by hand, runs the probe, then the live copy, and deletes the file afterwards. Exit 0 from the probe means the key can read the prod bucket; anything else stops the step.

```bash
sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && node src/scripts/backfill-objects.js --probe'
sudo -u demi /usr/local/bin/demi-run 'cd /opt/eagle-demi && set -a && . /home/demi/.minio-env && set +a && node src/scripts/backfill-objects.js --since 1970-01-01 --live'
```

Run the live command detached with a log, as the Bulk Download page shows. The summary must show `failed=0`. Record `missingInSource`: those keys are absent from prod too.

### 6. Test-only residue (S6)

Needs S4 and A5. The seed never deletes updates, notifications, comment periods, lists, organizations or comments, so test-only rows stay on the demo site. First list the ids of public rows that prod does not publish:

```bash
for ds in RecentActivity ProjectNotification CommentPeriod; do
  curl -s "https://projects.eao.gov.bc.ca/api/public/search?dataset=$ds&pageSize=5000&fields=_id" | python3 -c "import sys,json;d=json.load(sys.stdin);r=d[0]['searchResults'] if isinstance(d,list) else d.get('searchResults',[]);[print(x['_id']) for x in r]" | sort -u > prod-$ds.txt
  curl -s "https://test.projects.eao.gov.bc.ca/demi-search/search?dataset=$ds&pageSize=5000&fields=_id" | python3 -c "import sys,json;d=json.load(sys.stdin);r=d[0]['searchResults'] if isinstance(d,list) else d.get('searchResults',[]);[print(x['_id']) for x in r]" | sort -u > test-$ds.txt
  comm -13 prod-$ds.txt test-$ds.txt > test-only-$ds.txt
done
wc -l test-only-*.txt
```

Before any delete, remove from every list a row whose `projectId` is `eagle-6abf251529e23409d1307085`, or whose eagle id is `6abf251529e23409d1307085` or `6abf251329e23409d130707e`. Never delete those. Save the lists with titles.

Delete the listed updates with a staff token for test. `DELETE /updates/:id` archives the row. `DELETE /comment-periods/:id` is for staff and runs only on ids A5 confirms.

```bash
curl -s -X DELETE -H "Authorization: Bearer $STAFF_TOKEN" https://test.projects.eao.gov.bc.ca/demi/api/updates/<id>
curl -s -X DELETE -H "Authorization: Bearer $STAFF_TOKEN" https://test.projects.eao.gov.bc.ca/demi/api/comment-periods/<id>
```

Notifications, lists, organizations and comments have no delete route. Record them as known residue.

Expect `/demi/api/updates/feed` on test to return no row from the test-only list, and the home page `/` to show no test titles. Whether `DELETE /comment-periods/:id` removes an Eagle-sourced period, or only native ones, is unchecked: try one id and read it back.

### 7. Optional enrichment (S7)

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

### 8. Verify (S8)

Needs S5 and S6, and S7 if it ran. Open `https://test.projects.eao.gov.bc.ca` with the access-gate key seeded. Prod serves a different front end, so "matches prod" means equal to the prod public API counts at `https://projects.eao.gov.bc.ca/api/public/search`.

| Route | Check |
|---|---|
| `/` | The Updates feed holds prod's latest items and no test titles |
| `/projects`, `/projects-list` | Count equals prod's public Project count; list each difference by id with its cause |
| `/project-notifications`, `/pn/:projId` | One prod notification project opens with its documents |
| `/p/:projId/overview` | For 5 projects the business names, name, proponent and phase match prod, or the difference is a Track test value |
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

## Dry-run results 2026-10-28

Measured on test with no write to test or prod.

### S1 baseline

| Item | Value |
|---|---|
| Cosmos projects | 415 (Track 387, Eagle 28) |
| Cosmos documents | 62,326 |
| Comment periods, updates, notifications, lists | 166, 2,061, 17, 954 |
| Comments, chunks, boundaries, project summaries | 8,380, 2,159,131, 281, 411 |
| Public view (test) | projects 371, documents 61,647, comment periods 146, updates 662, notifications 13, lists 218, comments 7,560 |
| Index progress | chunks, documents, projects all 100 |
| `/health/search-schema` | 200, 5 indexes ok, 0 failures |
| `/health/search-data` | 503: `projects.currentPhaseNameId` and `projects.eacDecisionId` each 1 over max 0 (found before any change) |
| Pacific Link | Row served (5,259 bytes); `EXTENDED_PROJECT_PAGES` holds its id; 0 documents in Cosmos and in public reads |

`drift` was not run: the `az` Graph token had expired.

The first reconcile dry run read test eagle-api, not prod, so it shows only the ceiling at work.

- Documents: 62,326 in Cosmos, 55,824 fetched, `wouldDelete` 6,502.
- The ceiling is 1,247 (2% of 62,326), so a live run would have refused.
- It logged 382 Track projects, the snapshot count.
- The projects stage was not reached. The run aborted opening its log under `/home`, which is why every command above sets `RECONCILE_LOG`.

### S6 residue

Public rows on test that prod does not publish, from the two public APIs:

| Dataset | Prod | Test | Test only |
|---|---|---|---|
| RecentActivity (updates) | 1,159 | 662 | 20 |
| ProjectNotification | 18 | 13 | 7 |
| CommentPeriod | 144 | 157 | 47 |

The dataset for updates is `RecentActivity`. `Update` returns 0 rows on prod.

### S7 result

Prod has 359 public projects and test has 371. One prod project is missing from test: id `6aa1ab3bf51baaf88feaa894`, Berg Copper. Thirteen test projects are not in prod, including Pacific Link.

The enrichment dry run reported 1 project, 3 organizations, 1 CommentPeriod and 2 RecentActivity, all for Berg Copper, then `dry run; pass --apply to write`. Pacific Link is not in the set.

### S2, S4, S5

Measured on the devbox against the prod public API and Track test. Nothing was written.

**S2, seed dry run.** The run exited 0 and verification passed. It read 386 Track projects (the live feed, not the 382 snapshot) and refused nothing.

| Item | Value |
|---|---|
| Documents in Cosmos | 62,326 |
| Documents `wouldDelete` | 751 (ceiling 1,247, so no `--max-surplus`) |
| Eagle project rows in Cosmos | 28, of which 18 are not in the fetch |
| Projects `wouldDelete` | 17 |
| Projects `wouldKeep` | `eagle-6abf251529e23409d1307085` (Pacific Link) |
| Built projects | 397 (Track 386, Eagle 359, matched 348, Track only without guid 32, Track only with dangling guid 6, Eagle only 11) |
| Documents | 61,767 fetched, 61,747 built, 81 parented by notification, 20 dropped as unresolvable (4 unresolved parent refs) |

The project ceiling is 50, because 2% of 28 is below the floor of 50. Seventeen to delete and one kept stay under it.

**S4, public-reads dry run.** The run exited 0 with no errors and read prod. Each stage would write exactly what it fetched, and no stage was skipped as already done.

| Stage | Fetched and would write |
|---|---|
| lists | 218 |
| organizations | 816 |
| notifications | 18 |
| updates | 1,159 |
| commentPeriods | 144 |
| comments | 7,610 (45 skipped) |

The script prints no project or document counts; those belong to S2.

**S5, object dry run.** It scanned 62,326 keys: all present, `noKey` 0, `missing` 0, `failed` 0.

Nothing needs copying for the current test corpus. Run it again after the live seed before deciding on the prod key.

## Roll back and recover

Take the snapshot in step 1 first. It is the only record of the starting state: counts per container, `/admin/reconcile`, `/admin/index-progress`, and each run's `reconcile-<ts>.ndjson`, which holds ids only.

| Failure | Action |
|---|---|
| S2 or S3 refuses over the ceiling | Nothing was deleted. Read the numbers in the log, get A2, rerun with the larger `--max-surplus` |
| Track count is 382 | The Track secret or exports did not reach the run. Fix them and rerun; do not go live |
| Prod public read blocked | The operator runs the command by hand from their own shell |
| Secret read fails on the devbox | The devbox identity has Key Vault Secrets User on `demi-kv-test`. If the read still fails, the operator supplies the value |
| Pacific Link missing after S3 | Push it back with `demi-repush --kinds project`, then restore its DEMI-only `tags` and short-link fields from the S1 row. This is the fallback, not a plan |
| Rows seeded from prod need undoing | Rerun `seed-nosql.js` and `seed-public-reads.js` with `EAGLE_API_BASE` set to test eagle-api |
| Chunks purged by S3 are needed back | Only an Azure support restore brings them back |
| S5 copied wrong objects | Nothing to undo. The step only adds objects |

The Cosmos account uses periodic backup: every 4 hours, kept 8 hours. A restore needs an Azure support ticket, so open it within 8 hours of S3. A test eagle-api push after the seed silently reverts rows to test values, which is why the freeze matters.
