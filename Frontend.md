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

Header: environment pill, "How this is built" info modal, account menu (Profile, Active sessions,
Sign out).

Sidebar: grouped links from the screen registry, `frontend/src/app/shell/screens.ts`. Groups:
Discover, Operate, Access, Developers. Profile and Active sessions are reachable by URL and the
account menu but not listed in the sidebar.

## Screens

| Screen | Route | Group | Backend |
|---|---|---|---|
| Map Explorer | `/map`, `/boundaries` | Discover | `GET /api/search`, boundary GeoJSON containers, saved areas through `/me/lassos` — see [[User-Data]] |
| Index Search | `/search` (redirects `/index`) | Discover | `GET /api/search`, `Project` + `Document` datasets |
| Document Content Search | `/search?dataset=DocumentChunk` (`/content`) | Discover | `GET /api/search`, `DocumentChunk` dataset, Azure AI Search |
| AI Summary | `/search/summary` (`/summary`) | Discover | `GET /api/search/summary` |
| Document Intake | `/documents/extract` (`/intake`) | Operate | `POST /api/documents/extract` |
| eagle-notify | `/notify` | Operate | eagle-notify API; only wired when `NOTIFY_API_LOCATION` is set |
| Short URLs | `/links` | Operate | `/api/links`, grouped into My links and Shared links by `personal` — see [[Short-Links]] |
| Access model | `/rbac` | Access | client-side explainer of the RBAC ladder; calls `GET /api/me` |
| API documentation | `/api-docs` (opens `/api/api-docs`, same origin) | Developers | raw `swagger.yaml`, dev and test only |
| API keys | `/keys` | Developers | `/api/admin/api-keys` |
| Profile and preferences | `/profile` | (account menu) | Keycloak token claims; preferences sync through `GET/PUT /me/prefs`, localStorage is the fallback — see [[User-Data]] |
| Active sessions | `/sessions` | (account menu) | current session only; not wired to a revoke endpoint |

Screen definitions and this table's routes come from `frontend/src/app/app.routes.ts` and
`frontend/src/app/shell/screens.ts`.

## Styling

`@bcgov/design-tokens` and `@bcgov/bc-sans` supply tokens and the BC Sans typeface. No
FontAwesome, no Google Fonts.

`frontend/src/styles/vendor/` holds CSS copied from `eagle-design-kit` and `eagle-demi-admin`.
`frontend/scripts/sync-design-css.sh` copies it; `--check` compares instead and exits non-zero on
drift, used in CI.

## Design references

`design/README.md` and `design/handoffs/2026-08-28-revision/` in the `eagle-demi` repo hold the
design handoff material for this shell.
