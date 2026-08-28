# Attribute-Level Access

Field-level (attribute) visibility control for DEMI API responses. Distinct from row visibility
(`read[]` ACLs, see [ADR-004](ADR-004-Read-ACL-Authorization-Model)) and project scope: this
controls which *fields* of a record a caller who can already see the *row* gets back.

Design record: [ADR-010](ADR-010-Attribute-Level-Access-Control). Full source-of-truth doc:
[`docs/rbac-architecture.md`](https://github.com/digitalspace/eagle-demi/blob/main/docs/rbac-architecture.md).

## Level

Row visibility and field visibility share one ladder, 1 (narrowest) to 4 (anonymous public).
Every caller resolves to one integer level, computed in `src/vis/level.js` from the caller's
roles and claims: the narrowest level among matching roles wins. A role not on the ladder, or no
roles at all, resolves to level 4.

`read[]` holds ladder tokens and is not cumulative downwards: a level-2 row's `read[]` carries no
`team` token, so a `team`-only caller cannot read an All-EAO row even in its own project.

| Level | Name | `read[]` | Matched by |
|---|---|---|---|
| 1 | Team only | `['team']` | `team` AND the row's project is in the caller's `project:<id>` roles |
| 2 | All EAO | `['staff']` | `staff` realm role |
| 3 | All IDIR | `['staff','idir']` | `staff` or IDIR login |
| 4 | Public | `['staff','idir','public']` | anyone |

A caller's `project:<id>` realm roles are a per-row GRANT, matched as the team OR arm above; an API
key's `projectScope` is a separate RESTRICTION set by the key's issuer that ANDs against every read
regardless of level, never merged with the team grant.

`sysadmin` is superuser across levels 1-4, matching every row regardless of its level, and has no
route into level 0. This is different from level 0: level 0 is not on the ladder. `systemAccess()`,
used only by internal jobs, is the sole caller that resolves to level 0; no human role does.

## Level 0: sealed compartment

Outside the ladder. A level-0 record is encrypted; the plaintext never reaches the ordinary
Cosmos containers. `sysadmin` has no route into it. Only the `compliance` role can read it, and
only `compliance` can release a record from level 0 back into the ladder, at level 1 (`team`).

## Catalog

Every field of every entity is declared in `src/vis/catalog/<entity>.js` as
`{ defaultVis, maxVis }`:

| Property | Meaning |
|---|---|
| `defaultVis` | Level a field is visible at when no per-record dial overrides it. |
| `maxVis` | Ceiling a dial may ever raise the field to. |

A field with no catalog entry is dropped from every response. Catalog keys may be dotted one
level (for example `sources.wildfire`); the redactor only descends into a parent object for keys
declared that way.

A record may carry a sparse `vis` map keyed by field name (for example `{ eacExpires: 3 }`). The
effective visibility for a field is the dial value clamped to `[0, maxVis]` if present and valid,
otherwise `defaultVis`, and is always clamped again to the record's own row-plane level: a dial
can never make a field visible beyond what the record's level already allows. A field is included
in the response when `caller level <= effective visibility`.

## Registered entities

`src/vis/catalog/index.js` is the only place an entity's catalog is registered. An entity absent
from it has no policy and cannot be redacted.

| Entity key | Catalog file | Field names match | Applied at |
|---|---|---|---|
| `projects` | `src/vis/catalog/projects.js` | stored Cosmos `projects` document | `src/controllers/nosql/project.js` (list, get, create, update, delete-echo), `src/controllers/search.js` (project rows and parents joined into search results) |
| `documents` | `src/vis/catalog/documents.js` | stored Cosmos `documents` document | `src/controllers/nosql/document.js` (list, get, create, update, delete-echo), `src/controllers/search.js` (parent documents joined into chunk results) |
| `index-projects` | `src/vis/catalog/index-projects.js` | AI Search `projects` index field names (renamed by the data source, e.g. `proponentName AS proponent`) | `src/controllers/search.js` (project hits from AI Search) |
| `index-documents` | `src/vis/catalog/index-documents.js` | AI Search `documents` index field names | `src/controllers/search.js` (document hits from AI Search) |

The two `index-*` catalogs exist because the AI Search data source renames columns on the way
into the index, so an index hit does not share field names with the stored Cosmos row it came
from.

Redaction runs through `src/vis/redact.js`: `redactForAccess(entity, doc, access)` for one record,
`redactAllForAccess(entity, docs, access)` for a list. Both call `catalogFor(entity)` first for
every caller, so an unknown entity throws rather than returning an unfiltered record. On writes,
`refusedWriteKeys(entity, changes, access, existing)` rejects body keys the caller cannot
currently see, plus `vis` itself at every level.

## `GET /api/me`

Unauthenticated, like `/api/config`. Returns the caller's own resolved access:

```json
{
  "roles": ["staff"],
  "level": 2,
  "tier": "privileged",
  "privileged": true
}
```

| Field | Type | Meaning |
|---|---|---|
| `roles` | array of string | Roles taken from the caller's token, or empty for anonymous. |
| `level` | integer, 1-4 | Field-visibility level, from `src/vis/level.js`. |
| `tier` | string, one of `privileged`, `scoped`, `public` | Row-visibility tier from `src/helpers/access-sql.js`, unrelated to `level`. |
| `privileged` | boolean | True when the caller holds a `SECURE_ROLES` role (`isPrivileged` in `access-sql.js`). The frontend gates staff screens on this field. |

Frontends use `level`/`roles` to decide whether to render a UI section, but the actual gate is
always field presence in the API response, never a client-side role check.

## Selected Credentials (planned, Phase 3)

Not live. A credential will grant a named external party (First Nation, proponent, local
government) sight of specific records at levels 1-3, without changing the record's level or
anyone else's access. Planned shape:

| Field | Meaning |
|---|---|
| `id` | Credential id. |
| `party.type` | `user`, `group`, or `apikey`. |
| `party.id` | Identifier of the granted party. |
| `scope.type` | `document` or `project`. |
| `scope.ids` | Record ids the grant covers. |
| `levels` | Subset of `[1, 2, 3]` the party may read within scope. |
| `start`, `end` | Grant window. |
| `grantedBy`, `grantedAt`, `revokedAt` | Audit fields. |
| `batchId`, `note` | Grouping and free text for bulk grant/revoke. |

Credentials will not touch the field plane: a credential holder's own resolved level still governs
which fields they see.
</content>
</invoke>
