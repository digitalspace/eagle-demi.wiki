# Centre Access Model

This page is the reference for how eagle-centre staff are identified, what each centre route admits, and the service inventory the centre routes serve.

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

The launchpad saves are keyed on `sub` in the `launchpad` row of `userdata` ([[User-Data]] § Storage). An order lists active app names, each once. An app holds at most 3 bookmarks, each with a label and an http or https `url`.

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
| 503 | Keycloak signing keys, the API key registry or the APIM subscription lookup could not be read | none | Every guarded route |
| 503 | `DEMI_CENTRE_CLIENTS` is empty | none | `POST /api/eao-analytics` |
| 503 | Read client is off | none | `/api/centre/request-catalog`, `POST /api/centre/applications/:app/access-requests` |

A logged refusal is one warn line with the `sub` and the reason. A guarded route is every route above except `GET /api/eao-analytics`, which uses the standard role check.

## Centre service inventory

`/api/centre/application-urls` and `/api/centre/ssl-certificates` serve the `serviceInventory` container to eagle-centre. Every route needs a session token (§ Routes) and one capability, read from the caller's `epic-centre` client roles. The routes are mounted only when `DEMI_CENTRE_ENABLED` is `true`.

Every route also answers 403 without its capability, 502 when Keycloak cannot be read and 503 when the read client is unset.

| Method and path | Capability | Audit action | Notable statuses |
|---|---|---|---|
| `GET /api/centre/application-urls` | `ssl-view` | none | none |
| `POST /api/centre/application-urls` | `ssl-edit` | `centre.url.create` | 201; 400 bad field; 409 the app already has an active URL for that environment |
| `PUT /api/centre/application-urls/:id` | `ssl-edit` | `centre.url.update` | 400 bad `url`; 404 no active URL; 409 row changed by another write |
| `DELETE /api/centre/application-urls/:id` | `ssl-edit` | `centre.url.delete` | 204; 404 no active URL; 409 row changed |
| `GET /api/centre/ssl-certificates` | `ssl-view` | none | none |
| `PATCH /api/centre/ssl-certificates/:id` | `ssl-edit` | `centre.cert.renewal` | 400 bad renewal field; 404 no certificate in use; 409 row changed |
| `POST /api/centre/ssl-certificates/:id/check` | `ssl-edit` | `centre.cert.check` | 404 no certificate in use; 409 row changed; 429 with `Retry-After: 60` |

- A `DELETE` deactivates the URL and keeps the row for history. A `PUT` changes only `url`.
- `PATCH` takes `ticketReference` (up to 50 characters), `renewalComments` (up to 2,000) and `renewalStatus` (`NONE`, `TICKET_CREATED`, `ORDERED` or `PLANNED`).
- A check opens a TLS connection and stores the result. A failed handshake is a 200 with `checkError` set. Each caller gets 10 checks a minute per Function instance.

A certificate id is `cert:<host>:<port>`, with the host in lower case and port 443 when the URL names none. Put the id in a path with the colons URL-encoded.

An https URL row carries that id as `certificateId`, so URLs on one origin share one certificate row. An http URL has `certificateId` null. A certificate is listed, and its routes answer, only while an active URL uses it.

[[Operating-DEMI-Data-Plane]] § Import the centre inventory loads the rows from EPIC.centre.

## See also

- [[Identity-Model]]: which id means what
- [[Architecture]]: the containers
- [[Azure-Environments]] § eagle-centre settings: the settings per environment
- [[Operating-DEMI-Data-Plane]] § Import the centre inventory
