# User data

DEMI stores saved map areas, saved search queries, interface preferences and the Workplans view state per user. There is no account entity: a Keycloak session token is the account, and the owner of every row comes from the verified token, never from a client-supplied id.

Routes are in `src/http/routes.js`, the controller in `src/controllers/nosql/userdata.js` and the repository in `src/repositories/userdata.js`.

## Storage

The Cosmos NoSQL container `userdata` in database `demi` has partition key `/userId`. Every read and write is therefore single-partition. `userId` is the caller's Keycloak `preferred_username`, lowercased, except in the `launchpad` row, so casing differences never split one user's rows across two owners.

Item `id` is `<type>:<key>`: `lasso:<slug>` for a saved map area, `query:<slug>` for a saved search query, the single row `prefs` for preferences, and the single row `workplans-view` for the Workplans view state. The `type` field repeats the discriminator so `GET /me/data` groups in one query. Polygon vertices (`ring`) are excluded from the indexing policy, because they are stored and never filtered on.

The single row `launchpad` holds an eagle-centre user's launchpad order and bookmarks. Its `id` and `type` are `launchpad`, and its `userId` is the Keycloak token `sub`, not `preferred_username`. The routes that write it are in [[Centre-Access-Model]] § Routes.

`azure/modules/cosmos-nosql.bicep` declares the container, and the account-scoped Cosmos DB Data Contributor role covers it. The container table is in [[Architecture]].

## `/me` routes

All eight routes require a Keycloak bearer token (`authMiddleware`) and no `requireWrite` gate. Any signed-in staff account reads and writes its own rows, because the partition key already scopes every call to the caller. A token with no `preferred_username` gets `403` on every route, so no caller shares an empty partition.

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/me/data` | — | `{ prefs, lassos, queries }`, one query across the caller's partition |
| PUT | `/me/lassos` | `{ name, ring }` | the saved lasso: `{ slug, name, ring, updatedAt }` |
| DELETE | `/me/lassos/:slug` | — | `{ message }`; `404` if the slug is not the caller's |
| PUT | `/me/queries` | `{ name, params }` | the saved query: `{ slug, name, params, savedAt }` |
| DELETE | `/me/queries/:slug` | — | `{ message }`; `404` if the slug is not the caller's |
| PUT | `/me/prefs` | `{ landing, perPage }` | the stored prefs: `{ landing, perPage }` |
| GET | `/me/workplans-view` | — | `{ minimizedActs, openProjects }`; two empty arrays when nothing is stored |
| PUT | `/me/workplans-view` | `{ minimizedActs, openProjects }` | the stored view: `{ minimizedActs, openProjects }` |

### Lassos (saved map areas)

`PUT /me/lassos` upserts by a slug derived from `name` (lowercased, non-alphanumeric runs collapsed to `-`). Saving under the same name replaces the existing area.

`ring` must be 3 to 500 `[longitude, latitude]` pairs, the GeoJSON order used everywhere in DEMI. A user holds at most 50 saved areas. The cap applies only when the slug is new, so re-saving an existing area never fails at the limit.

### Saved search queries

`PUT /me/queries` upserts by the same slug rule, so saving under a used name replaces that query. `params` is a search query string without the leading `?`, for example `record=documents&keywords=wildlife&scope=inside`. It is at most 2000 characters and may carry only `A-Z a-z 0-9 _ . % & = + , : * -`.

A user holds at most 50 saved queries, counted apart from lassos and checked only when the slug is new.

Nothing validates that the parameters still name a real record type or filter. The frontend replays a saved query against the search routes, and a stale one returns whatever the search engine makes of it. The Search screen's "Save this query" and the Overview screen's saved-query list build the same search URL from `frontend/src/search/saved-query.ts`.

### Preferences

`prefs` default to `{ landing: 'map', perPage: 6 }` when no row exists. `landing` must be one of the screen keys in `frontend/src/shell/screens.ts`, and `perPage` must be `6`, `12` or `24`.

The frontend writes `localStorage` first, so a change holds immediately and works signed out. When signed in, it also pushes the change through `PUT /me/prefs`, so the preference follows the user to another browser. See [[Frontend]].

### Workplans view

`PUT /me/workplans-view` replaces the person's whole `workplans-view` row, so the last write wins. The body holds exactly two lists and any other key is a `400`.

| Field | Holds | Limit |
|---|---|---|
| `minimizedActs` | the integers `1996`, `2002` and `2018` | no other value |
| `openProjects` | project ids | at most 1000 |

Both lists are stored without duplicates and sorted. The body is at most 64 KiB, as for every write on this page. Both routes exist only when `ENVIRONMENT` is `dev` or `test`. The public host refuses the path, and the demo site host serves it. The Workplans screen does not read it ([[Workplans-Screen]]).

## Audit

Reads are unaudited. Every write leaves one row through `auditEvent`:

| Action | Detail logged |
|---|---|
| `userdata.lasso.save` | slug, vertex count, whether it replaced an existing area; never the ring |
| `userdata.lasso.delete` | slug |
| `userdata.query.save` | slug, query string length, whether it replaced an existing query; never the query string |
| `userdata.query.delete` | slug |
| `userdata.prefs.update` | the new `landing`/`perPage` values |
| `userdata.workplansView.update` | the number of minimized Acts and open projects; never the ids |
