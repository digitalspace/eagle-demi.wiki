# Attribute-Level Access

Field-level (attribute) visibility control for DEMI API responses. Distinct from row visibility
(`read[]` ACLs, see [ADR-004](ADR-004-Read-ACL-Authorization-Model)) and project scope: this
controls which *fields* of a record a caller who can already see the *row* gets back.

Design record: [ADR-010](ADR-010-Attribute-Level-Access-Control). Full source-of-truth doc:
[`docs/rbac-architecture.md`](https://github.com/digitalspace/eagle-demi/blob/main/docs/rbac-architecture.md).

## Level

Every caller resolves to one integer, 0 (most privileged) to 4 (anonymous public). Computed in
`src/vis/level.js` from the caller's roles: the lowest level among matching roles wins. A role not
in the table, or no roles at all, resolves to level 4.

| Role | Level |
|---|---|
| `sysadmin` | 0 |
| `demi-admin` | 0 |
| `staff` | 2 |
| `demi-service-read` | 2 |
| `demi-service-write` | 2 |
| `compliance` | 2 |
| `public` | 4 |
| (unrecognised or absent) | 4 |

Levels 1 and 3 have no role mapped to them.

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
otherwise `defaultVis`. A field is included in the response when `caller level <= effective
visibility`.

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
every caller, including level 0, so an unknown entity throws rather than returning an unfiltered
record. On writes, `refusedWriteKeys(entity, changes, access, existing)` rejects body keys the
caller cannot currently see, plus `vis` itself at every level.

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
| `level` | integer, 0-4 | Field-visibility level, from `src/vis/level.js`. |
| `tier` | string, one of `privileged`, `scoped`, `public` | Row-visibility tier from `src/helpers/access-sql.js`, unrelated to `level`. |
| `privileged` | boolean | True when the caller holds a `SECURE_ROLES` role (`isPrivileged` in `access-sql.js`). The frontend gates staff screens on this field. |

Frontends use `level`/`roles` to decide whether to render a UI section, but the actual gate is
always field presence in the API response, never a client-side role check.
