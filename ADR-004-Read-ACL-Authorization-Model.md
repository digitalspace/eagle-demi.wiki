# ADR-004: Read ACL Authorization Model

## Status

**Accepted** — implemented 2026-07-29, deployed to dev.

## Context

An audit of DEMI's authentication and permissions found that **no visibility gating was
actually executing**. The symptom that prompted the audit was benign-looking: the project
list was identical in the public and EPIC Staff views.

The cause was structural.

`src/db/cosmos.js` presented a Cosmos-SQL-shaped interface over the MongoDB driver.
`BaseRepository.find()` concatenated a `WHERE` clause into a SQL string, and
`queryContainer` then "translated" it by substring matching. It recognised exactly one
predicate — `sources.track` — plus a small whitelist of named parameters. **Everything else
was silently discarded**, leaving `filter = {}`.

So every gating clause in the codebase was dead code:

| Location | Intended clause | What reached the database |
|---|---|---|
| `controllers/search.js` | `c.isPublished = true` | *(nothing)* |
| `controllers/project.js` | `NOT IS_DEFINED(c.isPublished) OR c.isPublished = true` | *(nothing)* |
| `controllers/document.js` | `c.isPublished = true` | *(nothing)* |
| `controllers/record.js` | `c.isPublished = true` | *(nothing)* |

The controllers read as if they enforced access control. Anonymous callers received entire
collections. Nothing errored, and no log recorded it — the worst failure mode available:
**silent fail-open**.

Two further problems compounded it:

1. Even had the translator worked, `getUserAccessContext` hardcoded `cosmosWhere` to
   `'c.isPublished = true'` for *every* JWT caller. Only the Typesense filter widened with
   roles, so the two search backends disagreed about what a caller could see, and an admin
   browsing (no keywords → Cosmos path) could never see unpublished records.
2. `countContainer` ignored the filter entirely, so pagination totals leaked the true size
   of collections the caller could not read.

## Decision

**Adopt the `read[]` ACL model already proven in `eagle-api` and `eagle-typesense`, and
route every read through a single visibility helper.**

### 1. `read[]` is authoritative; `isPublished` is a mirror

Records carry a `read[]` array of role names. A record is visible when `read[]` intersects
the caller's roles. This matches `eagle-api`'s schemas (`api/helpers/models/document.js`,
`project.js`) and lets `eagle-typesense`'s `extractRoles` consume DEMI records directly.

`isPublished` is retained as a convenience mirror, exactly as `eagle-api` does in
`api/helpers/actions.js` — publishing sets `isPublished: true` *and* pushes `'public'` into
`read[]`.

### 2. One helper, `src/helpers/access.js`

```js
rolesFor(req)              // ['public'] + verified realm_access.roles — never from headers
readFilter(roles)          // the MongoDB visibility filter for those roles
withReadFilter(roles, ...) // combines visibility with caller criteria using $and
canRead(doc, roles)        // for point reads (findById) that bypass the query filter
```

`readFilter` resolves in three tiers:

1. `read[]` intersects the caller's roles → visible
2. no `read[]`, but `isPublished === true` → visible
3. **legacy:** no `read[]` and no `isPublished` field → visible

Tier 3 exists only because rows predating this ADR carry neither marker and were already
served publicly. Encoding them as public preserves the status quo rather than blanking the
public site. It is deliberately narrow — an explicit `isPublished: false` is never matched,
and every write path sets `read[]` explicitly, so no new row can land in tier 3.

> **Correction (2026-07-29):** when first published, this ADR claimed every write path set
> `read[]`. That was wrong — `extractDocument` (the intake upload) set only `isPublished` and
> no ACL, and skipped the parent-project constraint, so an uploaded file could be published
> under a private project. Both document write paths now share `resolveDocumentAcl()` in
> `src/controllers/document.js`, covered by regression tests. The lesson: a claim of the form
> "every path does X" needs a test that fails when a path doesn't, not just review.

Run `src/scripts/backfill-read-acl.js` per environment, then delete tier 3. Cosmos is behind
a private endpoint, so run it inside the network (the app's Kudu console or Cloud Shell).

Privileged roles (`sysadmin`, `staff`, `demi-admin`) receive `{}` — an unfiltered read.
This is not a bypass branch bolted onto the filter; it is the same code path returning a
wider filter, mirroring how `eagle-api` mints Typesense scoped keys.

### 3. The query layer takes MongoDB filters and fails closed

The SQL-string interface is gone. `BaseRepository.find/findOne/countDocuments` and
`queryContainer/countContainer` accept a MongoDB filter object. Anything else — a string, an
array — **throws**:

```js
throw new TypeError(
  `[CosmosDB] Refusing to query "${containerName}" with a non-object filter…`
);
```

The guard sits outside the `try`, so a malformed filter is a loud programmer error while
genuine database faults still degrade softly. An untranslatable filter can never again
become an unfiltered read.

`countContainer` takes the same filter as the read, so totals cannot leak hidden records.

### 4. Fail closed everywhere else

- `createProject` / `createDocument` default to `read: [...SECURE_ROLES]` — private unless
  explicitly published.
- A document can never out-rank its parent project (mirrors `constrainToProject`).
- `src/typesense/transform.js` `extractRoles` returns `['sysadmin']`, not `['public']`, for
  records with no explicit marker.
- `getProject` gained the publication check `getDocument` already had.

## Consequences

**Positive**

- Visibility is enforced in one place. No controller can forget it, and skipping it now
  requires deliberately not calling the helper.
- Public and admin views genuinely differ.
- DEMI records are directly indexable by `eagle-typesense` with no translation shim; the
  `readPerms` conversion in `eagle-api/api/controllers/demi.js` becomes redundant.
- Silent fail-open is structurally impossible — the failure mode is now a 500.

**Negative / accepted trade-offs**

- Tier 3 is a temporary widening that must be removed after the backfill. It is documented
  in `readFilter` and in the backfill script.
- **Sorting is done in memory.** Cosmos DB for MongoDB rejects `cursor.sort()` on any field
  without a supporting index, and that rejection surfaces as a query error which the query
  layer converts to an empty result — silently blanking the page. Sorting after the limit is
  applied means ordering is per-page, not global. Add a Cosmos index and move the sort back
  into the query if true global ordering is needed. Marked with a `ponytail:` comment in
  `src/db/cosmos.js`.
- Callers that relied on unlimited reads now get capped page sizes. `GET /api/documents`
  previously returned all 18,969 documents in one unpaginated response.

## Related security fixes shipped alongside

These were found in the same audit and are recorded here because they bear on the same
trust boundary:

- **Hardcoded admin API keys removed.** `src/helpers/auth.js` carried
  `'demi-admin-key-dev-2026'` and `'eagle-demi-api-key'` in `validKeys` with no environment
  guard, granting `sysadmin` on every write route including `POST /db/import`. The repository
  is public. Keys now come from configuration only, compared with `crypto.timingSafeEqual`.
  *Rotation of the leaked values is still required — the old values remain in git history.*
- **`GET /api/config` no longer returns `TYPESENSE_API_KEY`.** The endpoint is
  unauthenticated and was serving the same key used for index writes. The frontend never
  used it; all search is proxied through `GET /api/search`.
- **Per-environment Keycloak settings pinned in Bicep.** Without them the API fell back to
  `src/config.js` defaults pointing at the *dev* realm, so a dev-realm token would have been
  accepted as admin in test and prod.
- **`.env` excluded from deployment packages.** It contains live database and object-storage
  credentials and was being zipped into every API deploy.
- **CORS allowlist and rate limiting.** `CORS_ORIGIN` unset previously meant "reflect any
  origin"; it now falls back to the known DEMI frontends. The rate limiter was mounted only
  on `/api` while the router is mounted at both `/api` and `/`, leaving the root-mounted
  duplicates unlimited.

## Notes

The token verification itself was already sound and was not changed: JWKS via `jwks-rsa`,
`RS256` pinned, issuer checked. The weakness was never the signature check — it was the API
key list in front of it and the authorization behind it.

## References

- `src/helpers/access.js` — the visibility helper
- `src/db/cosmos.js` — filter guard and in-memory sort
- `src/scripts/backfill-read-acl.js` — one-off ACL backfill
- `test/helpers/access.test.js`, `test/db/cosmos-filter.test.js` — regression tests
- `eagle-api/api/helpers/utils.js` `runDataQuery` — the pattern this follows
- `eagle-typesense/src/transform.js` — fail-closed `extractRoles` / `constrainToProject`
