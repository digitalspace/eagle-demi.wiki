# ADR-012: A second config document for the public site

## Status

Accepted.

## Context

`GET /config` serves DEMI's own frontend: it reads the `config` container's one document, overlays
it on app settings, and degrades to app settings alone when the document is missing or Cosmos is
unreachable. Its `OVERRIDABLE_KEYS` (`ENVIRONMENT`, `KEYCLOAK_*`, `BANNER_COLOUR`, `USE_MOCK_DATA`)
are DEMI's own settings, not eagle-public's.

A stored boolean such as `KEYCLOAK_ENABLED` overrides the app setting only when it is a real
boolean. That avoids the Bicep `string(bool)` trap, which emits `True` where code compares against `true`.

eagle-api serves eagle-public's configuration from `GET /api/config`, backed by its own MongoDB
`Config` document. eagle-api has no Config write controller, so that document is edited in Mongo by
hand. There is no write to hang a push handler off, unlike projects and documents.

## Decision

Seed a second item, `id: 'public'`, into the same `config` container. `GET /config/public` serves
it, unauthenticated like `/config`. `PUT /eagle/config/public` writes it, on the authenticated write
chain like every other eagle-api push.

The `PUT` body is the bare eagle-api config, not a `{ doc }` envelope. A body without a non-empty
`ENVIRONMENT`, or with a non-boolean `ACCESS_GATE`, is a 400: those two keys name the environment
and decide whether the gate is on. Only `PUBLIC_KEYS` are stored.

eagle-api keeps the item current. `GET /api/config` compares the payload it is about to serve with
the last one it sent. It calls `PUT /eagle/config/public` when they differ, including on the first
read after the pod starts. The push is fire-and-forget and retried on a later read if DEMI rejects
it.

The read path is the only hook available, since Config has no write controller.

The devbox script `src/scripts/seed-public-config.js` reads eagle-api's live `/api/config` and
writes the allowlisted keys directly. It is the bootstrap, run before the first push creates the
document, and the manual override that forces the copy back to eagle-api's live payload. See
[[Seeding]] for the command.

eagle-api's Mongo `Config` document stays the source of truth for `ACCESS_GATE` and the search
backend, and this copy follows it automatically. eagle-public reads only the DEMI copy
([[ADR-011-Public-Read-Surface]]).

**`/config/public` fails closed, the opposite of `/config`.** A missing or unreadable document
answers `503` with `Cache-Control: no-store` rather than defaulting. A default would serve
`ACCESS_GATE: false` and open eagle-public's access curtain.

`/config` degrades to app settings because it answers the private DEMI frontend and the settings are
DEMI's own real values. Neither holds here: there is no meaningful default `ACCESS_GATE`, and the
caller is the public internet.

**`/config/public` sits outside the ACL and the entity catalog**, as `/config` and `apikeys` do:
both endpoints are unauthenticated by design, so there is no visibility predicate to compose and no
`read[]` to check.

The `PUBLIC_KEYS` allowlist in `src/domain/public-config.js` gates the payload: a key reaches an anonymous caller
only once it is on that list, not merely once it is in the document. A shape check can also drop an
allowlisted key (`EXTENDED_PROJECT_PAGES`), on the push, the seeder and the GET alike.

**`PUBLIC_KEYS` is its own list, not a slice of `OVERRIDABLE_KEYS`.** The two documents answer
different frontends with different key sets, and a shared list would let a key meant for the DEMI
frontend become public. It is eagle-api's `PUBLIC_KEYS` minus `KEYCLOAK_*` and
`CENTRE_API_URL`, which are admin only, and minus `ANALYTICS_API_URL`, a fixed shim for an old
Angular build.

## Consequences

- eagle-public boots from this copy alone (`CONFIG_PATH`, default `/demi-search/config`); it has no
  fallback to `/api/config`.
- The push rides `GET /api/config`, so the copy only follows changes a request surfaces. A pod that
  receives no read after a Mongo edit holds a stale copy in DEMI until one arrives.
- The `config` container holds two items with different failure behaviour on the same read path. A
  third audience needs its own item and its own allowlist, not a branch on either existing one.
- No bicep change: the container partitions by `/id`, so a second item needs no schema change.

## See also

- [[Seeding]] — the `db:seed-public-config` bootstrap command
- [[Connecting-an-Application-to-DEMI]] — reading `/config/public` with no credential
- [ADR-004: Read ACL Authorization Model](ADR-004-Read-ACL-Authorization-Model) — why this route
  composes neither `visibilityFor()` nor `systemAccess()`
- [[ADR-011-Public-Read-Surface]] — the other reads eagle-public takes from DEMI
