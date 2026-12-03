# Native list reads

The native list endpoints `/documents`, `/projects`, `/updates` and `/notifications` read from Cosmos or the index. The mirror lists read from Cosmos only. This page owns their store choice, paging, sort keys and filters.

`GET /search` routing and query building: [[Search-Query-Construction]]. Index fields: [[Search-Index-Reference]]. Keyword search inside documents: [[Deep-Search-Queries]].

## Native document lists choose a store

`GET /documents` reads one project's plain list, and an `ids=` read, from Cosmos. A plain list is a `project` or `ids` parameter with no `q`, `sort`, `displayNameContains`, `isFeatured`, `legislation` or date filter. Every other list pages in the index, cross-project lists without `q` included.

The Cosmos list reads by overfetch-and-slice against a repository that clamps `maxItemCount` to 1000. The container indexes neither `datePosted` nor `displayName`, so it cannot page or order a large project.

The Cosmos list sorts on `c.id`. Without `ORDER BY` the SQL API gives no order, and the search controller pages by re-running the query and slicing. A single-property `ORDER BY` drops rows that lack the property, and `id` is never missing.

One `projectId` option, a value or a list, feeds both the count and the read. The two cannot be built from different inputs, which would leak the size of a set the caller cannot see.

Index-path list metadata is stale by up to the indexer's `PT5M` pass. Visibility is not, because `setDocumentPublished` and the project cascade write ACLs straight into the index. Update-form images are left out on both paths.

## Native GET /documents

Paging uses `page` (from 1), `pageSize` and `count=true`. The index returns the page and `@odata.count` in one request, and `x-total-count` is that count.

On the index path these are a 400:

- a `pageSize` above 500
- a filter or contains filter with no index column, because the Cosmos re-read does not apply `CONTAINS` and the filter would vanish
- any flag parameter (see "Native list filters, shared by every kind")

The index returns only ids. The rows are re-read from Cosmos by id, which applies each record's own field dials, and put back in index order. A stale index makes a page short; it does not leak.

Order follows `orderby`, always ending in `id` so pages do not overlap:

| Request | Order |
|---|---|
| `sort` named | that key's index column (below), that key's tie-break if it has one, then `id` |
| `q`, no `sort` | relevance (`search.score() desc`), then `id` |
| no `q`, no `sort` | `datePosted desc`, `createdAt desc`, then `id` |

Documents posted on one day share a `datePosted` (the day's midnight). A `datePosted` sort breaks that tie on `createdAt`, the upload time, in the sort's own direction, then `id`.

Eagle rows hold no `createdAt`. Among rows of one day they come after the uploads descending and before them ascending, and they keep `id` order among themselves.

Sort keys take a `-` prefix for descending: `datePosted`, `displayName` (column `displayNameSort`), `sortOrder`, `type`, `milestone`, `projectPhase`, `documentAuthorType`, `isPublished`, `legislation`, `isFeatured`, `documentAuthor` (column `documentAuthorSort`). Most rows hold `sortOrder` 0, so a `sortOrder` sort breaks ties by `datePosted desc`, then `displayNameSort asc`, then `id`. Any other key is a 400.

| Filter | Takes |
|---|---|
| `project` | alias of `projectId`; several values |
| `typeId`, `milestoneId`, `projectPhaseId`, `documentAuthorTypeId` | several values each |
| `legislation` | several values, each matching `^\d{1,4}$` |
| `isFeatured` | one value, `true` or `false` |
| `datePostedStart`, `datePostedEnd` | one `YYYY-MM-DD` day each; the end day is included |
| `displayNameContains` | a name match, see "Contains filters" |

These values reach the index as unquoted literals. Each is checked before any OData is built, and a bad value is a 400, because `legislation=1) or (true` would otherwise close the ACL clause and expose `@odata.count`.

The `searchVis` clause is sent only when `q` is present. Its definition: [[Search-Index-Reference]] "searchVis on documents".

## Native list filters, shared by every kind

Every native list parses its query with `parseNativeQuery` (`src/helpers/native-query.js`). These are a 400:

- a parameter the kind does not declare
- a control parameter (`page`, `pageSize`, `count`, `sort`, `q`, `ids`) or single-value filter given twice
- a sort key outside the kind's list, `cannot sort on: <key>`

A sort or filter on a field the caller cannot see is a 400 before any read. A caller below staff who filters on a staff-only field gets `[<entity>] cannot filter on a field this caller cannot see: <field>`. Every sort key has an included path in the container's index policy (`azure/modules/cosmos-nosql.bicep`), because Cosmos cannot serve an `ORDER BY` on an unindexed path.

On a Cosmos read, `sort=` also honours the record's own dial on the sort field. A row whose dial hides that field from the caller is left out of the list and of `count=true`. `/project-records` always sorts, by `name` unless `sort` is given, so this applies to its default view.

A Cosmos list with no `sort=` gets the same check on its default order field: `name` for projects, `dateStarted` for comment periods, and the kind's own default for the rest. A row whose dial hides that field from the caller is left out of the list, of `x-total-count` and of `GET /api/counts?kind=projects`. A `sort=` on another field checks only that field, and `q=` lists, `/project-records` and suggest are unchanged.

Lists and organizations read through `src/repositories/lists.js` and have no such check.

| Shape | Wire | Rule |
|---|---|---|
| exact | `field=value` | A repeatable filter takes several values, at most 100, matched as `in`. Others take one. |
| range | `fieldStart`, `fieldEnd` | One `YYYY-MM-DD` calendar day each, UTC. Start is from 00:00:00.000, end to 23:59:59.999, so the end day is included. A bad day is a 400. |
| contains | `fieldContains` | Case-insensitive substring. Trimmed; an empty value is ignored; over 200 characters is a 400. |
| presence | `hasField` | `true` or `false` only, else 400. `true` means the field holds a value other than null or `''`; `false` is the exact complement. |
| flag | `field` | `true` or `false` only, else 400 `<field> takes only true or false`. `false` also matches a row where the field is missing. |

Every clause honours the record's own dial on the field. A record that hides a field below the caller's level never matches a filter on it, so `count=true` cannot reveal that value.

### Contains filters

On a Cosmos read the filter is `CONTAINS(c.<field>, text, true)`, a substring match. On an index path it is the word match in [[Search-Query-Construction]] "`and[nameContains]` matches a fragment of the name".

Two filters use the index match. Documents `displayNameContains` matches `displayName`, `documentFileName` and `fileNameTokens`; projects `nameContains` with `q` matches `name` and `nameTokens`.

A filter the documents index has no column for is a 400, `cannot match text in <field> here`.

### Lists with `q=`

On `/projects`, `/updates` and `/notifications`, a list with `q` reads at most 250 ranked ids from the index and pages them in memory, so its total is capped at 250. With no `sort`, rows are ranked by relevance and ties are ordered by `id`, the same order as `/search`. Filters with an index column also narrow the index request. Every filter, range, contains and presence clause is then applied again in the Cosmos re-read of those ids, with the dials.

A list without `q` is read from Cosmos alone. `/documents` is described above.

### Fuzzy matching

`/projects`, `/documents`, `/updates` and `/notifications` take `fuzzy=true`. With `q`, each keyword of 4 or more letters also matches words one edit away. Those matches rank at half the weight of the exact word, so they never outrank it.

Shorter keywords and words the index analyzer drops match exactly only. Without `q`, `fuzzy` changes nothing. `/project-records` takes it too and sends it to both of its searches, projects and project notifications.

| Request | Answer |
|---|---|
| `fuzzy=true` | accepted |
| `fuzzy=false`, or any other value | 400 `fuzzy takes only true` |
| `fuzzy` given twice | 400 `parameter given more than once: fuzzy` |
| a list kind that does not declare it, such as `/organizations` | 400 `unknown parameter: fuzzy` |

Each kind names the options it takes in `searchOptions` of its list spec, read from `INDEX_MAPS.<kind>.options` in `src/search/native-index.js`.

### Highlight and project names

`highlight` and `projectNames` are search options like `fuzzy`. Each takes only `true`, and both change nothing without `q`.

| Option | Kinds | Effect |
|---|---|---|
| `highlight=true` | `/projects`, `/documents` | Adds `highlighted` to each row. |
| `projectNames=true` | `/documents`, and `/counts` with `kind=documents` | Adds the documents of projects whose `name`, `displayName`, `proponent` or `tags` match `q`. |

| Request | Answer |
|---|---|
| `highlight=false`, or any other value | 400 `highlight takes only true` |
| `projectNames=false`, or any other value | 400 `projectNames takes only true` |
| either option given twice | 400 `parameter given more than once: <option>` |
| `highlight` on `/counts` or `/project-records` | 400 `unknown parameter: highlight` |
| `projectNames` on `/counts` with no `kind` | 400 `projects: unknown parameter: projectNames` |

`highlighted` holds `{ name, description }` on a project and `{ displayName, description }` on a document. The text is HTML-escaped and each matched word is wrapped in `<mark>`, including a stop word matched only in a token copy ([[Search-Query-Construction]] "Highlighting"). A field with no match comes back whole.

A project's `name` falls back to the `displayName` marks. A part whose field is withheld from the caller is dropped.

The project-name documents come after the direct matches and stay within the caller's project scope. A document whose searched field the caller cannot see is left out of both sets. `x-total-count` and the `/counts` value include both.

## Cross-partition reads

On `@azure/cosmos` 4.10.0 the pipelined cross-partition path never sets `x-ms-continuation`. Three reads work around it.

- Paged reads in `src/db/cosmos-nosql.js` set `enableQueryControl`. Without it a cross-partition `ORDER BY` list stops after page one.
- A single-row lookup drains one iterator with `fetchNext()`, because one page can come back empty while the row exists. Resuming another iterator from `continuationToken` stops at page one. The drain stops at 50 pages and throws `COSMOS_LOOKUP_BOUND` instead of returning null.
- `GET /boundaries` without `type` is a cross-partition `ORDER BY c.name` query and returns no continuation token. A full page answers `x-truncated: true` with `Cache-Control: no-store`. Scope by `type` to page; the frontend list calls always send it.

## Native GET /projects

Default order `name asc`. Sort keys: `name`, `dateUpdated`, `proponentName`, `projectType`, `sector`, `region`, `currentPhaseName.name`, `eacDecisionSort`. Phase sorts on the phase's name, not its id.

`eacDecisionSort` is a stored copy of `eacDecision.name`. It is a separate field so that a project with no decision does not gain an `eacDecision` object that readers show as a decision. It follows the `eacDecision` dial, so a project that hides its decision from the caller is left out of an `eacDecisionSort` list.

| Filter | Takes |
|---|---|
| `projectType`, `region`, `projectState`, `proponentName`, `proponentId`, `sector`, `eacDecision`, `currentPhaseName`, `CEAAInvolvement` | repeatable |
| `regionalDistrict`, `municipality`, `electoralDistrict` | one value |
| `decisionDateStart`, `decisionDateEnd`, `dateUpdatedStart`, `dateUpdatedEnd` | ranges |
| `nameContains` | contains, on `name` |

The last three repeatable filters name the List ref and match its `_id`. `sector` is an exact match. `projectType` matches both stored spellings (see [[Search-Index-Reference]] on `PROJECT_TYPE_SPELLINGS`). With `q`, `nameContains` uses the index word match and the Cosmos re-read of the ranked ids still applies the substring check. Without `q` it is a substring match on Cosmos.

`proponentId` is the proponent's Organization id, as each row stores it. A project whose proponent name is hidden from the caller does not match it, as on `/search`. On `/project-records` it is a project-only filter, so it leaves out every notification row.

`pcp` is repeatable and filters on the project's comment periods: `open`, `upcoming`, `closed` or `pending`. `pending` is a period that starts within the next 7 days. The result holds projects with a period in any named status that the caller may read. Another value is a 400, `pcp takes open, upcoming, closed, pending`. `GET /search/counts` does not accept `pcp`.

Cosmos drops a row that lacks its `ORDER BY` field, so `upsert` writes every sort field it can fill (`sortFieldFills`, `src/repositories/projects.js`):

- `proponentName`, `projectType`, `sector` and `region` as null when absent
- `dateUpdated` from `dateAdded` as an ISO time, or null when `dateAdded` is absent or does not parse
- `currentPhaseName` as `{_id: null, name: null}`

A field the row already holds, null included, is left alone.

## Native GET /updates

Default order `dateAdded desc`. Sort keys: `dateAdded`, `dateUpdated`, `publishDate`, `headline`, `type`, `pinned`, `status`. The mirror stores `pinned` and `complianceAndEnforcement` as booleans (false when Eagle sets none) and `status` as null when there is none.

| Filter | Takes |
|---|---|
| `project` | alias of `projectId`, the Eagle project id as stored; repeatable, at most 100 ids |
| `type` | repeatable |
| `dateAddedStart`, `dateAddedEnd` | one `YYYY-MM-DD` day each; the end day is included |
| `complianceAndEnforcement`, `hasDocumentUrl` | `true` or `false` |

A null `documentUrl` and an empty string both count as no document. Callers below staff see published rows only.

A row raised by a project notification carries `notificationName`. It holds the row's stored copy, or else the notification's `name` when the caller may read it. A notification the caller cannot read adds nothing.

`updates.projectId` holds the Eagle project id. A caller's scope, teams and credential scopes are DEMI ids, and `inEagleIdSpace` translates them to Eagle ids on every read. A second id on the row would need every mirrored update backfilled first.

## Native GET /notifications

Default order `notificationReceivedDate desc`. Sort keys: `notificationReceivedDate`, `name`, `type`, `region`, `decision`, `proponent`, `subType`.

`type`, `region`, `decision` and `pcp` are repeatable, at most 100 values each, and match any of them. `pcp` matches the stored text, and `none` is a real value. A notification has no project axis, so role ACL alone decides which rows a caller sees.

## Native GET /counts

`GET /counts?kind=` answers `{ <kind>: <count> }` through each kind's own list spec, filters and access rules. Kinds are `projects`, `documents`, `updates` and `notifications`. With no `kind`, only `projects` and `documents` are counted, and a filter must fit both.

`updates` and `notifications` are counted only when named. Paging, sort and `highlight` parameters are refused with 400.

The server reuses an answer for up to 45 seconds. The key is the requested kinds in the order given, every other query parameter sorted by name with its raw value, and the caller's access fingerprint. Two callers with different access never share an answer.

`fuzzy=true` is accepted for every kind and reaches that kind's index search as on its list. A refusal names the kind, for example `projects: fuzzy takes only true`. A fuzzy count never reuses a count made without it, because the key holds every parameter.

A request refused with 400 is never stored. A failed read removes its entry, so the next call reads again. Requests that arrive while a read is in flight share that one read.

Each cache holds up to 200 entries and drops the oldest first. It lives per process, so each Function instance has its own. The code is `src/helpers/counts-cache.js`, shared with `/search/counts`. Each route has its own cache, and `/search/counts` answers as before.

A count can lag a write by up to 45 seconds. `Cache-Control` is unchanged.

## GET /suggest

`GET /suggest?kind=&q=&limit=` is a slim projection of the native `/projects`, `/documents`, `/updates`, `/notifications` and `/comment-periods` lists with `q`. It uses the same index or Cosmos read, access filter and redaction, and returns a few fields per row. `limit` is at most 8, and no `search` analytics event is logged.

`kind=comment-periods` matches `q` as the native list does: the period label or the parent project name. When the label is blank or withheld from the caller, the suggestion uses `projectName`. A period with neither is dropped. The swagger entry for `/api/suggest` lists the fields of each kind and every error.

## Comment status filter and `x-total-count`

`and[eaoStatus]` applies to `dataset=Comment` and takes `Pending`, `Published`, `Rejected` or `Deferred`, comma-separated for several. Any other value answers 400.

Every search response carries an `x-total-count` header with the measured total, the same number as `meta[0].searchResultsTotal`. The header is exposed to CORS, and `HEAD /search` returns the headers with no body.

## Reads of the user, group and inspection mirrors

These routes take `passiveAuthMiddleware.strict` and `credentialsMiddleware`, the same as `GET /documents`. `strict` answers a rejected Bearer token with its 401 instead of serving the anonymous view. `GET /search` takes the lenient `passiveAuthMiddleware`. Each list route has a by-id route at `/:id`.

When the credential lookup is down, a caller with an API key, an APIM subscription or a Bearer token gets 503 from both middleware variants, not the anonymous view. For a Bearer token this means the Keycloak key set cannot be read; a token with an unknown `kid` still gets the 401 on `strict` routes.

| Route | Filter |
|---|---|
| `GET /users` | none |
| `GET /groups` | `project` |
| `GET /inspections` | `project` |
| `GET /inspection-elements` | `inspection` |
| `GET /inspection-items` | `inspection`, `element` |

Each sort key is in the container's index policy.

| Route | Sort keys |
|---|---|
| `GET /comment-periods` | `dateStarted`, `dateCompleted`, `isPublished` |
| `GET /organizations` | `name`, `companyType`, `companyLegal` |
| `GET /users` | `displayName`, `orgName`, `email`, `phoneNumber` |
| `GET /groups` | `name` |

`companyLegal` on organizations and `email` and `phoneNumber` on users are staff-only. A caller below staff who sorts on one gets a 400, for example `[users] cannot filter on a field this caller cannot see: email`.

By-id reads of groups take `?project=`. The other by-id reads of inspection kinds take `?inspection=`, the partition key.
