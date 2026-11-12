# ADR-009: Track feed into DEMI

## Status

Accepted 2026-10-16.

## Context

Track (`epictrack-api`) owns the master project registry, and the Track project id is the master
project id across EPIC. A DEMI project's `id` is its `trackProjectId` verbatim, and `createProject`
refuses a project without one.

DEMI had no live connection to Track. Its Track dataset was a checked-in file,
`src/data/track_projects_enriched.json` (382 records), read off disk by `src/seed/sources.js`.

A project created, renamed, re-phased or withdrawn in Track after the snapshot stayed invisible to
DEMI, which serves eagle-public's search. The rule is fail-closed, so the symptom was absence, not
error: a new project never appeared and nothing logged it.

Track runs in the Gold namespaces `c8b80a-{dev,test,prod}`. The API is
`https://epictrack-api-c8b80a-<env>.apps.gold.devops.gov.bc.ca`. `/ops/healthz` is the
unauthenticated liveness path, and every `/api/v1` route answers 500, not 401, to a missing or bad
token. The `c72cba-*` hostnames answer 503; use `c8b80a-*`.

## Decision

DEMI pulls from Track (option A). Track also sends each change to the `/track` routes
([[Sync-Architecture]] under "Track push"), and does not call `PUT /api/projects/<trackProjectId>`.

- **Timers.** `syncTrackProjects` polls `GET /api/v1/projects` every five minutes. The nightly
  `syncTrackTeams` repeats the mirror with link heal and work phases. Both are in
  [[Sync-Architecture]] under "The Track side".
- **Credential.** DEMI signs in to Track with a service-account client, not a person's token.
- **Contract.** DEMI treats the endpoint as unpaginated and reads `epic_guid` per project.
- **Works.** The nightly run can also mirror each project's Track works and milestones into `works[]`.
  It is off unless `TRACK_WORKS_SYNC` is `true`, and it is off by default in every environment.
- **Deletes.** Track offers no tombstone, so DEMI infers a delete only from absence.
- **Out of scope.** Nothing in DEMI writes to Track, and DEMI needs no Track database access. A lag
  of minutes is fine; months is not.

## Consequences

- Master ids follow Track within five minutes.
- The feed makes absence observable. A DEMI project missing from Track's list is counted as `orphaned`
  and retained, never deleted. An Eagle project with no Track row is retained and flagged.
- `src/data/track_projects_enriched.json` is the seed's offline fallback only.
- The feed adds two scheduled jobs and a Track client credential to rotate.
- The works mirror copies 11 of Track's work types (ids 1, 2, 3, 5, 6, 7, 9, 10, 11, 15, 16) and only
  the contract keys. Staff text (notes, reason, decision maker) is never stored, and `HIDDEN` events
  are dropped. Rules and read list: [[Sync-Architecture]] under "Track works".
- The works pull reads phases per work, events per phase and outcome names per event configuration.
  A test dry run read 106 projects and 155 works in 1,305 requests and 25 s with 0 failures (measured 2026-10-27
  on test).
- The works pull has a 10 minute budget inside the 30 minute Function cap. Projects it does not reach
  keep their stored works.

## Alternatives rejected

- **Track pushes to DEMI (option B).** Track would call `PUT /api/projects/<trackProjectId>` on
  create, update and delete, which costs DEMI nothing new but turns a missed call into a silent gap.
  The route is write-gated ([[Connecting-an-Application-to-DEMI]]).

## See also

- [[Sync-Architecture]] — every sync path
- [[Identity-Model]] — which id means what, and the Eagle-only project rule
- [[Connecting-an-Application-to-DEMI]] — how DEMI issues a service key
