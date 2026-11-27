# Frontend

The DEMI staff frontend is a React app (Vite) in `frontend/` of repo `eagle-demi`, built to `frontend/dist`. This page lists its screens, their routes and what each talks to.

## Sign-in gate

Every route requires a Keycloak session carrying `staff`, `sysadmin` or `demi-admin`.

- An anonymous visitor sees the sign-in screen (`frontend/src/shell/SignIn.tsx`).
- An authenticated account without one of those roles is accepted by Keycloak and rejected by DEMI, which shows a message asking for the `staff` role.
- An authenticated staff account sees the shell.

`frontend/src/App.tsx` renders `<SignIn />` instead of the router until `isStaff` is true, so a typed URL cannot bypass it. There is no per-route guard.

## Shell

The header holds an environment pill, a "How this is built" info modal and the account menu (My account, Active sessions, Sign out). Below 900px the header's menu button opens the sidebar as a drawer. At 900px and above the sidebar is a rail with its own collapse toggle, a 48px strip when collapsed. It collapses and expands at once, with no slide.

Sign out sends `client_id` and `post_logout_redirect_uri` to Keycloak, plus `id_token_hint` when a token is on hand. The realm ignores `redirect_uri`, so a stray copy would leave the user on the Keycloak page.

The sidebar groups links from the screen registry, `frontend/src/shell/screens.ts`:

- Discover: Map Explorer, Search, AI Search Summary, AI Project Summary, Project details, Workplans.
- Account: Overview, Active sessions.
- Operate: eagle-notify, Short URLs.
- Reference: Access model, API documentation, API keys.

## Screens

Screen definitions and routes come from `frontend/src/routes.tsx` and `frontend/src/shell/screens.ts`.

| Screen | Route | Group | Backend |
|---|---|---|---|
| Overview | `/workspace` (`/profile` redirects here) | Account | identity from Keycloak token claims, preferences, saved areas and saved queries through `GET /me/data`, `PUT /me/prefs`, `/me/lassos`, `/me/queries` ([[User-Data]]) |
| Active sessions | `/sessions` | Account | current session only; not wired to a revoke endpoint |
| Map Explorer | `/map` | Discover | `GET /api/search`, boundary GeoJSON containers, saved areas through `/me/lassos` ([[User-Data]]) |
| Search | `/search` (`/index` and `/content` redirect here) | Discover | `GET /api/search`, record-type tabs (Projects, Documents, Activities, Notifications); documents tab scoped "Names & details" or "Inside documents" against Azure AI Search; row click opens a record detail dialog; "Save this query" stores the URL through `PUT /me/queries` ([[User-Data]]) |
| AI Search Summary | `/summary` | Discover | `GET /api/search/summary` |
| AI Project Summary | `/projects` (picker), `/projects/:id` | Discover | project record `GET /api/projects/:id`, document counts `GET /api/search`, stored summary `GET /api/projects/:id/summary` ([[ADR-013-Stored-Project-Summaries]]) |
| Project details | `/project-details` (picker), `/project-details/:id` | Discover | project record `GET /api/projects/:id`; NRPTI's public API, read from the browser; `GET /api/projects/:id/sheet-works` and `GET /api/sheet-works/summary`, staff only, dev and test only ([Project details screen](#project-details-screen)) |
| Workplans | `/workplans`, `/workplans/:projectId` | Discover | `GET /api/workplans`, staff only, dev and test only ([[Workplans-Screen]]) |
| eagle-notify | `/notify` | Operate | eagle-notify API; only wired when `NOTIFY_API_LOCATION` is set |
| Short URLs | `/links` | Operate | `/api/links`, grouped into My links and Shared links by `personal` ([[Short-Links]]) |
| Access model | `/rbac` | Reference | `POST /api/access/simulate`; the screen holds no rules of its own ([[Access-Checks-and-Credentials]]) |
| API documentation | `/developers` (`/api-docs` bounces to `/api/api-docs`, same origin) | Reference | raw `swagger.yaml`, dev and test only |
| API keys | `/keys` | Reference | `/api/admin/api-keys` |

## Project details screen

Sidebar entry "Project details", after AI Project Summary. `/project-details` is a project search over every project, the same list AI Project Summary uses. The 37 projects on the business list carry an "NRPTI" pill. Projects with works from the business spreadsheets carry up to three more badges: "1996 Act (n)", "2002 Act (n)" and "Switch cases (n)". Switch cases counts the works the public read would hide, the ones that replace a Track work and the ones shown only until Track has one. A "Show" filter narrows the picker to All projects, With sheet works, 1996 Act works, 2002 Act works or Switch cases. The badges and the filter come from `GET /api/sheet-works/summary`; until it answers, and when it fails, the picker shows neither. A row opens `/project-details/:id`: the project name, then one section per extra source.

There are two sections.

"NRPTI (CORE stand-in)": the project's NRPTI mines and compliance records. The browser reads NRPTI's public API directly, so nothing is stored in DEMI or browser storage. Match rules, filters and limits: [[Sources-and-Status]], "NRPTI mines and records". The DEMI CSP `connect-src` must list the NRPTI host, or the browser blocks the calls ([[Operating-DEMI-in-Azure]]).

"Business sheet works (1996 and 2002 Acts)", after the NRPTI section: the works loaded from the business spreadsheets, grouped by Act, oldest first, each with its phases and milestones. An Act with more than five works starts folded. It lists works the public read would hide and says so on the work. The data comes from `GET /api/projects/:id/sheet-works`, which answers staff only (access level 2 or narrower) and is registered only when `ENVIRONMENT` is `dev` or `test`. The section is missing when the route is not served or fails; a caller without staff access sees "Only staff can see the sheet works." Source and load: [[Sources-and-Status]], Sources table, row "Business works spreadsheets (1996 and 2002 Acts)".

Code: `frontend/src/screens/ProjectDetails.tsx`, `frontend/src/screens/NrptiPanel.tsx`, `frontend/src/api/nrpti.ts`, `frontend/src/screens/SheetWorksPanel.tsx`, `frontend/src/screens/sheet-works-badges.tsx`, `frontend/src/api/sheet-works.ts`.

## Workplans screen

Sidebar entry "Workplans", after Project details. The Overview, List, Pipeline and Lookahead views and the per-project Record page are on [[Workplans-Screen]].

## Overview screen

`/workspace` is the account home, reached from the account menu and the `/profile` redirect. It holds:

- **Identity:** name, email, IDIR, roles and groups, read-only from the Keycloak token. Roles are filtered to the ones DEMI checks.
- **Preferences:** landing screen and results per page ([[User-Data]] has the write path).
- **Saved map areas:** the caller's saved lassos beside a live MapLibre mini-map (`frontend/src/map/MiniMap.tsx`, loaded lazily). "Apply on map" carries one into Map Explorer's lasso filter.
- **Saved search queries:** name, a summary (record type, keywords, filter count, date), "Open in search" and "Delete".
- **Short links:** the links this account created, the same rows Short URLs lists under "My links".

## Map Explorer selection

Pins come from a clustered GeoJSON source (`clusterRadius` 60, `clusterMaxZoom` 9) drawn as HTML markers, not map layers. The selected marker is raised above the others and carries a gold ring and a one-shot arrival pulse. Everything else on the map dims while a selection is active: other markers, cluster bubbles, boundary polygons and wildfire pills.

Selecting centres the map on the marker, with a fly-in (`flyTo`) from a BC-wide view (zoom below 6) and a pan (`easeTo`) otherwise. A cluster does not expand (no spiderfy), so a project co-located with others is picked from the rail.

Escape, the detail card's close button, a click on the map background, and re-clicking the selected marker or rail row all deselect.

A saved lasso's filter chip shows the lasso's name instead of "Lasso area". An area applied from the Overview screen draws through the effects that redraw on selection and filter changes. Those rerun once the map's `onLoad` has fired (the `loaded` state in `MapExplorer.tsx`), so an area applied before the map finishes loading still lands.

## Styling

`@bcgov/design-tokens` and `@bcgov/bc-sans` supply the tokens and the BC Sans typeface. The app uses no FontAwesome and no Google Fonts.

`frontend/src/styles/vendor/` holds CSS copied from `eagle-design-kit` by `frontend/scripts/sync-design-css.sh`, plus `demi-admin.css`, a frozen copy that the script does not sync. CI runs it with `--check`, which compares instead of copying and exits non-zero on drift.

## Build and test

Run `yarn dev` for a local server, `yarn lint`, `yarn test` (Vitest) and `yarn build`, which writes to `frontend/dist`. `node scripts/e2e-smoke.mjs` smoke-tests a build against `yarn preview`. It needs Playwright 1.45 or newer with its Chromium, found on the module path or through `PLAYWRIGHT_MODULE`.

`design/README.md` in the `eagle-demi` repo describes how a design handoff becomes code.
