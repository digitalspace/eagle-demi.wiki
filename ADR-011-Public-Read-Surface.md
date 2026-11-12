# ADR-011: eagle-public reads move onto DEMI's public read surface

## Status

Accepted.

## Context

eagle-public (the `react` line) read most models from eagle-api. DEMI served search over `Project`,
`Document` and `DocumentChunk`, the assessment-rail project read and bulk-downloads.

`List`, `Organization`, `CommentPeriod`, `Comment`, `RecentActivity` and `ProjectNotification` had
no Cosmos container and no `/search` branch. eagle-public read them from eagle-api's own
`/api/search` and a handful of bespoke routes.

eagle-api serves one dataset not at all: `/api/search?dataset=Comment` throws
(`Search missing match aggregation`), because comment's only route is `GET /api/public/comment?period=`.
Any read DEMI cannot answer for that dataset therefore has no eagle-api fallback either.

`POST /demi-search/gate` (DEMI `POST /api/gate`) checks the access gate password. It answers 204 on
match, 401 on mismatch, 404 when `ACCESS_GATE` is false, and 503 when the public config is unreadable
or no password is configured. The password comes from Key Vault secret `access-gate-password`.
The route needs no credential, because the caller is a visitor who holds nothing yet. It has no
per-caller throttle: the APIM Consumption tier has no `rate-limit-by-key`, so password strength is the
only bound until the gateway moves to a higher tier.

`GET /demi-search/documents/<id>/download` (DEMI `GET /api/documents/<id>/download`) has three
modes. All three run the same visibility check first. The eagle-edge `/demi-search/documents/*`
pattern routes it.

- **JSON** (no query): the signed object store URL in a JSON body.
- **Redirect** (`redirect=1`, or an `Accept` starting `text/html`): `302` to the signed URL. With
  `inline=1` as well, pdf, png, jpeg, gif and webp are signed with `Content-Disposition: inline`
  and their real content type; every other type downloads.
- **Stream** (`inline=1` without `redirect=1`): DEMI sends the file itself, so the address bar keeps
  the DEMI host and the link does not expire. It answers `200`, a single-range `206`, `304` or `416`
  with `Content-Type`, `Content-Disposition`, `Content-Length`, `Accept-Ranges`,
  `Last-Modified` and an `ETag`, or `404` or `503` as below.

`Last-Modified` is the later of the object's date and the record's `updatedAt`, because a rename or a
visibility change moves the record, not the object, and Front Door revalidates by date alone.

An anonymous request through the edge (stamped with `X-Edge-Secret`, no credential) is never
redirected. DEMI streams the file at any size, with `Content-Length`. The types above are sent
inline and every other type as an attachment. A missing file is `404`. An empty file is `200` with
no body. If the store cannot be read, or no slot is free, the answer is `503` with `Retry-After: 5`
and `no-store`, so a reload recovers and the browser stays on the DEMI address. Front Door fetches a
large file as closed ranges of 8 MiB or less, in turn. Those pieces take no stream slot. A whole-file
request that reaches DEMI, such as an anonymous `/demi/api/documents/<id>/download?inline=1`, takes a
slot from the edge pool, `DOWNLOAD_STREAM_EDGE_MAX_CONCURRENT` (default 6), and gets `503` when the
pool is full.

Any other caller, with no stamp or with a bearer token or API key, streams only the inline types.
`DOWNLOAD_STREAM_MAX_BYTES` (32 MiB by default) caps the bytes of each answer, the whole file or the
requested range, not the size of the file. These callers use their own pool,
`DOWNLOAD_STREAM_MAX_CONCURRENT` (default 2). Another type, an answer over the cap, a stat or read
failure on the store, or no free slot gets the redirect `302`, never JSON. A signed address expires
after 5 minutes, and people copy it from the browser and share it. A ranged request stamped by the
edge that starts past byte 0 and cannot be streamed gets `503` with `Retry-After: 5`, not a `302`:
the edge has already sent the start of the file, and a redirect would be spliced into it. Setting
`DOWNLOAD_STREAM_MAX_BYTES=0` turns stream mode off and sends every caller to the `302`, except an
edge range that starts past byte 0, which still gets the `503`. Without `inline=1` the file
downloads as an attachment.

An anonymous stream answer says `public, max-age=300`, and a credentialed one says
`private, no-store`. Every other answer on the route, including the `302` and every error, says
`no-store`, because Front Door keeps an answer with no `Cache-Control` for one to three days. After
an unpublish a cached copy can still be served for up to five minutes at the edge and five more in a
browser that already holds it.

The edge route is in `Front-Door-Per-App-Split` in the eagle-dev-guides wiki. The setting and its
checks are in [[Operating-DEMI-in-Azure]].

## Decision

Serve the rest of eagle-public's reads from DEMI's existing `/search` endpoint, behind the
`SEARCH_API_PATH` switch it already has. No new public URL, no new nginx location, no new config
field: `List`, `Organization`, `CommentPeriod`, `Comment`, `RecentActivity` and `ProjectNotification`
are datasets `GET /search` recognizes, served from four Cosmos containers (`commentPeriods`,
`comments`, `notifications`, and `lists` holding both `List` and `Organization` rows).
Field-level redaction runs as for every other dataset, at the response boundary, never inside a
point-read handler.

**Writes stay on eagle-api.** Comment submission, attachment upload, CAC sign-up and removal, and
the gate password do not move. DEMI's four containers are mirror targets only, kept current by
`demiPush.js` on every eagle-api write ([[Sync-Architecture]]) and by a backfill for what predates
the push ([[Public-Read-Backfill]]).

The Angular site sends no write to eagle-api. A comment period that ENGAGE runs links out to ENGAGE,
and any other open period shows "Comments are not accepted on this site." The one POST the site
sends is the gate password check, to DEMI `/gate`. eagle-api keeps the push, so the mirror
containers follow it.

**A model DEMI is missing reaches it through eagle-api's push.** eagle-api is the one writer of
Eagle Mongo and the one pusher of Eagle records into DEMI. A second writer would let DEMI and Eagle
disagree with no way to tell which is right. The exception is ENGAGE engagements: DEMI owns those
rows and writes them into Eagle through eagle-api's HTTP API ([[ADR-014-Sync-Out]]).

**Configuration is served by DEMI.** eagle-public boots from `/demi-search/config`, which Front Door
rewrites to DEMI `GET /api/config/public` ([[ADR-012-Public-Config-Surface]]). If that fails after
three attempts, the app shows its unavailable page and does not fall back to `/api/config`. An empty
`SEARCH_API_PATH` means `/demi-search`, not eagle-api. eagle-api's Mongo `Config` document is the
source of truth, copied to DEMI by eagle-api.

**Notifications get their own container rather than folding into `projects`.** A notification has no
project of its own, and storing it on `projects` would surface it in the project list, the map and
the projects search index.

## Consequences

- Reads and writes for these six datasets sit on different systems. A write lands in Eagle Mongo and
  pushes into DEMI Cosmos on the same request. A read served by DEMI can be briefly behind a write
  eagle-api has already acknowledged.
- No switch returns the site to eagle-api reads. That takes a code change in eagle-public.
- A DEMI outage has no fallback for any public read or for the site's configuration. `Comment`
  never had an eagle-api equivalent for the shape eagle-public needs (paged, filtered by
  period, with `x-total-count`).
- Comment author is PII gated on `isAnonymous`. A catalog or predicate error on the `comments`
  container publishes a name that should be withheld, and nothing else in this design catches it
  before it reaches a browser.
- The reconciliation for projects and documents (`src/scripts/reconcile-eagle.js`) extends to the
  new containers, so drift between eagle-api and DEMI is visible for all of them the same way.

## See also

- [[Sync-Architecture]] — how these containers are kept current
- [[Search-Index-Reference]] — the Cosmos-served datasets and their query parameters
- [[Connecting-an-Application-to-DEMI]] — the mirror routes and their wire contract
- [[Public-Read-Backfill]] — filling the containers from before the push existed, and the
  `misfiledParent` repair
