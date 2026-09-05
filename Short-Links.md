# Short links

`demi-api` mints short codes that redirect to a full URL, for print and campaign use where a long
`projects.eao.gov.bc.ca` link does not fit. A code is a Cosmos NoSQL document; resolving it is the
only anonymous path in this feature. Routes: `src/http/routes.js`. Controller:
`src/controllers/nosql/link.js`. Validation: `src/helpers/link-url.js`. Code generation and the
project link: `src/helpers/short-links.js`.

## Public redirect

`GET /s/{code}` — no authentication.

| Condition | Status | Headers | Body |
|---|---|---|---|
| Code exists | 302, `Location` = stored `url` | `Cache-Control: no-store` | none |
| Code missing or malformed | 404 | `Cache-Control: no-store` | static HTML page, "Link not found" |

The redirect is always 302, never 301: a repointed link must take effect on the next request, and a
cached permanent redirect on a printed poster can never be corrected. Every hit logs one line,
whether or not the code resolves:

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

Auth is `X-Api-Key` (registry key) or a Keycloak bearer token, realm `eao-epic`. GET needs any
privileged role (`sysadmin`, `staff`, `demi-admin`, `demi-service-read`, `demi-service-write`);
POST/PUT/DELETE need a write role (`sysadmin`, `staff`, `demi-admin`, `demi-service-write`). A
read-only credential gets `403` on a write. Full schema: `src/swagger/swagger.yaml`, paths
`/api/links` and `/api/links/{code}`.

A link object:

| Field | Type | Notes |
|---|---|---|
| `id` | string | the code; also the Cosmos id and partition key |
| `url` | string | destination, as validated when written |
| `note` | string or null | free text, e.g. a campaign name |
| `shortUrl` | string | `LINK_BASE_URL` + `/s/` + `id`, composed by the API |
| `createdAt` | string (ISO date) | |
| `createdBy` | string | Keycloak username or API key id |
| `updatedAt` | string (ISO date) or null | null until the link is repointed |
| `personal` | boolean | `false` (shared) unless set `true` at create time. A row with no `personal` field predates the flag and counts as shared |

`personal: true` hides the link from `GET /api/links` for every caller except its creator. `GET
/s/{code}` is unaffected — the redirect stays public for anyone holding the URL, regardless of the
flag. The Short URLs screen ([[Frontend]]) groups the list into My links and Shared links from this
same field.

The admin UI panel for creating and managing links is a client of these same routes.

## Project links

Every project with a public page carries one short link of its own. The code is stored on the
project document as `shortCode`, and the destination is the project's public page,
`LINK_BASE_URL` + `/p/` + the project's Eagle id. Only projects with an Eagle id get one: a
project without one has no public page to point at.

The link is minted by whichever job writes the project — the seed (`src/scripts/seed-nosql.js`) or
the nightly Track mirror (`src/scripts/sync-track-projects.js`). Both mint at most once per
project: a project that already has a code keeps it, so a link that has been printed or shared
keeps working. The link row is an ordinary shared link, `createdBy: system`, with the project name
as its note, and it answers on `/s/{code}` like any other.

`GET /api/projects/{id}` returns `shortCode` and, composed from it, `shortUrl`. The full URL is
never stored, only composed per environment, so a project record restored into another environment
cannot hand out that environment's host.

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

Omit `code` on create and the API generates one: 8 characters drawn from
`abcdefghjkmnpqrstuvwxyz23456789` (31 symbols, excludes `0 o 1 l i` so a printed code can be
retyped without guessing which glyph it is). A generated code that collides retries once; a custom
code that collides returns `409` for the caller to change. A custom code is lowercased before it is
stored, so `Site-C-EAC` and `site-c-eac` are the same link.

## Config

| Setting | Test | Prod | Purpose |
|---|---|---|---|
| `LINK_BASE_URL` | `https://test.projects.eao.gov.bc.ca` | `https://projects.eao.gov.bc.ca` | host used to compose `shortUrl`; set per environment in `azure/main.<env>.bicepparam` |
| `LINK_ALLOWED_HOSTS` | `gov.bc.ca` | `gov.bc.ca` | comma-separated allowlist of destination host suffixes; same default in both estates |

`LINK_BASE_URL` is an app setting, set per environment in `azure/main.<env>.bicepparam` and wired
into the Flex app by `azure/modules/api-function-flex.bicep`: a value not declared there is dropped
on the next infra deploy, not merely left unchanged. `LINK_ALLOWED_HOSTS` has no app setting; both
environments run on the `gov.bc.ca` default in `src/config.js`.

## Storage

Cosmos NoSQL container `links`, partition key `/id` (the code itself), no TTL. A redirect is a
single-partition point read; a code clash on create is a single-partition write. Links are
permanent by design — there is no expiry, only a hard `DELETE`, and deleting one is unrecoverable
except through the audit log.

## Traffic path

```
browser → eao-nginx location ^~ /s/ → APIM /api/s/{code} → demi-api GET /s/{code}
```

`eao-nginx` proxies `/s/` to `/api/s/` on API Management, where `demi-api` is mounted under
`/api`. The `/s/` segment stays in the upstream URI. Dropping it would map `/s/projects` onto
`demi-api`'s `/projects` route and expose the whole API anonymously. Config: `conf.d/server.conf.tmpl` in `eao-nginx`, the `location ^~ /s/`
block.

## Querying hits

Hit counts per code, from the Flex app's traces in Log Analytics (App Insights workspace mode):

```kql
AppTraces
| where Message contains "short link"
| parse Message with * "short link " code " hit=" hit
| summarize Hits = count(), Resolved = countif(hit == "true") by code
```
