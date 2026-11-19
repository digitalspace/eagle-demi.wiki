# Frontend

The DEMI staff frontend is a React app (Vite) in `frontend/` of repo `eagle-demi`, built to `frontend/dist`. This page lists its screens, their routes and what each talks to.

## Sign-in gate

Every route requires a Keycloak session carrying `staff`, `sysadmin` or `demi-admin`.

- An anonymous visitor sees the sign-in screen (`frontend/src/shell/SignIn.tsx`).
- An authenticated account without one of those roles is accepted by Keycloak and rejected by DEMI, which shows a message asking for the `staff` role.
- An authenticated staff account sees the shell.

`frontend/src/App.tsx` renders `<SignIn />` instead of the router until `isStaff` is true, so a typed URL cannot bypass it. There is no per-route guard.

## Shell

The header holds an environment pill, a "How this is built" info modal and the account menu (My account, Active sessions, Sign out). Below 900px the header's menu button opens the sidebar as a drawer. At 900px and above the sidebar is a rail with its own collapse toggle, a 48px strip when collapsed.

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
| Workplans | `/workplans` | Discover | `GET /api/workplans`, staff only, dev and test only ([Workplans screen](#workplans-screen)) |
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

Sidebar entry "Workplans", after Project details. The screen shows every live work of the projects the caller may read, read only. The 2018 Act works come from Track. The 1996 and 2002 Act works come from the business spreadsheets loaded into DEMI.

A segmented control switches between four views, kept in the URL as `?view=timeline`, `list`, `pipeline` or `lookahead`. The default is the Timeline, and an unknown value falls back to it.

- **Timeline:** one collapsible panel per Act, each holding groups of lanes. A lane is one work, with its phases as bars and its dated events as markers. A closed lane's text says how the work ended. See "Timeline controls".
- **List:** a table sorted by attention, with the current phase, days in phase, next milestone, a lifecycle strip and the estimated decision. See "List table".
- **Pipeline:** five columns, Intake, Planning, Proponent time, Review and Decision. Each work is a card in the column of its current phase, and a work not yet started sits in Intake. The view never shows closed works.
- **Lookahead:** the milestones due from today to the end of a window of 30 days, 90 days (the default) or 6 months. The view never shows closed works.

### Timeline controls

The toolbar holds Sort, which orders the works inside every group, and the legend. Sort is Start date or Attention, and starts on Start date. The legend lists a kind only while some lane draws it. Below the toolbar, an "Acts" strip with one link per panel, shown when there is more than one, opens that panel and moves focus to it.

There is one panel per Act, 2018 first, then 2002 and 1996. Its head shows the Act, the years it covers, the number of works and how many are overdue. A panel with works starts open. While the shown works span two or more Acts, an Act with no shown work still gets an empty panel, closed. It says how many works in that Act the picked Work state hides, and offers "Show every work state" only when clearing the state would show a work in that Act. When the filters leave only one Act, only its panel shows.

Each panel has its own Group by (Project, Work type or Region, starting on Project) and its own Zoom (Month, Quarter, Year, Fit all). The 2018 panel starts on Quarter, with today in view; the others start on Fit all. The Today button shows when the panel holds a work that is not closed. At Fit all it switches the panel to Quarter, and at other zooms it scrolls to today.

A group is a small timeline of its own, with its own date axis and scale, so a group's span is the dates of its works only. Its head shows the span, the number of works and how many are overdue. Quarter cells shaded by how many works are active sit in the head of an open group. A folded group shows one bar per work instead. The today line is drawn only in a group that holds a work that is not closed, and only that group's axis reaches today.

A panel with more than 12 groups starts them folded, and a folded group draws no rows until it is opened.

Under the lanes of a group, an overview strip counts the works active in each quarter. Its window marks the part in view: drag it to pan, or focus it and use the arrow keys, because it is also a slider. At Fit all, and when the whole axis fits the screen, the strip is not drawn.

Lanes draw these markers over and under the phase bars:

- The decision day, labelled "Decision expected" when only an anticipated date is known.
- Extensions, interregnums and comment periods, as marks or bands over their days.
- Section 13 orders.
- Suspensions, from the suspension to the matching resumption. One with no resumption is drawn to the end of its phase, or to today while the work is open.
- Act switches, as a tag "To 2002 Act, 30 Apr 2003" or "From 1996 Act". When both parts of the work are shown, the tag is a button that opens the panel and group of the same project in the other Act and moves focus to its lane. Otherwise the tag is plain text.

A phase bound that is not a real date is drawn with a dashed edge that fades towards the unknown side, and the legend adds "Approximate dates". A missing start falls back to the latest day it can be, then to the end of the previous phase. A missing end falls back to the latest day it can be, then to the start of the next phase.

### List table

Four status tiles filter the table: Overdue in current phase, Next milestone ≤ 30 days, On track and Not started. Pressing a pressed tile clears it. Status unknown and Inactive works have no tile.

The sub-line of a closed row says how the work ended: its outcome with the certificate kind (PAC or EAC), or the work's state when it has no outcome.

The lifecycle strip packs the dated phases end to end, each sized by its days. An overdue phase is drawn out to the overrun and pushes later phases to the right. The column header reads "Lifecycle (start → end)".

The footer shows the row count and a "Show N more" button. The "Columns" and "Export" buttons beside them are disabled.

### Filters

Every view has one filter row above its content. It holds the controls below, and the choices stay when you switch views.

| Control | Views | Effect |
|---|---|---|
| Search works | all | Matches the work title, the project name and the work type name. |
| Work state | Timeline, List; Pipeline without Closed | In progress, Inactive or Closed. The Timeline shows every state until one is picked; the List and the Pipeline start on In progress. A picked state stays when you switch views. Clear it to show every state. |
| Act | all | 1996, 2002 or 2018. |
| Work type | all | Offers the types of the works that Work state and the hidden switch let through. |
| Status | Timeline | The open statuses: Overdue, Next ≤ 30 d, On track, Not started and Status unknown. |
| Phase | List | The current phase name. |
| Show replaced and hidden | all | Off, it leaves out works the public read would hide. |
| + Filter | Timeline, List, Pipeline | A disabled button. |

The Lookahead has no Work state filter, because it lists no closed or inactive works. Its filter row adds the Window toggle and a Milestone type filter (Phase start or Decision).

Rows for 1996 and 2002 Act works have a "Details" button in the Timeline and the List. Most of these works are closed, so the List shows their rows and buttons only when Work state is Closed or cleared. The Timeline shows them by default once their group is open. Open 2002 rows with no end data read Status unknown and show in the List by default.

The button opens a panel under the row with:

- the certificate kind (Project Approval Certificate or Environmental Assessment Certificate), the complexity and the Act transition;
- the project's region and proponent;
- the work's dates, outcome, phases with suspensions, milestones and comment periods.

The panel reads `GET /api/projects/:id/sheet-works` (see "Business sheet works" above). Track (2018 Act) rows have no Details button.

### Pipeline columns

A column shows 100 cards, then a "Show N more" button.

Cards sort by most days over the planned end first, then by the share of the phase used, then by title. Inactive and status-unknown works have no measured share, so they sort after the measured works, by title.

A work with no current phase uses its first open phase, and Review when it has none.

The column of a phase comes from the first rule that matches:

1. The phase name is in a fixed table. Examples: Initial Contact is Intake, Early Engagement is Planning, Application Development is Proponent time, Effects Assessment is Review, Referral is Decision.
2. The name contains "proponent": Proponent time.
3. The name ends with "decision": Decision.
4. The name contains "intake" or starts with "pre-ea": Intake.
5. The name contains "pre-", "planning" or "procedures": Planning.
6. The phase `stage` is in a second table (for example Pre-Application is Planning, Application Review is Review, Referral is Decision).
7. Otherwise Review.

Many Track phases have no `stage`, so the name rules decide most of them. Both tables are in `frontend/src/workplans/derive.ts`.

### Lookahead

The milestones are the start of each open phase whose start falls in the window, and each work's decision date when it falls in the window. Closed and inactive works add no milestones.

A decision shows once. The start row of the decision phase shows only when the decision date is outside the window.

Agenda rows for phases read "Previous → Next", the phase that ends and the phase that starts. The first phase has no previous name. The Decisions panel labels each decision "<phase> due".

A histogram of milestones per week sits above an agenda grouped by week. The bars have one colour, and the bar for the current week is solid. Weeks start on Monday, and the first holds today.

Only weeks with milestones have a bar. Pressing a bar scrolls the agenda so that week starts at the top of the list and moves keyboard focus to the week's heading. The last weeks stay lower in the list when too few rows follow them, and on a narrow screen the page scrolls only when the heading would be off screen.

Two side panels list the works overdue now, most days over first, and the decisions in the window. The overdue panel is not limited to the window.

The browser works out each status on the day it loads (`frontend/src/workplans/derive.ts`), first match wins:

1. Closed: the work was decided on or before today, is marked transitioned out, or has a Track work state of COMPLETED, CLOSED, WITHDRAWN or TERMINATED. A work flagged active can still be closed. A work flagged inactive is also closed unless rule 2 applies.
2. Inactive: a Track work flagged inactive whose state is IN_PROGRESS or SUSPENDED.
3. Status unknown: the current phase has no end date and the work has no decision date (sheet works only), or the current phase ends before it starts. Such a phase is never overdue.
4. Overdue: the current phase ended before today.
5. Not started: no phase has begun.
6. Next ≤ 30 d: the next phase start, or the decision date, is within 30 days.
7. On track: none of the above.

The data comes from `GET /api/workplans`, a staff route registered only when `ENVIRONMENT` is `dev` or `test`. Each work carries its `milestones`, and each milestone a `kind` set by the API: `extension`, `interregnum`, `suspension`, `resumption`, `comment-period`, `decision`, `section-13`, `act-transition` or `other`. The Timeline draws its markers from them, so the browser never reads Track event type ids. Elsewhere the screen shows a note in place of the views: "Workplans are served on dev and test only." for a 404, and "Only staff can see the workplans." for a 403. Route shape and access: [[Sources-and-Status]], Surfaces table.

Code: `frontend/src/screens/Workplans.tsx`, `frontend/src/workplans/`, `frontend/src/api/sheet-works.ts`.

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

`frontend/src/styles/vendor/` holds CSS copied from `eagle-design-kit` and `eagle-demi-admin` by `frontend/scripts/sync-design-css.sh`. CI runs it with `--check`, which compares instead of copying and exits non-zero on drift.

## Build and test

Run `yarn dev` for a local server, `yarn lint`, `yarn test` (Vitest) and `yarn build`, which writes to `frontend/dist`. `node scripts/e2e-smoke.mjs` smoke-tests a build against `yarn preview`. It needs Playwright 1.45 or newer with its Chromium, found on the module path or through `PLAYWRIGHT_MODULE`.

`design/README.md` in the `eagle-demi` repo describes how a design handoff becomes code.
