# Seeding

How the Cosmos containers are filled from Track and Eagle. The merged registry those sources produce
is described in [[Architecture]]; which id means what is [[Identity-Model]].

## Running a seed

`src/seed/sources.js` holds all I/O, `src/seed/transform.js` is pure, and
`src/scripts/seed-nosql.js` orchestrates. It reads eagle-api's **public** HTTP API at `EAGLE_API_BASE`,
not Mongo, keeps no cursor and is invoked by no workflow. It preserves extraction state, so a re-run
does not orphan chunks.

A seed or push carries a raised `parentFieldsPending` flag and its token as stored, because the in-flight re-stamp's clear is guarded on that token.

```
node src/scripts/seed-nosql.js [--live] [--only projects,documents,boundaries]
                               [--limit-documents N] [--reconcile] [--max-surplus N]
                               [--keep-ids FILE] [--summary FILE]
```

`--keep-ids FILE` and `--summary FILE` exist only on eagle-demi branch `feat/reseed-tool`.

`--keep-ids FILE` spares the rows it lists, one id per line with `#` comments. A listed project's documents are spared with it, and the flag needs `--reconcile`.

`--summary FILE` writes a compact JSON verdict on every exit path: failures, Track source, reconcile counts and the keep report. A wrapper gates on it instead of the log.

A run is dry by default and `--live` writes. The gates run in both modes, so a dry run is a real
pre-flight check.

Order is forced. Projects go first, because only the merged registry supplies the canonical project
id that partitions every other container. `--only` still builds the registry when projects are not
written. A stale index would misfile documents.

The seed keeps DEMI-created projects whole ([[Architecture]]). A dry run without `COSMOS_ENDPOINT`
reads no native rows and warns. A run reports each of these conflicts as a failure, and `--live`
stops before writing:

- A Track row names an Eagle id held by a native row that sync-out did not mint.
- Two native rows hold one Eagle id.
- A Track row with a native row's id has an `epic_guid` that differs from the native row's Eagle id,
  including a native row with none.

Cosmos is behind a private endpoint, so a full seed runs on the devbox VM, detached with a log file,
because a 60k-document run outlasts one run-command invocation. See
[[Operating-DEMI-Data-Plane#reach-the-data-plane]].

## Seeding the public config document

`GET /config/public` serves eagle-public's runtime configuration from the `config` container's
`id: 'public'` item. Its own script fills it, separate from `seed-nosql.js`:

```
npm run db:seed-public-config             # dry run, prints what would be written
npm run db:seed-public-config -- --live   # write it
npm run db:seed-public-config -- --live --force   # overwrite an existing document
```

It reads eagle-api's live `GET /api/config` (the URL defaults per `ENVIRONMENT`, overridable with
`EAGLE_CONFIG_URL`), keeps only the keys that `pickPublicKeys` passes, the `PUBLIC_KEYS` allowlist in `src/domain/public-config.js`, and
upserts them as the `public` item. Reading the live answer, not a hand-kept key list, keeps parity with
eagle-api. A malformed `EXTENDED_PROJECT_PAGES` is dropped with a warning.

It runs on the devbox like every Cosmos script.

**This is the bootstrap, not the sync.** eagle-api pushes every `/api/config` payload change to
`PUT /eagle/config/public` itself ([[ADR-012-Public-Config-Surface]]). Run the script to create the
`public` item before the first push, or to force it back to eagle-api's live payload.

## Reconciling upstream deletes

`--reconcile` also deletes the rows the fetch did not produce, through the helpers the DELETE
controllers use, which is how a hard delete in Eagle is noticed ([[Sync-Architecture]]). It needs both
the `projects` and `documents` stages and refuses to run with `--limit-documents` or without
`COSMOS_ENDPOINT`. It stops before deleting anything when one container would lose more than the
surplus ceiling, `max(50, 2% of the rows, --max-surplus N)`, and logs removed rows to
`reconcile-<timestamp>.ndjson`.

To re-seed test DEMI from prod for a demo, follow [[Runbook-Test-Reseed-from-Prod]].

## Source facts the transform encodes

| Finding | Consequence |
|---|---|
| `s3Key` is null on every Eagle document; `internalURL` holds the key | Reading `s3Key` would seed the whole corpus with no downloadable file |
| `isPublished` is true on only 66% of documents that are unambiguously public by `read[]` | `isPublished` is derived from `read[]`, never copied. Copying it would hide a third of the corpus |
| `internalSize` is a number or a numeric string | Coerced through `toNumber` |
| `contentExtracted` is true on 99% upstream, but a fresh DEMI has no chunk data | Reset to false |
| A small share of documents reference a project absent from the public list | Dropped and counted; a silent drop looks like a complete corpus |
| Eagle's API caps `pageSize` at 100 regardless of what is requested | Asking for 1000 silently reads a tenth of the data while appearing to work |
| Eagle `type`, `milestone` and `projectPhase` are ObjectId refs into a 213-item `List` | Resolved to labels at seed time; an unresolvable ref keeps its raw value rather than becoming null. The List ObjectId stays beside the label, because eagle-public's filter panel sends ObjectIds and a label-only row matches nothing |
| Full-resolution district geometry comes near the 2 MB Cosmos item cap | Boundaries store simplified geometry only; the frontend ships its own full GeoJSON |

## Streaming

Documents stream rather than accumulate. `fetchAllPages({accumulate: false})` never builds the array,
and the orchestrator buffers per project and flushes at `FLUSH_THRESHOLD = 100`, the Cosmos bulk limit,
so a full buffer is one request. The page handler is awaited; without that the flush-per-page
backpressure disappears and memory grows unbounded, which a test asserts.

Progress reports per page, not per dataset, because a per-dataset callback is silent for about twenty
minutes and looks like a hung process.

## Safety gates

- `fetchAllPages` throws on a short count, because a partial page from a mid-run upstream hiccup would
  read as end-of-data and quietly seed tens of thousands fewer documents.
- An unexpected response envelope throws rather than reading as zero results and seeding an empty
  database.
- The seed exits non-zero on: a synthetic `trackProjectId >= 8,000,000`, more than 20 duplicate
  project names, duplicate ids, any item with no `read[]`, any item with no partition key,
  `isPublished` out of step with `read[]`, and any document that is public under a non-public project.
- `items.bulk` is chunked at 100 inside `src/db/cosmos-nosql.js`, not at the call sites. Cosmos rejects
  more, and a caller that forgot would fail only on the large projects.

Projects are never created from a compliance or notification feed. Only rows whose parent reference
resolves to a project already in the registry are ingested, and the synthetic-id and duplicate-name
gates make the alternative fail loudly.

## See also

- [[Architecture]] — the merged registry, containers and authorization
- [[Sync-Architecture]] — how records arrive between seeds
- [[Environment-Reality-and-Operational-Gotchas]] — running against a private-endpoint environment
