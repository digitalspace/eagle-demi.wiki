# ADR-004: Read ACL Authorization Model

## Status

**Accepted** — implemented 2026-07-29, deployed to dev. Still in force.

The decision survived the move to Cosmos DB for NoSQL; the mechanics did not. Where this page
describes a MongoDB filter object, the current implementation builds SQL in `readClause(roles)` in
`src/helpers/access-sql.js`, and `helpers/access.js` is gone. Tier 3 below was retired with it, and the
`backfill-read-acl.js` script was deleted — every seeder now writes `read[]` explicitly, so nothing
can land in that tier. [[Architecture]] has the current shape, including how project scope rides the
partition key rather than sitting in `read[]`.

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
`project.js`). It was also chosen so `eagle-typesense` could consume DEMI records directly; that
consumer is gone, but the model outlived it and now maps onto an Azure AI Search OData filter just as
cleanly.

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

> **Closed 2026-08-04.** Tier 3 and `backfill-read-acl.js` are both gone. The NoSQL rewrite's
> `readClause` never carried the tier, because the re-seed writes `read[]` on every item — the
> database was rebuilt from source rather than migrated, so there were no legacy rows left to widen
> for. Note that Kudu cannot reach Cosmos; see
> [[Environment-Reality-and-Operational-Gotchas]] for the route that works.

Privileged roles receive `{}` — an unfiltered read. The set is `SECURE_ROLES` in
`src/helpers/access-sql.js:30`: `sysadmin`, `staff`, `demi-admin`, `demi-service-read`.
`demi-service-read` was added by [[ADR-007-Service-to-Service-Credentials]] and reads
everything the ACL allows without being able to write — writes gate on `WRITE_ROLES`, which
is the older three-role set.
This is not a bypass branch bolted onto the filter; it is the same code path returning a
wider filter. (The original of this pattern was how `eagle-api` minted Typesense scoped keys.)

### 3. The query layer fails closed

> Restated for the NoSQL API, 2026-08-04: there is no filter-object interface any more and no
> translator. `query(name, spec, opts)` throws unless the spec is `{query: string, parameters: array}`,
> parameters only and never interpolation, and each repository method owns its SQL so none can emit an
> unfiltered read. The property below is the one that mattered and it still holds. The original text
> follows.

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
- Role extraction defaults to `['sysadmin']`, not `['public']`, for records with no explicit
  marker. This shipped in `src/typesense/transform.js`; the equivalent today is
  `src/helpers/access-odata.js`, where "matches nothing" is an `empty` flag rather than a filter.
- `getProject` gained the publication check `getDocument` already had.

## Consequences

**Positive**

- Visibility is enforced in one place. No controller can forget it, and skipping it now
  requires deliberately not calling the helper.
- Public and admin views genuinely differ.
- `read[]` maps onto a search filter with no translation shim. Under Azure AI Search this is
  `filterFor(access, partitionField)` in `src/helpers/access-odata.js`; note that OData has no `false`
  literal, so "matches nothing" is an `empty` flag and the caller issues no request at all.
- Silent fail-open is structurally impossible — the failure mode is now a 500.

**Negative / accepted trade-offs**

- Tier 3 is a temporary widening that must be removed after the backfill. It is documented
  in `readFilter` and in the backfill script.
- **Sorting was done in memory.** Cosmos DB for MongoDB rejected `cursor.sort()` on any field without
  a supporting index, and that rejection surfaced as a query error which the query layer converted to
  an empty result — silently blanking the page. This was Mongo-API-specific. Under the NoSQL API
  `/name` is indexed precisely so `ORDER BY` works, and the indexing policy notes that leaving it out
  makes `ORDER BY` fail outright. Re-check the current behaviour rather than carrying the old rule
  forward.
- Callers that relied on unlimited reads now get capped page sizes. `GET /api/documents`
  previously returned all 18,969 documents in one unpaginated response.

## Related security fixes shipped alongside

These were found in the same audit and are recorded here because they bear on the same
trust boundary:

- **Hardcoded admin API keys removed.** `src/helpers/auth.js` carried
  `'demi-admin-key-dev-2026'` and `'eagle-demi-api-key'` in `validKeys` with no environment
  guard, granting `sysadmin` on every write route including `POST /db/import`. The repository
  is public. Keys now come from configuration only, compared with `crypto.timingSafeEqual`. The
  leaked literals remain in git history and the values they named are dead. A related split shipped
  later: `DOCLING_API_KEY` was simultaneously an outbound secret and an inbound sysadmin credential,
  so a logged request header was full admin. `ADMIN_API_KEY` is now the admin credential and the old
  key 401s.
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
- **`sources` no longer leaves over HTTP.** The merge keeps the raw Track and Eagle payloads on
  each project so a re-merge never has to re-fetch upstream, and `merge/project.js` asserted the
  API never read them. It did: `GET /projects`, `GET /projects/:id` and the keywordless
  `GET /search?dataset=Project` all returned them verbatim, on `passiveAuthMiddleware` routes
  answering at both `/api` and `/`. This ADR is the reason it went unnoticed — the ACL gates which
  *rows* a caller gets, not which *fields*, so an unbounded upstream passthrough on an entitled row
  is invisible to it. `publicView` in `src/repositories/projects.js` now narrows the response at
  `res.json`, allowlisting DEMI's own `sources.wildfire` aggregate (the map explorer renders it) and
  dropping `track`, `eagle` and the dead `nrpti` block. Deliberately *not* done in the data layer:
  `updateProject` reads, spreads and upserts, so a stripped read would have erased `sources` from
  storage on the next edit. Note this does not change the exposure of `projectLead`,
  `projectLeadEmail`, `responsibleEPD*` and the other staff fields — `EAGLE_ONLY_FIELDS` promotes
  those to the top level of every merged project, and eagle-api's `/api/public/search` serves them
  publicly today.

## Amendment, 2026-08-04 — the scoped tier was never reachable

Found while scoping [[ADR-006-AI-Summarization-over-BM25]]. Same class of failure as the original:
the ACL is correct, and a gate in front of it makes part of it unreachable.

`helpers/auth.js` put an **authorization** decision inside the **authentication** function:

```js
const hasPermission = roles.includes('sysadmin') || roles.includes('staff') || roles.includes('demi-admin');
if (!hasPermission) return onFailure(403, 'Forbidden. …');
```

`authenticate()` has two callers. On `middleware/auth.js` (admin routes) that check is correct. On
`middleware/passiveAuth.js` it is not: the 403 was caught, logged as *"Continuing as anonymous"*,
and `req.user` was never set. A valid Keycloak user was therefore indistinguishable from a
logged-out visitor:

| Token | Intended | Actual before the fix |
|---|---|---|
| `sysadmin` / `staff` / `demi-admin` | everything | everything ✓ |
| `project:207` | project 207 + public | **public only** |
| `compliance` (any other role type) | `read:['compliance']` rows + public | **public only** |

So `resolveAccess()` never returned `TIER.SCOPED`, and `projectScopeFor()` could never fire — it
reads `project:` roles off a `req.user` the 403 had already prevented from existing. Tier 2 of this
ADR was fully implemented in `access-sql.js` / `access-odata.js` and completely dead in production.

**Fix** (PR #15, `b7d61ae`): the privilege check moved to `middleware/auth.js`, leaving
`authenticate()` doing authentication only. `middleware/auth.js` now imports `isPrivileged` rather
than re-listing the role names, so `SECURE_ROLES` has one definition instead of two.

Behaviour of admin routes is unchanged — `authMiddleware` still means privileged-only, which is also
why [[ADR-006-AI-Summarization-over-BM25]]'s privileged-only gate survives the fix untouched.

**Regression test** — `test/middleware/passiveAuth.test.js`. Verified to fail on the old code and
pass on the new; a test that cannot fail proves nothing:

- a verified non-privileged token populates `req.user`
- that `req.user` reaches the ACL as `TIER.SCOPED` with `projectScope: ['207']`, and `filterFor()`
  emits both the `read/any(...)` clause and the `projectId` clause — with no `project:` string
  leaking into the role list

## Notes

The token verification itself was already sound and was not changed: JWKS via `jwks-rsa`,
`RS256` pinned, issuer checked. The weakness was never the signature check — it was the API
key list in front of it and the authorization behind it.

## References

- `src/helpers/access-sql.js` — the visibility helper (was `src/helpers/access.js`, deleted at Phase 8)
- `src/helpers/access-odata.js` — the AI Search twin, and the `empty` fail-closed flag
- `src/helpers/auth.js`, `src/middleware/auth.js` — authentication and the privilege gate, split per the 2026-08-04 amendment
- `src/db/cosmos.js` — filter guard and in-memory sort *(deleted at Phase 8)*
- `src/scripts/backfill-read-acl.js` — one-off ACL backfill *(deleted; tier 3 is gone)*
- `test/middleware/passiveAuth.test.js` — the regression test above; the Phase 8 pair
  (`test/helpers/access.test.js`, `test/db/cosmos-filter.test.js`) went with the modules
  they covered. `test/helpers/access-coverage.test.js` is the structural successor.
- `eagle-api/api/helpers/utils.js` `runDataQuery` — the pattern this follows
- `eagle-typesense/src/transform.js` — fail-closed `extractRoles` / `constrainToProject`
  *(DEMI no longer uses Typesense; kept as the origin of the pattern)*
