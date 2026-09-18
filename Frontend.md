# Frontend

Angular app in `frontend/` (repo `eagle-demi`), built to `frontend/dist`. Reference for the
screens, their routes, and what each talks to.

## Sign-in gate

Every route requires a Keycloak session carrying `staff`, `sysadmin`, or `demi-admin`.

- Anonymous visitor: sees the sign-in screen (`frontend/src/app/shell/sign-in.component.ts`).
- Authenticated account without one of those roles: Keycloak accepts the sign-in, DEMI rejects it
  and shows a message asking for the `staff` role.
- Authenticated staff account: sees the shell.

`frontend/src/app/app.component.html` renders the gate in place of the router outlet, so a typed
URL cannot bypass it. There is no per-route guard.

## Shell

Header: environment pill, "How this is built" info modal, account menu (My account, Active
sessions, Sign out).

Sidebar: grouped links from the screen registry, `frontend/src/app/shell/screens.ts`. Groups:
Discover (Map Explorer, Search, AI Summary), Account (Overview,
Active sessions), Operate (eagle-notify, Short URLs), Reference (Access model, API documentation,
API keys).

## Screens

| Screen | Route | Group | Backend |
|---|---|---|---|
| Overview | `/workspace` (`/profile` redirects here) | Account | identity from Keycloak token claims, preferences and saved areas through `GET /me/data`, `PUT /me/prefs`, `/me/lassos` — see [[User-Data]] |
| Active sessions | `/sessions` | Account | current session only; not wired to a revoke endpoint |
| Map Explorer | `/map`, `/boundaries` | Discover | `GET /api/search`, boundary GeoJSON containers, saved areas through `/me/lassos` — see [[User-Data]] |
| Search | `/search` (`/index` and `/content` redirect here) | Discover | `GET /api/search`, record-type tabs (Projects, Documents, Activities, Notifications); documents tab scoped "Names & details" or "Inside documents" against Azure AI Search; row click opens a record detail dialog; "Save this query" stores the URL through `PUT /me/queries` — see [[User-Data]] |
| AI Summary | `/search/summary` (`/summary`) | Discover | `GET /api/search/summary` |
| Project summary | `/projects/:id` | Discover | project record `GET /api/projects/:id`, document counts `GET /api/search`, stored summary `GET /api/projects/:id/summary` — see [[ADR-013-Stored-Project-Summaries]] |
| eagle-notify | `/notify` | Operate | eagle-notify API; only wired when `NOTIFY_API_LOCATION` is set |
| Short URLs | `/links` | Operate | `/api/links`, grouped into My links and Shared links by `personal` — see [[Short-Links]] |
| Access model | `/rbac` | Reference | client-side explainer of the RBAC ladder; calls `GET /api/me` |
| API documentation | `/developers` (`/api-docs` bounces to `/api/api-docs`, same origin) | Reference | raw `swagger.yaml`, dev and test only |
| API keys | `/keys` | Reference | `/api/admin/api-keys` |

Screen definitions and this table's routes come from `frontend/src/app/app.routes.ts` and
`frontend/src/app/shell/screens.ts`.

## Overview screen

`/workspace` is the account home, reached from the account menu and the `/profile` redirect. It
holds:

- **Identity** — name, email, IDIR, roles and groups, read-only from the Keycloak token. Roles are
  filtered to the ones DEMI checks.
- **Preferences** — landing screen and results-per-page, editable here; see [[User-Data]] for the
  localStorage-first, sync-when-signed-in write path.
- **Saved map areas** — a selector list of the caller's saved lassos next to a live Leaflet
  mini-map. Picking one previews it on the mini-map; "Apply on map" carries it into Map Explorer's
  own lasso filter; each row can be deleted.
- **Short links** — the links this account created, the same rows Short URLs lists under "My
  links".

## Map Explorer selection

markercluster gives a clustered marker no DOM node to highlight, so selecting a project checks its
marker out of the cluster group and adds a clone to a dedicated Leaflet pane, `selected-marker`.
The clone carries a gold ring and a one-shot arrival pulse, is visible at every zoom, and sits above
any marker sharing its coordinates. Everything else on the map — other markers, cluster bubbles,
boundary polygons, wildfire pills — dims while a selection is active. Selecting always centres the
map on the marker: a fly-in from a BC-wide view (zoom below 7), a pan otherwise.

Four doors reach the one deselect: the detail card's close button, Escape, a click on the map
background, and re-clicking the selected rail row (a toggle). Clicking the selected marker itself
also deselects.

A saved lasso's filter chip shows the lasso's name instead of a generic "Lasso area" label.

## Styling

`@bcgov/design-tokens` and `@bcgov/bc-sans` supply tokens and the BC Sans typeface. No
FontAwesome, no Google Fonts.

`frontend/src/styles/vendor/` holds CSS copied from `eagle-design-kit` and `eagle-demi-admin`.
`frontend/scripts/sync-design-css.sh` copies it; `--check` compares instead and exits non-zero on
drift, used in CI.

## Design references

`design/README.md` and `design/handoffs/2026-08-28-revision/` in the `eagle-demi` repo hold the
design handoff material for this shell.
