# ADR-012: A second config document for the public site

## Status

Accepted.

## Context

`GET /config` serves DEMI's own frontend: it reads the `config` container's one document, overlays
it on app settings, and degrades to app settings alone when the document is missing or Cosmos is
unreachable. Its `OVERRIDABLE_KEYS` (`ENVIRONMENT`, `KEYCLOAK_*`, `BANNER_COLOUR`, `USE_MOCK_DATA`)
are DEMI's own settings, not eagle-public's.

eagle-public boots from eagle-api's `GET /api/config`, backed by eagle-api's own MongoDB `Config`
document. eagle-api has no Config write controller — that document is edited in Mongo by hand — so
there is nothing to push from eagle-api into DEMI the way projects and documents push. Adding a
write controller to eagle-api for this would be a bigger surface than the problem: one document,
edited a handful of times a year.

## Decision

Seed a second item, `id: 'public'`, into the same `config` container, from a devbox script that
reads eagle-api's live `/api/config` and writes the allowlisted keys. `GET /config/public` serves
it. No push, no admin UI, no write-back into eagle-api's Mongo.

eagle-api's Mongo `Config` document stays the source of truth and the kill switch for both
`ACCESS_GATE` and the search backend. This document is a seeded copy, current as of the last run of
`src/scripts/seed-public-config.js` (see [[Seeding]]). Editing the Mongo document does not update
this copy; `epic_config_check` reports the resulting drift, it does not fix it.

**`/config/public` fails closed, the opposite of `/config`.** A missing or unreadable document
answers `503` with `Cache-Control: no-store` rather than defaulting, because a defaulted payload
would serve `ACCESS_GATE: false` and open eagle-public's access curtain — the wrong direction to
fail in. `/config` degrades to app settings because there both was already a document-free answer,
answered a private admin app, and the app settings are DEMI's own real values. Neither is true here:
there is no meaningful default `ACCESS_GATE`, and the caller is the public internet.

**`/config/public` sits outside the ACL and the entity catalog**, for the reason `/config` and
`apikeys` already do: both endpoints are unauthenticated by design, so there is no visibility
predicate to compose and no `read[]` to check. What gates a public, unauthenticated payload is the
controller's key allowlist (`PUBLIC_KEYS`) rather than a permission field — a key reaches an
anonymous caller only once it is added to that list, not merely once it is written into the
document.

**`PUBLIC_KEYS` is its own list, not a slice of `OVERRIDABLE_KEYS`.** The two documents answer
different frontends with different key sets; sharing a list would let a key meant for the DEMI
admin console become public because the lists were merged.

## Consequences

- eagle-public gains a second config source (`CONFIG_PATH`, see eagle-public's `Configuration
  Management` wiki page) that it tries before falling back to `/api/config`, never in place of it.
- A hand edit to eagle-api's Mongo `Config` document is invisible here until the seed script runs
  again. `epic_config_check` is the only thing watching for that drift.
- The `config` container holds two items with different failure behaviour on the same read path; a
  third audience needs its own item and its own allowlist, not a branch on either existing one.
- No bicep change: the container already partitions by `/id`, and a second item under an existing
  partition key needs no schema change.

## See also

- [[Seeding]] — the `db:seed-public-config` command and the re-seed rule
- [[Connecting-an-Application-to-DEMI]] — reading `/config/public` with no credential
- [ADR-004: Read ACL Authorization Model](ADR-004-Read-ACL-Authorization-Model) — why this route
  composes neither `visibilityFor()` nor `systemAccess()`
- [ADR-011: Public Read Surface](ADR-011-Public-Read-Surface) — the other reads eagle-public takes
  from DEMI, and why configuration itself was set aside there
