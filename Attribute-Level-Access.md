# Attribute-Level Access

Attribute-level access controls which fields of a record DEMI returns to a caller. Two gates apply in order.

1. Row visibility (`read[]`, see [ADR-004](ADR-004-Read-ACL-Authorization-Model)) and project scope decide whether the caller sees the row.
2. Field visibility, on this page, decides which fields of that row the caller gets.

Design: [ADR-010](ADR-010-Attribute-Level-Access-Control). Full source:
[`docs/rbac-architecture.md`](https://github.com/digitalspace/eagle-demi/blob/main/docs/rbac-architecture.md).

## Level

Row visibility and field visibility share one ladder, 1 (narrowest) to 4 (anonymous public). `src/vis/level.js` resolves every caller to one integer level from roles and claims. The narrowest level among matching roles wins. A role not on the ladder, or no roles, resolves to level 4.

`read[]` holds ladder tokens that do not accumulate downwards. A level-2 row's `read[]` carries no `team` token, so a `team`-only caller cannot read an All-EAO row even in its own project.

| Level | Name | `read[]` | Matched by |
|---|---|---|---|
| 1 | Team only | `['team']` | `team` AND row's project in caller's `project:<id>` roles |
| 2 | All EAO | `['staff']` | `staff` realm role |
| 3 | All IDIR | `['staff','idir']` | `staff` or IDIR login |
| 4 | Public | `['staff','idir','public']` | anyone |

A caller's `project:<id>` realm roles are a per-row GRANT, matched as the team OR arm above. An API key's `projectScope` is a separate RESTRICTION by the key's issuer. It ANDs against every read regardless of level and never merges with the team grant.

Project identity stays out of `read[]`: a user in 50 projects would carry about 150 roles, and every read would become a cross-partition ACL scan.

A project's team comes from Track (the union of staff across its works): `src/scripts/sync-track-teams.js` creates, grants and revokes the `project:<id>` realm roles from that feed. It runs as the `syncTrackTeams` timer when `SYNC_TEAMS_SCHEDULE` is set.

`sysadmin` is superuser across levels 1-4 and has no route into level 0. `systemAccess()`, used only by internal jobs, is the sole caller that resolves to level 0. It goes through `readClause` like every caller and resolves to `true`, so no skip-the-predicate path exists and the SQL-asserting tests cover it. Indexing jobs can use it because AI Search enforces visibility at query time, from the stored `read[]` and a `$filter` that `access-odata.js` builds per search.

List reads cap at 100 rows a page with no credential and 1000 with any verified credential. The cap follows whether the cost can be tied to a caller, not what the caller may see. A larger request is refused, not truncated.

A page may not reach past row 20000 (`MAX_PAGE_DEPTH`). Cosmos has no offset, so a page costs every row before it. The largest data seen was 2,510 updates and 802 comments in one period (measured 2026-10-03).

## Level 0: sealed compartment

Level 0 sits outside the ladder. A level-0 record carries `read: ['compliance']` and stays in its ordinary Cosmos container, with no encryption and no separate store.

Every read predicate (`readClause`, `canRead`, `filterFor`) excludes compliance-only rows for every caller on the ordinary routes, privileged callers and `systemAccess()` included.

Two paths read stored sealed rows directly. One is the Eagle-origin seal heal, described below.

The other is `listShortCodeOwners` (`src/repositories/projects.js`), an ids-only ownership check. It stops `PUT` and `DELETE /links/:code` from repointing or deleting a sealed project's code.

Only the compartment routes return sealed records: `POST /api/sealed`, `GET /api/sealed`, `GET /api/sealed/:id`, `GET /api/sealed/:id/download` and `POST /api/sealed/:id/release`. They are gated on the `compliance` role through their own guard chain, not `authMiddleware`, which refuses `compliance`. Each call is audited (`sealed.create`, `sealed.list`, `sealed.read`, `sealed.download`, `sealed.release`), and reads are audited nowhere else.

Three conditions keep the seal real:

- The `ADMIN_API_KEY` break-glass never resolves `compliance`.
- Exports and backups stay locked down: no script under `src/scripts` may name the role, enforced by a test.
- Only a caller that already holds `compliance` can mint a `compliance` API key. `POST /admin/api-keys` answers 400 otherwise.

Release is the only exit for a DEMI seal. The body carries `caseNumber` and `decision`, the record lands at level 1 (`team`), and the audit row records the release.

A level-0 row sealed by an Eagle push heals on that record's next Eagle push, taking that push's read minus `compliance` ([[Eagle-Mirror-Reference#mirrored-kinds]]). Pulling a record back from level 4 is `sysadmin`-only and audited, through the takedown runbook.

## Catalog

Every field of every entity is declared in `catalog/<entity>.js` as `{ defaultVis, maxVis }`:

| Property | Meaning |
|---|---|
| `defaultVis` | Level a field is visible at when no per-record dial overrides it. |
| `maxVis` | Ceiling a dial may ever raise the field to. |

A field with no catalog entry is dropped from every response. Catalog keys may be dotted one level (for example `sources.wildfire`), and the redactor descends only for keys declared that way.

A record may carry a sparse `vis` map keyed by field name (for example `{ eacExpires: 3 }`). A field's effective visibility is the dial value clamped to `[0, maxVis]` when present and valid, otherwise `defaultVis`. Dials are independent of the record's level.

A field is included when `caller level <= effective visibility`.

A catalog entry may name a predicate with `when` (`src/vis/predicates.js`). A true predicate widens the field to its `maxVis`, and a dial always beats the predicate. A `when` naming no registered predicate throws at load.

| Predicate | True when | Widens from 2 to 4 |
|---|---|---|
| `cacPublished` | `projectCACPublished` is true | project `cacEmail` |
| `commentAttributed` | `isAnonymous === false` | comment `author` |
| `pinsPublished` | the project's `pinsRead[]` holds `public` | project `pins` |

The Eagle push writes the CAC flag and `PUT /api/projects/:id` strips it. The comment test is `=== false` because Eagle defaults `isAnonymous` to true. Only the pins predicate makes `pins` public, because eagle-api decides pinned-proponent visibility by the project's `pinsRead[]` and ignores the organization's `read`.

`orcsClassification` and `edrmsRecordNumber` on documents are public by EAO policy (`docs/rbac-architecture.md` section 3, question 2).

Six project fields are `defaultVis: 4, maxVis: 4`: `works`, `legislationTransitions`, `eacSigned` and `eacExpires` from Track, and `substantially` and `substantiallyDate` from Eagle. The redactor copies the `works` array whole, so the sync's allow-list is its only filter. Staff text never reaches the row ([[Sync-Architecture]] under "Track works").

Search hits are redacted with the same catalog. The projects index carries `vis` as a JSON string (`ToString(c.vis)` in the data source query). The search controller parses it, translates stored field names to index column names (`src/vis/catalog/index-projects-renames.js`) and drops `highlighted` entries the caller may not see.

To add a project field to the index, PUT the index, PUT the data source, deploy, then reset and run the indexer.

## Registered entities

`catalog/index.js` is the only place an entity's catalog is registered. An entity absent from it has no policy and cannot be redacted.

| Entity key | Catalog file | Field names match |
|---|---|---|
| `projects` | `catalog/projects.js` | stored Cosmos `projects` doc |
| `documents` | `catalog/documents.js` | stored Cosmos `documents` doc |
| `index-projects` | `catalog/index-projects.js` | AI Search `projects` index names (renamed by source, e.g. `proponentName AS proponent`) |
| `index-documents` | `catalog/index-documents.js` | AI Search `documents` index names |
| `chunks` | `catalog/chunks.js` | stored `chunks` container row (metadata only; the parent document gates the content) |
| `passages` | `catalog/passages.js` | one chunks-index hit shaped for `GET /documents/passages` |
| `commentPeriods` | `catalog/comment-periods.js` | mirrored Eagle comment period |
| `comments` | `catalog/comments.js` | mirrored Eagle comment |
| `notifications` | `catalog/notifications.js` | mirrored Eagle project notification |
| `lists` | `catalog/lists.js` | mirrored Eagle `List` and `Organization` rows, told apart by `kind` |
| `updates` | `catalog/updates.js` | mirrored Eagle `RecentActivity` item |
| `users` | `catalog/users.js` | stored Cosmos `users` doc |
| `groups` | `catalog/groups.js` | stored Cosmos `groups` doc |
| `inspections` | `catalog/inspections.js` | stored `inspections` container row, `kind: 'Inspection'` |
| `inspectionElements` | `catalog/inspections.js` | same container, `kind: 'InspectionElement'` |
| `inspectionItems` | `catalog/inspections.js` | same container, `kind: 'InspectionItem'` |

`List` and `Organization` rows share the `lists` catalog because `catalogFor` keys on the container. Split the container before adding a field the two kinds need at different levels.

`src/vis/redact.js` does the redaction: `redactForAccess(entity, doc, access)` for one record and `redactAllForAccess(entity, docs, access)` for a list. Both call `catalogFor(entity)` first, so an unknown entity throws instead of returning an unfiltered record. On writes, `refusedWriteKeys(entity, changes, access, existing)` rejects body keys the caller cannot see, plus `vis` itself at every level.

### Fields of the Eagle user, group and inspection entities

Level 4 is public and level 2 is staff only. Row-plane fields (`read[]` and the like) are not listed. Eagle's `password` and `salt` are never stored, so no catalog lists them.

| Entity | Level 4 (public) | Level 2 (staff only) |
|---|---|---|
| `users` | `firstName`, `middleName`, `lastName`, `displayName`, `salutation`, `title`, `department`, `org`, `orgName` | `email`, `phoneNumber`, `cellPhoneNumber`, `faxNumber`, `address1`, `address2`, `city`, `province`, `country`, `postalCode`, `notes` |
| `groups` | `projectId`, `name` | `members`, `links` |
| `inspections` | every other field in `catalog/inspections.js` | `addedBy`, `updatedBy`, `email` |
| `inspectionElements` | every other field in `catalog/inspections.js` | `addedBy`, `updatedBy` |
| `inspectionItems` | every other field in `catalog/inspections.js` | `addedBy`, `updatedBy`, `internalURL`, `internalExt`, `internalSize`, `internalMime` |

A published Eagle user row is level 2 unless Eagle's read says otherwise.

Eagle mirrors keep the upstream `read[]` as is (role types such as `project-team`, `admin:nrced` and `public`). Only blank entries and the sealed `compliance` token are dropped, because Eagle has no sealed compartment.

No `read[]` lands at level 2, and an empty list lands at `['sysadmin']` because Eagle hides `read: []` from everyone. Privileged DEMI callers are not listed, because `readClause` lets them through.

Under a parent, the parent's level still caps the row.

An Eagle Update with a status other than `archived` and a missing or empty `read` takes its parent's read. A status-less row takes it only when `active: true` and `read` is absent.

Every other Update keeps its own read, capped by the parent's. A parent sealed by an Eagle push caps at its Eagle read minus `compliance`.

The Eagle push is the only writer of `commentPeriods` and `comments`, and it stores the raw upstream record. So `sources.eagle.read` is the row's own unscoped ACL, and the cascade derives from it. Deriving from the narrowed `read` would keep a period pushed under a private project private for good.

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

A grant refuses a missing or past `end`, a `start` that is not before `end`, levels 0 or 4, and more than 200 scope ids. The nightly Track sync revokes or narrows grants over closed projects (`revokeForProject`).

Credentials do not touch the field plane. A credential holder's own resolved level still governs which fields they see.
