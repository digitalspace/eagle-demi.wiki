# Identity Model

This page is the authority on which id means what in DEMI. If another page disagrees, this one is
right.

## The rule

Track project ids are the master id for every project that has a Track record. Track
(`epictrack-api`) is a superset of Eagle: projects with a Track record are created there, and
business syncs them into Eagle by hand. Eagle's MongoDB is being retired.

A project made in DEMI with no Track id gets a UUID id (see Rows DEMI creates).

## Projects

| Field | Value | Why |
|---|---|---|
| `id` | Track project id, as a String; a UUID on a project made in DEMI with no Track id | It is also the Cosmos partition key |
| `trackProjectId` | the same value, as a Number; null on a UUID row | `merge/project.js` writes it this way |
| `eagleId` | the Eagle `_id`, an attribute | Keeps existing Eagle URLs resolvable |
| `sourceSystem` | `track` \| `eagle` \| `demi` | Provenance |

The search response emits `trackProjectId` as a String on both branches: the Cosmos branch coerces
the stored Number, and the index branch has no such field, so it reuses the `Edm.String` key. Both
legs sit in the `Project` dataset mapper in `src/controllers/search.js`.

`id` is the partition key, so it cannot change in place. `updateProject` drops `id` and
`trackProjectId` from the request body. Reassigning one is a delete-and-reinsert, and every document
under that project moves partition with it.

## Eagle projects with no Track counterpart

DEMI retains these projects and flags them; it never drops them. Track is meant to be a superset, but
test projects are created in Eagle only. Those rows carry the literal id `eagle-<24-hex-ObjectId>`,
written by `mergeEagleOnlyProject` in `src/merge/project.js`, and `sourceSystem: 'eagle'`.

`GET /api/projects` and project search list them beside the Track-sourced rows, because the row's
`read[]` ACL decides what a caller sees. Surfaces and the `unlinkedProjects` count: [[Sources-and-Status]].

## Documents

| Field | Value |
|---|---|
| `id` | the Eagle `_id` for mirrored documents; a UUID for DEMI-created ones |
| `projectId` | the DEMI project id (the Track id, not the Eagle project ObjectId) |

`projectId` is the Cosmos partition key (`src/repositories/documents.js`). Reusing the Eagle `_id` as
the document `id` makes eagle-api's download URL `/api/public/document/{_id}/download/document`
resolve.

## Parents of mirrored rows

Eagle's `project` reference on a CommentPeriod or Document may hold a ProjectNotification id instead of a project id. A Track project's `epic_guid` can also hold a notification id, which the merge copies into the project's `eagleId`. The parent lookup therefore reads both containers, and the notification wins.

A project parent caps its child's `read[]`, and a notification parent does not. A refused child gets 404 `PARENT_NOT_FOUND` when a later push may fix it, or `PARENT_REF_INVALID` when no push can.

## Chunks

`chunks` partitions on `/documentId`, not `/projectId` (`src/repositories/chunks.js`,
`azure/modules/cosmos-nosql.bicep`). `projectId` is a scope field only (`SCOPE_FIELD`).
`visibilityFor(access, field)` uses its argument as both partition key and project-scope predicate.
Passing `documentId` there would compare project ids to document ids and match nothing.

Re-identifying a project moves no chunks, because document ids are Eagle ObjectIds and do not change.
Chunk ids are deterministic, `${documentId}::p${pageNumber}::c${chunkIndex}`, so re-extracting a
document upserts its chunks in place.

## What crosses the wire

eagle-public receives the Eagle ObjectId as `_id`, on purpose. It routes `/p/<id>/project-details`
and re-fetches the project from eagle-api by that id, so a Track id there is a link that 404s. The
`Project` dataset mapper in `src/controllers/search.js` sets `_id` to `legacyEagleId`, falling back
to the DEMI id for a Track-only project.

The general rule is one field per id-space, never one derived from the other. A search result row
carries `id` (DEMI/Track), `trackProjectId`, `legacyEagleId` and `_id` (Eagle), each with one meaning.
`trackProjectId` is null, never the DEMI id, on a row whose id starts with `eagle-`.

## Machine callers

| Principal | Direction | Credential | Grants |
|---|---|---|---|
| `apim:eagle-api` | eagle-api → DEMI | APIM subscription `eagle-api` | `demi-service-write`, no project scope; the Eagle mirror |
| `apim:engage` | ENGAGE → DEMI | APIM subscription `engage` | `demi-service-write`, no project scope; the ENGAGE ingest only |
| `apim:track` | Track → DEMI | APIM subscription `track` | `demi-service-write`, no project scope; the Track push only ([[Sync-Architecture]] under "Track push") |
| `extraction-job` | extraction job → DEMI | registry key, `X-Api-Key`, from vault secret `extraction-job-api-key` | `demi-service-write`; posts markdown to `POST /api/documents/:id/chunks` ([[Extraction-Pipeline]]) |
| `demi-sync-out` | DEMI → eagle-api | Keycloak client in realm `eao-epic`, client credentials | Realm role `staff` in eagle-api; secret in Key Vault as `eagle-sync-out-client-secret` |

Each DEMI route family admits only its own principal. Registry rows and the ingest contract:
[[Connecting-an-Application-to-DEMI]]. Why DEMI writes to eagle-api: [[ADR-014-Sync-Out]].

The named-writer guards (Eagle mirror, ENGAGE, Track, PDF title worker) admit only a registry principal named in their config list. That principal must hold `demi-service-write` and carry no project scope. It is the `keyId` that `identityFor` in `src/helpers/auth.js` sets: `apim:<name>` for an APIM caller, the hex id for a presented key.

A `keyId` counts only on an identity that `identityFor` marked, because a Keycloak token could carry a `keyId` claim. Break-glass has no `keyId` and never passes.

## Roles and keys

`requireWrite` guards application data and admits `sysadmin`, `staff`, `demi-admin` and `demi-service-write`. `requireAdmin` guards `/admin/*` and admits the first three only. Eagle-api's push and the extractor hold `demi-service-write` instead of `demi-admin`, so a machine writer can mirror data but cannot mint itself a wider registry key.

Team scope comes from Keycloak roles shaped `project:<canonical project id>`, such as `project:207` or `project:eagle-abc`. A bare role name is never read as a project, because it cannot be told apart from a role type such as `staff`. A project name is not accepted, because that would need a name-to-id lookup on every request.

Registry keys have the form `demi_<env>_<keyId>_<secret>`. The keyId is public, so verifying a key is one point read on `apikeys`, and a leaked key traces to its consumer from a log line without logging the secret.

The secret is 32 bytes of random output, hashed with SHA-256 and compared in constant time. A password hash would only add latency to each request.

The key cache holds the full record, digest included, so the secret is checked on every request. A revoke takes effect at once on the instance that runs it and within 60 seconds (the cache TTL) on the others.

The break-glass `ADMIN_API_KEY` has no `compliance` role. It mints the first registry key and gets in when the registry is down. It is checked before the registry, so a value shaped like a registry key does not miss in Cosmos and return 401.

`DOCLING_API_KEY` is never an inbound credential. The deploy requires it (`requiredSecretNames` in `azure/modules/key-vault.bicep`), but no code reads it or sends it anywhere. Accepting it would turn a logged header or a compromised host into full admin. The extraction job does not use it: it presents its own registry key, vault secret `extraction-job-api-key`, as principal `extraction-job` with `demi-service-write`.

Token verification does not check roles. A role check there would make `passiveAuth` treat a valid Keycloak user holding only `project:` roles as anonymous, so the caller would never reach the scoped tier. `middleware/auth.js` decides route access.

## The gap

`trackProjectId` is empty in Eagle. The field exists on Eagle's `Project` model as
`unique, sparse, index` (`eagle-api/api/helpers/models/project.js`), and eagle-api ships middleware
that 301-redirects an ObjectId path segment to it (`eagle-api/api/middleware/projectRedirect.js`).
It was populated on 0 of 200 sampled projects in test and prod (measured 2026-08-23).

The Eagle-to-Track mapping therefore lives only in DEMI (via `track.epic_guid`) and in Track. By
decision, DEMI keeps that mapping and writes nothing into Eagle Mongo. Sync-out sends rows to
eagle-api's HTTP API with no `trackProjectId` ([[ADR-014-Sync-Out]]), so the redirect middleware
stays dormant.

## Rows DEMI creates

A project made in DEMI is native: it has no `sources.track`. Its row id is the `trackProjectId`
the create named, or a UUID when the create named none.
Sync-out mints its Eagle id and stores it as `eagleId` and as `syncOut.eagle.mintedId`
([[ADR-014-Sync-Out]]).

The eagle-admin builds that create this way are listed in the eagle-dev-guides wiki page
[Architecture Overview](https://github.com/bcgov/eagle-dev-guides/wiki/Architecture-Overview).

`mintedId` equal to `eagleId` marks a native row whose Eagle id sync-out minted. A native project
linked to an existing Eagle project by staff is still native, but sync-out does not send it. A document
linked by staff is updated with PUT and never created.

Eagle's echo of the create lands on the row by `eagleId`, so the row stays single. A second row made
under that Eagle id is a twin, `eagle-<eagleId>` for a project; [[ADR-014-Sync-Out]] describes the
check that finds it.

A read by Eagle id, such as `GET /projects/<eagleId>`, answers the Track row when a Track row and its
twin both carry that id. The twin answers only when it is the one row (`pickByEagleId` in
`src/repositories/projects.js`).

A re-seed keeps native rows whole ([[Architecture]]).

## Centre users

eagle-centre staff are identified by the Keycloak token `sub`, the user id. It is in every token and is unique per user.
`preferred_username` is not a key. Client `eagle-admin-console` maps the user's first name into it, so two staff with the same first name carry the same value.

- `appLogins` rows are stored under `userId` = `sub` ([[Architecture]]).
- `DEMI_CENTRE_LOCAL_USERS` lists Keycloak user ids (`sub` values, lower-cased), not usernames.
- A token with no `sub` is refused with 403.

The centre routes are mounted only when `DEMI_CENTRE_ENABLED` is `true`; otherwise each path answers 404 like any unknown path. Prod has it off: the setting is empty. Settings per environment: [[Azure-Environments]] § eagle-centre settings.

### Routes

The session routes admit a token from a client in `DEMI_ALLOWED_CLIENTS` with an IDIR login. They need no realm role.

| Route | Admits | Returns |
|---|---|---|
| `POST /api/eao-analytics` | A client in `DEMI_CENTRE_CLIENTS`, audience `demi-api` or one in `DEMI_CENTRE_AUDIENCES`, IDIR login | 201 with `userId`, `appName`, `lastLoginTime` |
| `GET /api/eao-analytics` | `sysadmin` | Every user's last login per app |
| `GET /api/centre/applications` | Session | The caller's tiles |
| `GET /api/centre/me` | Session | `username`, `name`, `email`, `capabilities`, `adminApps` |
| `PUT /api/centre/launchpad/order` | Session | The saved order |
| `PUT /api/centre/launchpad/bookmarks/:app` | Session | The saved bookmarks |
| `GET /api/centre/request-catalog` | Session | Each requestable app with the caller's status |
| `POST /api/centre/applications/:app/access-requests` | Session | The caller's pending request |

`POST /api/eao-analytics` takes `app_name`, a name from `src/centre/catalog.js`, and `user_auth_guid`, which must equal the caller's `sub` or `preferred_username`. The row is stored under `sub` whichever was sent, one row per user and app. `username` in `/api/centre/me` is the lower-cased `preferred_username`, for display only.

The launchpad saves are keyed on `sub` in the `launchpad` row of `userdata`. An order lists active app names, each once. An app holds at most 3 bookmarks, each with a label and an http or https `url`.

### IDIR check

A login counts as IDIR when the token has an issuer and one of these holds:

- `loginSource` is `idir`, in any case.
- `identity_provider` is `idir`, in any case.
- An `idir_user_guid` claim is present.
- Its `sub` is in `DEMI_CENTRE_LOCAL_USERS`.

`preferred_username` is never checked, because the user can set it. API keys have no issuer and are never IDIR.
`DEMI_CENTRE_LOCAL_USERS` exists so realm-local test users pass as IDIR; the API refuses to start with it set outside `dev`, `local` and `test`.

### App access from Keycloak groups

DEMI reads the caller's groups from the Keycloak Admin API with the read client, `DEMI_CENTRE_KC_READ_CLIENT_ID`, using client credentials. With that setting empty, the client is off: `GET /api/centre/applications` lists every active app with `access` `unknown`, and `adminApps` is empty. An app group and the `epic-centre` client id are cached for 300 seconds; a user's groups are read on each call.

Each restricted app in `src/centre/catalog.js` names a top-level Keycloak group, such as `TRACK`, and an admin subgroup path, such as `TRACK/INSTANCE_ADMIN`. The rules:

- A group counts when its `level` attribute is whole digits. The caller's level in an app is the group with the highest `level`, and the first listed wins a tie. Groups hidden with `hide_in_centre` still count.
- The `display_name` of that group is `accessLevel`. A tile needs a display name.
- Tiles are the active apps where the caller has a level and a display name, plus the public apps `document_search` and `intranet`. `access` is `granted` or `public`.
- `eagle_centre` is inactive, so it has no tile.
- Membership in an app's admin group makes the caller an admin of that app. Membership in `CENTRE/SUPER_USER` (the DST admin) makes the caller admin of every app that has an admin group.

`capabilities` in `GET /api/centre/me`:

| Capability | Source |
|---|---|
| `ops` | Realm role `sysadmin`, `staff` or `demi-admin` |
| `eagle-admin` | Realm role `sysadmin` |
| `access-admin` | Member of any app admin group (read client on) |
| `dst-admin` | Member of `CENTRE/SUPER_USER` (read client on) |
| `ai-search` | `epic-centre` client role `ai_search_user` |
| `ssl-view` | `epic-centre` client role `view_ssl_info` or `edit_app_url` |
| `ssl-edit` | `epic-centre` client role `edit_app_url` |

The client roles are the caller's effective roles, composites included, read through the same client.

### Access requests

`GET /api/centre/request-catalog` lists the active apps that take requests. Each carries a `status`: `accessed` when the caller holds a group with a level in the app, else `pending` when a request is open, else `not_requested`. `epic_compliance` takes no requests.

`POST /api/centre/applications/:app/access-requests` opens a pending request keyed on `sub`, at most one per user and app. A repeat call returns that request with 200, adds no row and sends no mail; a new request returns 201. Both routes need the read client.

When `DEMI_CENTRE_MAIL` is `true`, a new request mails the requester, `DEMI_CENTRE_DST_EMAIL` and the members of the app's admin group through eagle-notify. A mail or Keycloak failure never fails the request; the name and address fall back to the token.

### Refusals

| Status | Cause | Log reason | Routes |
|---|---|---|---|
| 400 | `app_name` unknown | `unknown-app` | `POST /api/eao-analytics` |
| 400 | `user_auth_guid` missing | `user-mismatch` | `POST /api/eao-analytics` |
| 400 | Order, bookmarks or app not accepted | none | `PUT /api/centre/launchpad/*` |
| 400 | App takes no access requests | none | `POST /api/centre/applications/:app/access-requests` |
| 401 | Token audience not accepted | `audience` | Every guarded route |
| 401 | Client not in the route's list | `azp-not-listed` | Every guarded route |
| 401 | No token or an invalid token | none | Every guarded route |
| 403 | No IDIR login | `not-idir` | Every guarded route |
| 403 | Token has no `sub` | `no-sub` | Every guarded route |
| 403 | `user_auth_guid` is another user | `user-mismatch` | `POST /api/eao-analytics` |
| 404 | `:app` is not an active app | none | `PUT /api/centre/launchpad/bookmarks/:app` |
| 500 | Store or code failure | none | Every centre route |
| 502 | Keycloak could not be read | none | `/api/centre/applications`, `/api/centre/me`, `/api/centre/request-catalog` |
| 503 | `DEMI_CENTRE_CLIENTS` is empty | none | `POST /api/eao-analytics` |
| 503 | Read client is off | none | `/api/centre/request-catalog`, `POST /api/centre/applications/:app/access-requests` |

A logged refusal is one warn line with the `sub` and the reason. A guarded route is every route above except `GET /api/eao-analytics`, which uses the standard role check.

## Where the master id comes from

Track sends each project change to DEMI, and DEMI polls Track's `GET /api/v1/projects` every five minutes,
with a nightly run as backstop ([[Sync-Architecture]] § The Track side). A project Track does not list is kept and counted as
`orphaned`, never deleted. The seed reads its offline fallback, `src/data/track_projects_enriched.json`
(382 records), only when no Track reader client is configured.

## See also

- [[Sync-Architecture]]: how records get into DEMI, and what happens on delete
- [[Architecture]]: the containers, the merge, the ACL model
