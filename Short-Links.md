# Short links

`demi-api` mints short codes that redirect to a full URL, for print and campaign use where a long `projects.eao.gov.bc.ca` link does not fit. A code is a Cosmos NoSQL document, and resolving it is the only anonymous path in this feature.

Routes are in `src/http/routes.js`, the controller in `src/controllers/nosql/link.js`, URL validation in `src/helpers/link-url.js` and code generation in `src/helpers/short-links.js`.

## Public redirect

`GET /s/{code}` needs no authentication.

| Condition | Status | Headers | Body |
|---|---|---|---|
| Code exists | 302, `Location` = stored `url` | `Cache-Control: no-store` | none |
| Code missing or malformed | 404 | `Cache-Control: no-store` | static HTML page, "Link not found" |

The redirect is always 302, never 301. A repointed link must take effect on the next request, and a cached permanent redirect on a printed poster can never be corrected. Every hit logs one line, whether or not the code resolves:

```
[demi-api] short link <code> hit=<bool>
```

## `/api/links` routes

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/api/links` | read role or above, bearer or API key | — | array of link objects |
| POST | `/api/links` | write role, bearer or API key | `url` (required), `note` (optional, ≤200 chars), `code` (optional vanity alias), `personal` (optional boolean) | `201` `{ code, shortUrl, url }`; `409` if `code` is taken |
| PUT | `/api/links/{code}` | write role, bearer or API key | `url` (required) | `200` updated link object |
| DELETE | `/api/links/{code}` | write role, bearer or API key | — | `200` `{ message }` |

Auth is `X-Api-Key` (registry key) or a Keycloak bearer token, realm `eao-epic`. GET needs any privileged role (`sysadmin`, `staff`, `demi-admin`, `demi-service-read`, `demi-service-write`). POST, PUT and DELETE need a write role (`sysadmin`, `staff`, `demi-admin`, `demi-service-write`), and a read-only credential gets `403`.

Full schema: `src/swagger/swagger.yaml`, paths `/api/links` and `/api/links/{code}`.

A link object carries `id` (the code, also the Cosmos id and partition key), `url`, `note`, `shortUrl` (`LINK_BASE_URL` + `/s/` + `id`, composed by the API), `createdAt`, `createdBy` and `updatedAt` (null until repointed). It also carries these fields:

| Field | Notes |
|---|---|
| `personal` | boolean. `false` (shared) unless set `true` at create time. A row with no `personal` field counts as shared |
| `projectId` | string, present only when the code is a project's link and the caller can read that project |
| `projectRole` | `current` for the project's live code, `legacy` for an old code it held. Present under the same condition as `projectId` |

`personal: true` hides the link from `GET /api/links` for every caller except its creator. `GET /s/{code}` is unaffected: the redirect stays public for anyone holding the URL. The Short URLs screen ([[Frontend]]) groups the list into My links and Shared links from this field.

## Project links

Every project with a public page carries one short link of its own: `LINK_BASE_URL` + `/s/` + `shortCode`. It redirects 302 by default to `LINK_BASE_URL` + `/p/` + the project's Eagle id. A project without an Eagle id has no public page and gets no link.

A code that belongs to a project cannot be written through `/api/links`. POST, PUT and DELETE on a code a project holds or has ever held (in `shortCode` or `legacyShortCodes`) return `409`. 

The `409` names the project (`projectId`) when the caller can read it, otherwise it is plain. Only `PUT /api/projects/{id}/short-code` moves that code. The admin UI sends an edit to that route when the row carries `projectId` and `projectRole`.

### Code from the project name

The code is derived from the project name: lowercase, accents stripped, `&` becomes `and`, apostrophes dropped, every other non-alphanumeric character becomes `-`, then capped at 40 characters at a word break. "Site C Clean Energy" becomes `site-c-clean-energy`.

If that code is taken, the job retries with `-2` through `-5` appended. If all of those are taken too, it falls back to a random 8-character code. The alphabet is in [Destination rules](#destination-rules).

A project keeps its code once set, so a rename or a re-seed cannot orphan a printed link. When the code already has a link record, the project adopts that record in two cases only:

- Only this project, or its Eagle-only twin, holds the code. The record's URL does not matter.
- Nobody holds the code, and the system or the same named caller wrote the record at the project's destination.

A personal record is never adopted. A failed project write can leave such a record behind, and the retry then adopts it.

`POST /projects` does not accept a `shortCode`, because a project created this way has no Eagle id and so no `/p/{eagleId}` page to point at.

### Setting a code or destination by hand

Staff change a project's code, its destination, or both, once the project has a public page:

```
PUT /api/projects/{id}/short-code
{ "shortCode": "site-c-eac", "url": "https://example.gov.bc.ca/campaign" }
```

Both fields are optional, but send at least one. The route needs a staff role (`requireAdmin`: `sysadmin`, `staff`, `demi-admin`), and the service API key is refused.

| Status | Cause |
|---|---|
| `400` | `shortCode` does not match `^[a-z0-9_-]{3,64}$`, or the project has no Eagle id. |
| `409` | Another link already uses the code. The API never silently renames a taken code. |
| `503` | Write conflict. The same request is safe to repeat. |

`url` follows the same [destination rules](#destination-rules) as any link. Sending `url: null`, or a URL equal to the project's own public page, resets the destination to that page.

The response repeats the current state: `shortCode` and `shortUrl` (or `null`), `legacyShortCodes` (each still resolves), `url` (the public page if not repointed) and `shortLinkCustom` (`true` once staff have repointed the link away from the public page).

Staff edit a project's code and destination in the Short links screen of eagle-demi-admin. The DEMI React [[Frontend]] offers the same edit on the project page, and its Short links screen shows project codes read-only and links to the project page. Both UIs run on test only, so prod has no staff UI for short links.

### Old codes keep working

Changing a project's code or destination moves the old code into the project's `legacyShortCodes` list. It keeps redirecting to wherever the project's current code points. Nothing under `/s/` is deleted for a project, because a code may already be printed on a notice or poster.

Moving the code back to one of its legacy codes reuses that record. Renaming the project does not change its code.

### Sync behaviour for existing projects

The nightly sync migrates projects that hold an older random 8-character code, Track-listed or Eagle-only. The job mints a name-derived code as described above and moves the random code into `legacyShortCodes`, so the old code keeps working.

If every candidate through `-5` is taken, the project keeps its random code. A code set by staff is never overwritten.

The sync changes only the short-link fields and skips a row changed since it read it. It also repoints links that name the wrong host, for example after `LINK_BASE_URL` changes, up to 500 records per run. That repair never mints a code.

Each project stores `shortCode`, `legacyShortCodes` and `shortCodeSource` (`name`, `random` or `staff`), which records how the current code was assigned. Each code is also a row in the `links` container, keyed by the code.

`GET /api/projects/{id}` returns `shortCode` and, composed from it, `shortUrl`. `shortCodeSource` appears only for staff callers. DEMI never stores the full URL, so a project record restored into another environment cannot hand out that environment's host.

## Destination rules

Checked once, at create or repoint time, never again at redirect time.

| Rule | Value |
|---|---|
| Scheme | `https:` only |
| Host | must equal an entry in `LINK_ALLOWED_HOSTS`, or end with `.` + that entry |
| Credentials | `user:pass@` in the URL is refused |
| Length | 2048 characters max |
| `note` length | 200 characters max |
| Custom `code` pattern | `^[a-z0-9_-]{3,64}$`, case-insensitive on lookup |

Omit `code` on create and the API generates one: 8 characters drawn from `abcdefghjkmnpqrstuvwxyz23456789`. That is 31 symbols, and it excludes `0 o 1 l i` so a printed code can be retyped without guessing the glyph.

A generated code that collides retries once. A custom code that collides returns `409` for the caller to change.

A custom code is lowercased before it is stored, so `Site-C-EAC` and `site-c-eac` are the same link.

## Config

| Setting | Test | Prod | Purpose |
|---|---|---|---|
| `LINK_BASE_URL` | `https://test.projects.eao.gov.bc.ca` | `https://projects.eao.gov.bc.ca` | host used to compose `shortUrl`; set per environment in `azure/main.<env>.bicepparam` |
| `LINK_ALLOWED_HOSTS` | `gov.bc.ca` | `gov.bc.ca` | comma-separated allowlist of destination host suffixes; same default in both estates |

`azure/modules/api-function-flex.bicep` wires `LINK_BASE_URL` into the Flex app. A value not declared there is dropped on the next infra deploy. `LINK_ALLOWED_HOSTS` has no app setting: both environments use the `gov.bc.ca` default in `src/config.js`.

## Storage

Links live in the Cosmos NoSQL container `links`, partition key `/id` (the code itself), with no TTL. A redirect is a single-partition point read, and a code clash on create is a single-partition write. Links are permanent by design: only a hard `DELETE` removes one, and only the audit log can recover it.

## Traffic path

```
browser → Front Door route demi (/s/*) → APIM /api/s/{code} → demi-api GET /s/{code}
```

The `eagle-edge` Front Door rewrites `/s/{code}` to `/api/s/{code}` on API Management, where `demi-api` is mounted under `/api`. The `s` segment stays in the upstream URI. Dropping it would map `/s/projects` onto `demi-api`'s `/projects` route and expose the whole API anonymously.

The rewrite rule `demishortlink` in `eagle-edge` accepts one segment of 1 to 128 characters, `A-Z`, `a-z`, `0-9`, `_` and `-`, and refuses any other path under `/s`.

## Querying hits

Hit counts per code come from the Flex app's traces in Log Analytics (App Insights workspace mode):

```kql
AppTraces
| where Message contains "short link"
| parse Message with * "short link " code " hit=" hit
| summarize Hits = count(), Resolved = countif(hit == "true") by code
```
