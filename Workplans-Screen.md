# Workplans screen

The Workplans screens show every shown work of the projects the caller may read, read only. The 2018 Act works come from Track. The 1996 and 2002 Act works come from the business spreadsheets loaded into DEMI.

The rest of the React app is on [[Frontend]].

## Routes and data

| Route | Screen |
|---|---|
| `/workplans` | The four views below; the sidebar entry "Workplans" opens it. |
| `/workplans/:projectId?act=<year>` | The Record page: one project under one Act. |

Both routes read `GET /api/workplans` through one cached request. The route is staff only and registered only when `ENVIRONMENT` is `dev` or `test`. Route shape and access: [[Sources-and-Status]], Surfaces table.

The server stores each person's minimized Acts and open projects at `/api/me/workplans-view`. The screens do not read it. Route, limits and gate: [[User-Data]].

The screens show "Workplans are served on dev and test only." for a 404 and "Only staff can see the workplans." for a 403.

Each work carries `milestones`, and each milestone a `kind` set by the API: `extension`, `interregnum`, `suspension`, `resumption`, `comment-period`, `decision`, `section-13`, `act-transition`, `submission` or `other`. `submission` is Track event type 8. The Record page lists it under Submissions, and the Overview shows it like `other`. The screens read the `kind`, so the browser never reads Track event type ids.

The API leaves out the Track copies that a sheet work replaces. A sheet work lists them in `replaces`, and the Record page tags that work "Also recorded in Track". A sheet work with no outcome of its own shows the outcome of its hidden Track copy, labelled "(from Track)", with the sheet's own dates.

### Payload

Each row of `GET /api/workplans` is one work. Some fields come from outside the work itself.

- `team` and `staff`: on a Track work, the work's team and its active staff, as the nightly Track sync stored them ([[Sync-Architecture]], "Track works"). Each staff entry holds `name`, `role`, `username` and `email`, and no phone number. A sheet work that replaces a Track work carries the team and staff of the first Track work in its `replaces`. A sheet work that replaces none has `team` null and `staff` empty. The staff are read from a stored side document, outside the visibility dials, so the route refuses callers above level 2 (staff).
- `activityGroup`: one value per project, the same on every row of it. It is `active`, `did-not-proceed`, `no-longer-regulated` or `steady-state`, decided in that order:
  1. `active`: a shown work of the project is running, of any type, so an amendment counts.
  2. An ending decision: no work is running and the project's EA decision ends its time with the EAO. Case and surrounding spaces do not matter. The decision picks the group:
     - `did-not-proceed`: the project did not make it and was not built. The decisions are `Withdrawn`, `Application Withdrawn`, `Terminated`, `Assessment Terminated`, `Certificate Refused` and `Certificate Expired`.
     - `no-longer-regulated`: the project exists but the EAO does not regulate it. The decisions are `Regulatory Transfer`, `Project Designated Non-Reviewable` and `Not Designated Reviewable`.
  3. `active`: no work is running, the project has no decision yet, and a shown work is paused. No decision means the stored decision is missing or `In Progress`. A paused work is a Track work that Track marks inactive while its state is in progress or suspended, or a work in state `inactive`.
  4. `steady-state`: everything else. Decisions such as `Certificate Not Required`, `Exemption Order` and `Pre-EA Act Approval` do not end a project.

  A project with an ending decision and a running work is `active`. A project with a certificate or any other decision is not moved by the paused rule. The group follows what the caller may read. A caller who may not read the project's EA decision gets the group computed without it. That project is `active` or `steady-state`, never `did-not-proceed` or `no-longer-regulated`. The paused rule does not apply to it. The decision itself is never in the payload. The list of names is `ENDED_GROUP_OF` in `src/domain/workplans-activity.js`. `completed` is not a project group. It stays a work state. The screens do not read `activityGroup`.
- `projectEpd` and `projectLead`: one person per project, the same on every row of it. Each is `{name, username, email}`, or null when no shown work gives one. The screens do not read them.
  - `projectEpd`: the Responsible EPD of the shown work with the latest start date that has one. A work with no start date comes last, and ties go by work id. A paused work counts here in every group.
  - `projectLead`: the Work Lead of the first shown work that has one. Ongoing works (running, or paused in an `active` project; latest start first) come first. Upcoming works (start after today, nearest first) come next, then works decided in the last 90 days (latest decision first). A paused work in a project of any other group is left out of all three tiers. A project with none of these, as most `steady-state` projects, has null.

## Views

A segmented control switches between four views, kept in the URL as `?view=timeline`, `list`, `pipeline` or `lookahead`. The default is the Timeline, and an unknown value falls back to it.

- **Timeline:** the Overview, one section per Act. See "Overview".
- **List:** a table sorted by attention, with the current phase, days in phase, next milestone, a lifecycle strip and the estimated decision. See "List table".
- **Pipeline:** five columns, Intake, Planning, Proponent time, Review and Decision. Each work is a card in the column of its current phase, and a work not yet started sits in Intake. The view never shows closed works.
- **Lookahead:** the milestones due from today to the end of a window of 30 days, 90 days (the default) or 6 months. The view never shows closed works.

## Overview

The Overview lists every project under each Act it has works in. It has one section per Act, in the order 2018, 2002, 1996, and one row per project in a section. The Overview has its own controls, so the shared filter row is not drawn on it.

### Controls

| Control | Effect | URL param |
|---|---|---|
| Search | Matches the project name or ID, or a work's title or type. A project found only through a work shows the works that match. | `q` |
| Sort by | Start date (default), Name, Current phase, Days over time limit, Next decision date, Decision date or Longest assessment. | `sort` |
| Work type | Toggle buttons: Assessments, Amendments, Extensions, Substantial starts, Other. A pressed button shows that type. | `types` lists the types switched off |
| State | All (default), In progress or Finished, each with a row count. | `state` |
| Phase | The phase of the work in progress that a row names; Any by default. | `phase` |
| Assigned to | Anyone (default), or a staff name. Keeps works that name that person as lead, Responsible EPD or team member. | `who` |
| Team | Any (default), or an EAO team. Keeps works of that team. | `team` |
| Over a time limit | A checkbox that keeps rows with a phase past a time limit set in law. | `over=1` |

Assigned to and Team read the staff and team of each work ([[#payload]]). Their lists hold the names and teams found on the loaded works, and a work with no staff counts as unassigned. When either is set, works with no staff are hidden, and a note under the filters counts them.

A default value drops its param, so a plain Overview has a plain URL. Back from a record restores the controls, focuses the row that was open and highlights it for a few seconds.

A "Jump to" line holds one link per Act. The Time scale control sets the zoom to Whole range (default), 10, 5, 2 or 1 years.

It also has Zoom out, Zoom in and Today buttons and a "Go to year" select. An Act with no dates in the picked year stays where it is, and the status line names it. The zoom is the URL param `zoom`.

From the whole range, a zoom opens each Act on today when it has work in progress, otherwise on its latest dates. Between zoom levels the Act keeps its centre date. Today is off at the whole range.

### Act sections

Each Act head sticks to the top while its rows scroll. It holds the Act name, which is a button that folds the section, the date axis and the scroll window. A folded Act keeps the height of its head, so the name stays in place.

The scroll window is a strip of the whole axis with a box over the part in view. Drag the box or press the strip to scroll. It is also a slider: the arrow keys, Page Up, Page Down, Home and End scroll it, and its value text reads "Showing Jan 2010 to Dec 2014".

Bars behind the box show how many of the shown works are active in each quarter.

An Act with no row left after the filters says so under its head. The rows box is a focusable region: the arrow keys scroll it sideways.

### Rows

Only the project name and the work names are links to the Record page. A click on the rest of a row does nothing.

A project that has works besides its assessment has an arrow button before its name. A project with only an assessment has no button. A project with the button starts collapsed. The button shows the other works as lines below the project's own line, and hides them again.

Collapsed or expanded, the project's own line shows the assessment only. These lines are always there:

1. The head line: the project name, a link to the Record page, and "ID" with the project number.
2. The assessment's state, with "Assessment" in bold, then where it is ("Day 12 of Application Review, planned 30 days") or the last decision. The assessment's marks sit on the head line's track. A project with no assessment under the Act has the name only.
3. The assessment's tags: "N days over limit", "Decision overdue" in red, and "Dates conflict" in yellow.

An expanded project adds one line for each other work, by start date. A work line holds the work's name as a link to the Record page, its state and its tags, and the work's marks sit on its track. Each tag sits under the line it belongs to.

A phase with a planned length and no time limit in law shows "planned N days" and never an over tag.

The track holds the marks. A link such as "‹ 2002 Act" or "2018 Act ›" sits where the work continues in an earlier or later Act. It jumps to that project's row, opens the Act if it is folded, and clears any filter that hides the row.

### Bars and markers

Bars are anything that takes time. Phase colours follow the process, and overlapping work drops to the next free line.

A bar can be the current phase, a planned phase drawn fainter, the part past a time limit, or a suspension. A phase with no recorded start draws a hatch, and one with no recorded end draws an arrow.

Markers are single dates. Decisions are circles: go, refused or terminated, withdrawn, other, planned or overdue.

Other markers are time limit extensions, moves to another Act, one-day works, dates that conflict and phases with a missing date. Calendar lines show today and the day each Act took effect.

Extra Time is a phase colour for 1996 and 2002 works that have a Start Extra date. It is not a Track phase: it runs from Start Extra to the next phase with no time limit. In the Pipeline it sits in Review.

A round "Legend" button at the bottom right opens a panel with three columns: phase colours; bars and links to other Acts; markers and calendar lines.

### Popups

A mark opens a popup on hover or focus. The popup names the work, the mark type and its detail rows. Hover popups close 200 ms after the pointer leaves.

Click, Enter or Space pins the popup. A pinned popup stays until Escape, a press outside it, or focus leaving it.

Only the earliest mark of a row is a tab stop. Left Arrow, Right Arrow, Home and End move along the row's marks. Tab from a pinned mark goes into the popup link.

### Popup links

| Link | Marks | Opens |
|---|---|---|
| View workplan | Planned and overdue decisions | The Record page for that project and Act, in the same tab. |
| Find phase documents | Phase bars, no recorded start or end | eagle-admin's document list, filtered to the phase's start and end dates, in a new tab. |
| Find decision documents | Decided circles | The list, from the decision day to 30 days after it, in a new tab. |
| Find extension documents | Time limit extensions | The list, from the extension day to 30 days after it, in a new tab. |

The three "Find" links open a date-filtered list at `<EAGLE_ADMIN_URL>/p/<eagle id>/project-documents`, not one document, because Eagle documents carry no work or phase id. No link shows when the project has no Eagle project id, when the admin base URL is empty, or when the entry starts after today.

`EAGLE_ADMIN_URL` is a key of `frontend/public/env.js`. It is '' on dev and prod, which have no eagle-admin app, and `https://test.projects.eao.gov.bc.ca/admin` on test. `scripts/point-env-js.sh` writes it ([[CI-Deploy-Workflows]]).

## Record page

The Record page shows one project's works under one Act. It reads `act` from the URL, and a project with no works shows "No works for project N".

The header holds:

- "Back to all works", which returns to the Overview with its controls;
- a project picker that searches by name or number;
- the project name, a state tag, a list of facts, and a stepper of the Acts the project has works under.

The facts are Project, Act, Work state, Started or Continued, and Decision, Decision planned or the move to another Act. Extended, Suspended, Total allotted days and Projected follow when they apply.

Work state reads like "In progress, active", and Projected is marked as a warning when it passes the allotted days. A project with no assessment under the Act shows Project, Act and "Assessment: none under this Act".

A People table follows the facts: one row per work with Work, Work state, Work lead, Responsible EPD and Team members, and a Team column when the works differ. It shows only for works whose `staff` list is not empty, which are Track works with a stored staff entry and the sheet works that replace one. A Team fact shows when every work shares one team.

The Timeline block has the Overview's zoom buttons, a range line and the chart rows. The Assessment group holds the assessment. The After the certificate group holds amendments, extensions and substantial starts, or a "No later works" row that says why there are none.

A later work with a Track record behind it carries the tag "Also recorded in Track". A "N changes" link on a row jumps to its part of the Time limit changes block. A key row lists the marks drawn, and "All marks" opens the full key.

Three blocks follow the chart:

- Time limit changes: one part per phase with extensions or suspensions. A part has a summary and a table of changes with day totals.
- Events: filter buttons and one list in date order with the columns Date, Event and Phase. An entry lights its mark on the chart, and a pressed entry offers "Show on chart". A record with more than 15 entries starts on decisions and milestones only.
- Notes on this record: warnings first, such as a gap between phases, then information such as a start with no recorded date.

The summary of a Time limit changes part lists Time limit (Planned length for a phase with no limit in law), Extended, Suspended and Days taken. A phase with a time limit in law adds Time allowed, Deadline, and Overage or Days left. A planned extension is not counted until it has an actual date.

The table has the columns Change, Section, From, To and Days. From reads Date, and To is left out, when no change spans dates. Days reads Days extended when every change is an extension.

The filter buttons are All, Decisions, Comment periods and Milestones. Submissions joins them when the record has Track submission events. A planned entry carries the tag "Planned" or "Date passed".

The later works have their own short list beside the events, with the 5 newest and a "Show all" button.

## List table

Four status tiles filter the table: Overdue in current phase, Next milestone ≤ 30 days, On track and Not started. Pressing a pressed tile clears it. Status unknown and Inactive works have no tile.

The sub-line of a closed row says how the work ended: its outcome with the certificate kind (PAC or EAC), or the work's state when it has no outcome.

The lifecycle strip packs the dated phases end to end, each sized by its days. An overdue phase is drawn out to the overrun and pushes later phases to the right. The column header reads "Lifecycle (start → end)".

The footer shows the row count and a "Show N more" button. The "Columns" and "Export" buttons beside them are disabled.

## Filters

The List, Pipeline and Lookahead share one filter row above their content. The choices stay when you switch views.

| Control | Views | Effect |
|---|---|---|
| Search works | all | Matches the work title, the project name and the work type name. |
| Work state | List; Pipeline without Closed | In progress, Inactive or Closed. Both views start on In progress. Clear it to show every state. |
| Act | all | 1996, 2002 or 2018. |
| Work type | all | Offers the types of the works that Work state lets through. |
| Phase | List | The current phase name. |
| + Filter | List, Pipeline | A disabled button. |

The Lookahead has no Work state filter, because it lists no closed or inactive works. Its filter row adds the Window toggle and a Milestone type filter (Phase start or Decision).

Rows for 1996 and 2002 Act works have a "Details" button in the List. Most of these works are closed, so the List shows their rows and buttons only when Work state is Closed or cleared. Open 2002 rows with no end data read Status unknown and show by default.

The button opens a panel under the row with:

- the certificate kind (Project Approval Certificate or Environmental Assessment Certificate), the complexity and the Act transition;
- the project's region and proponent;
- the work's dates, outcome, phases with suspensions, milestones and comment periods.

The panel reads `GET /api/projects/:id/sheet-works` (see "Business sheet works" on [[Frontend]]). Track (2018 Act) rows have no Details button.

## Pipeline columns

A column shows 100 cards, then a "Show N more" button. Cards sort by most days over the planned end first, then by the share of the phase used, then by title. Inactive and status-unknown works have no measured share, so they sort after the measured works, by title.

A work with no current phase uses its first open phase, and Review when it has none. The column of a phase comes from the first rule that matches:

1. The phase name is in a fixed table. Examples: Initial Contact is Intake, Early Engagement is Planning, Application Development is Proponent time, Effects Assessment and Extra Time are Review, Referral is Decision.
2. The name contains "proponent": Proponent time.
3. The name ends with "decision": Decision.
4. The name contains "intake" or starts with "pre-ea": Intake.
5. The name contains "pre-", "planning" or "procedures": Planning.
6. The phase `stage` is in a second table (for example Pre-Application is Planning, Application Review is Review, Referral is Decision).
7. Otherwise Review.

Many Track phases have no `stage`, so the name rules decide most of them. Both tables are in `frontend/src/workplans/derive.ts`.

## Lookahead

The milestones are the start of each open phase whose start falls in the window, and each work's decision date when it falls in the window. A decision shows once: the start row of the decision phase shows only when the decision date is outside the window.

Agenda rows for phases read "Previous → Next", the phase that ends and the phase that starts. The first phase has no previous name. The Decisions panel labels each decision "<phase> due".

A histogram of milestones per week sits above an agenda grouped by week. Weeks start on Monday, and the first holds today. Only weeks with milestones have a bar, and pressing a bar scrolls the agenda to that week and moves focus to its heading.

Two side panels list the works overdue now, most days over first, and the decisions in the window. The overdue panel is not limited to the window.

## Status rules

The List, Pipeline and Lookahead work out each status in the browser on the day it loads (`frontend/src/workplans/derive.ts`), first match wins:

1. Closed: the work was decided on or before today, is marked transitioned out, or has a Track work state of COMPLETED, CLOSED, WITHDRAWN or TERMINATED. A work flagged active can still be closed. A work flagged inactive is also closed unless rule 2 applies.
2. Inactive: a Track work flagged inactive whose state is IN_PROGRESS or SUSPENDED.
3. Status unknown: the current phase has no end date and the work has no decision date (sheet works only), or the current phase ends before it starts. Such a phase is never overdue.
4. Overdue: the current phase ended before today.
5. Not started: no phase has begun.
6. Next ≤ 30 d: the next phase start, or the decision date, is within 30 days.
7. On track: none of the above.

## Code

`frontend/src/screens/Workplans.tsx`, `frontend/src/screens/WorkplanRecord.tsx`, `frontend/src/workplans/`, `frontend/src/api/sheet-works.ts`, `frontend/src/config.ts`.
