# Access checks and credentials

Three routes tell a caller or an operator what access resolves to: `POST /api/access/simulate`, `GET /api/me` and the credentials routes. The rules behind them are on [[Attribute-Level-Access]] and [[ADR-004-Read-ACL-Authorization-Model]].

## `POST /api/access/simulate`

This route needs authentication. Send a hypothetical caller (`roles`, `identityProvider`, `teams`, `projectScope`, one `credential`) and it returns what the engine decides for that caller:

- the `/api/me` fields;
- each ladder level's readability, with the arm that grants it (`role`, `team`, `credential`) and its `read[]` tokens;
- both field catalogs, with `defaultVis`, `maxVis`, predicate and visibility.

It reads no data and grants nothing. The demo frontend's Access Model screen renders this answer instead of holding its own copy of the rules.

## `GET /api/me`

This route needs no authentication, like `/api/config`. It returns the caller's resolved access, for example `{ roles: ['staff'], level: 2, tier: 'privileged', privileged: false, staffUi: true }`:

| Field | Type | Meaning |
|---|---|---|
| `roles` | array of string | Roles from the caller's token, or empty for anonymous. |
| `level` | integer, 1-4 | Field-visibility level, from `src/vis/level.js`. |
| `tier` | string, one of `privileged`, `scoped`, `public` | Row-visibility tier from `access-sql.js`, unrelated to `level`. |
| `privileged` | boolean | True for a `SECURE_ROLES` role (`isPrivileged`); `staff` is not privileged. |
| `staffUi` | boolean | True when the caller passes `authMiddleware` (staff, admin, service roles; not `compliance`). The frontend gates staff screens on it. |
| `credentials` | array of object | The caller's own live credentials, each `{ id, scope, levels, end }`. Revoked and out-of-window grants are absent. |

Frontends may use `level` and `roles` to decide whether to render a section. The real gate is field presence in the response, never a client-side role check.

## Selected Credentials

A credential gives a named external party (First Nation, proponent, local government) sight of specific records at levels 1-3. It changes neither the record's level nor anyone else's access.

The party is a person on BCeID Business (proponents, consultants), a realm group, or a registry API key. An IDIR guest qualifies only when an external acts as staff. BCeID is not `idir`, so a credential holder never reaches level 3 by logging in.

Credentials live in container `credentials` (partition `/party.id`). `src/middleware/credentials.js` loads them per request with a 60-second per-party cache, and `readClause`, `canRead` and `filterFor` evaluate them as one extra OR arm. The level match is exact: a `levels: [2]` grant reads level-2 records only, not level 3, although ladder tokens nest. Revoked and out-of-window credentials are filtered in JS after the load, so no time-dependent predicate is compiled into every read.

Grant and revoke are `POST /api/credentials` and `POST /api/credentials/revoke` (`id | batchId | party | projectId`). Both are sysadmin only and audited as `credential.grant` and `credential.revoke`. The shape:

| Field | Meaning |
|---|---|
| `id` | Credential id |
| `party.type` | `user`, `group`, or `apikey` |
| `party.id` | Granted party's ID |
| `scope.type` | `document` or `project` |
| `scope.ids` | Record ids the grant covers |
| `levels` | Subset of `[1, 2, 3]` the party may read within scope |
| `start`, `end` | Grant window; `end` required, 90 days default, enforced on grant not login |
| `grantedBy`, `grantedAt`, `revokedAt` | Audit fields |
| `batchId`, `note` | Grouping, free text for bulk grant/revoke |

A grant refuses a missing or past `end`, a `start` that is not before `end`, levels 0 or 4, and more than 200 scope ids. The nightly Track sync revokes or narrows grants over closed projects (`revokeForProject`). Expiry is visible, not mailed: the holder sees `end` on `GET /api/me`, the grantor on `GET /api/credentials`.

Credentials do not touch the field plane. A credential holder's own resolved level still governs which fields they see.
