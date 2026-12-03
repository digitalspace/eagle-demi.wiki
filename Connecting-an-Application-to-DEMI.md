# Connecting an Application to DEMI

This page shows how another EAO application gets a credential for DEMI and which one to ask for. The reasoning is in [[ADR-007-Service-to-Service-Credentials]]. No credential values appear on the wiki: they live in app settings and OpenShift Secrets.

## Which credential do I need?

| You are | Use |
|---|---|
| An application that can hold a Keycloak client (Track, Submit…) | **A Keycloak service account.** This is the standard |
| A machine that genuinely cannot hold a Keycloak client (the extraction job) | A registry API key |
| The off-platform extraction host | Not a registry key: its `DEMI_ADMIN_KEY` setting holds a copy of the break-glass `ADMIN_API_KEY` ([[Extraction-Pipeline]]) |
| ENGAGE, pushing engagements | An APIM subscription; see [Pushing engagements from ENGAGE](#pushing-engagements-from-engage) |
| The PDF title worker | A registry key whose id is in `DEMI_PDF_TITLE_WORKER_PRINCIPALS` (no default), with `demi-service-write` and no project scope. See [[PDF-Titles]] |
| A person | Your own IDIR login. Nothing on this page applies |

Ask for the Keycloak client even when the CSS request is slower. The key path exists for callers Keycloak cannot serve, not for callers in a hurry.

An uncredentialed request to `GET /api/projects` or `GET /api/documents` is capped at 100 rows a page, and asking for more is refused with a 400 rather than quietly truncated. Any verified credential lifts that cap. The ceiling and the paging parameters are in [[Native-List-Reads]].

`GET /api/documents` pages with `page` and `count=true` instead (`x-total-count` carries the total).
Continuation tokens exist only on `GET /api/documents/scan`, which needs a credential. See
[[Native-List-Reads]] "Native GET /documents".

`GET /api/boundaries` without `type` is a cross-partition read that returns no continuation token. A full page then answers `x-truncated: true` with `Cache-Control: no-store`. Send `type` to page: that read is single-partition and returns `x-continuation-token`.

## Which roles do I ask for?

Ask for the least that works. Most integrations read.

| Role | Grants |
|---|---|
| `demi-service-read` | Reads everything the ACL allows. **Cannot write anything** |
| `demi-service-write` | Reads and writes data. **Cannot reach `/admin/*`** |
| `staff` / `demi-admin` / `sysadmin` | Read and write, including delete, and `/admin/*` |
| `compliance` | Reads records carrying `compliance` in their `read[]` |
| `project:<id>` | Restricts the caller to that project. Combines with the above |

A read-only integration that asks for `sysadmin` is sent back. `demi-service-read` makes "we only need to read" enforceable.

## Path A: Keycloak service account (the standard)

1. **Request a client** through BC Gov CSS for realm `eao-epic`, in each environment you need, with service accounts enabled. Note the client id. It becomes your `azp`, which DEMI logs and the allowlist matches.
2. **Ask the DEMI team** to assign roles from the table above and to add the client id to `DEMI_ALLOWED_CLIENTS`.
3. **Get a token** with `client_credentials`:

   ```
   POST https://<loginproxy-host>/auth/realms/eao-epic/protocol/openid-connect/token
   grant_type=client_credentials&client_id=<your-client>&client_secret=<secret>
   ```

4. **Cache the token** until shortly before it expires. Tokens are short-lived, and a token request per API call wastes both sides.
5. **Call DEMI** with `Authorization: Bearer <token>`.
6. **Store the client secret** in your platform's secret store: an OpenShift Secret on Silver, an app setting on Azure. Never put it in a repo, a Helm values file or a pipeline variable.

`DEMI_ALLOWED_CLIENTS` lists the permitted `azp` values. A verified token from any other client gets 401. Test and prod refuse to boot with an empty list, so only dev and local run with it empty.

## Path B: Registry API key

Use a registry key only for callers that cannot hold a Keycloak client.

1. Ask the DEMI team. Someone with a privileged credential issues the key:

   ```
   POST /api/admin/api-keys
   { "name": "report-reader", "roles": ["demi-service-read"] }
   ```

   A write-capable role also needs `"allowWrite": true` in the body, so a writer is never issued by accident.

   A caller can grant only the privileged roles it already holds, so a staff caller cannot mint itself `demi-admin` or `demi-service-read`. A `sysadmin` is exempt, because only a `sysadmin` can issue the machine roles.

2. **The plaintext key is in that response and nowhere else.** DEMI does not store it, so a lost key is reissued, not looked up.
3. Send it as `X-Api-Key: demi_<env>_<keyId>_<secret>`.
4. Keys **expire after 90 days by default**, matching the landing zone's maximum secret lifetime. An expired key fails closed with a 401 that reads exactly like a wrong key.
5. A 401 means a bad, expired or revoked credential. When DEMI cannot read the key registry, a keyed request answers 503 `Authentication is unavailable. Retry the request.` Retry it.

### Rotating

Issue the new key, deploy it, and confirm traffic has moved (`lastUsedAt` on the old key stops advancing). Then revoke the old key:

```
DELETE /api/admin/api-keys/<keyId>
```

There is no update endpoint, so this order never leaves you without a working credential and a key's roles never widen after issue.

Revocation is **immediate on the instance that processed it and takes up to 60 seconds elsewhere**, because verified lookups are cached. If a key is believed compromised, revoke it and treat that minute as real.

## Pushing engagements from ENGAGE

ENGAGE reaches DEMI through API Management, not Keycloak. `azure/modules/apim.bicep` creates one subscription per machine consumer, `eagle-api`, `engage` and `track`, so each key rotates or revokes alone. APIM asserts the caller as the registry principal `apim:engage`.

The route sits behind `authMiddleware`, `requireWrite` and `requireEngageWriter`, which admits only a registry identity that meets all three conditions:

- its id is in `DEMI_ENGAGE_PRINCIPALS` (default `apim:engage`; set but empty refuses everyone);
- it holds `demi-service-write`;
- it has no project scope.

eagle-api's principal gets 403 on this route, and `apim:engage` gets 403 on `/api/eagle/*`.

`PUT /api/engage/engagements/{engagementId}`:

```json
{
  "pushedAt": "2026-10-08T17:00:00Z",
  "engagement": {
    "id": 42, "projectId": "588511d0aaecd9001b825604", "trackingId": null,
    "name": "...", "description": "...", "status": 2,
    "start": "2026-10-10 07:00:00", "end": "2026-11-10 07:00:00",
    "metURL": "...", "metURLAdmin": "...", "bannerUrl": "...",
    "isPublished": true, "isDeleted": false
  }
}
```

| Field | Rule |
|---|---|
| `engagement.id` | Must equal `engagementId` in the path. |
| `projectId` | The Eagle id of the parent project. |
| `status` | ENGAGE's `status_id`. |
| `start`, `end` | ISO 8601 or `YYYY-MM-DD HH:MM:SS`. A time with no zone is read as UTC; any other text is refused. |
| `metURL` | Required unless the engagement is unpublished or deleted. |
| `trackingId` | The Eagle comment period the engagement already has, if any. The first push adopts that row. |
| `pushedAt` | ISO 8601 time, not the millisecond number the Eagle push uses. A push older than the stored `engagePushedAt` is refused; an equal one writes again. |

Field storage and ownership: [[ENGAGE-Rows-Reference]].

| Status | `code` | Meaning |
|---|---|---|
| 200 | | An existing row was updated. |
| 201 | | A row was created. |
| 400 | `ENGAGEMENT_ID_MISMATCH`, `PUSHED_AT_INVALID`, `TRACKING_ID_INVALID`, `PUSHED_DATES_INVALID`, `METURL_REQUIRED` | The body is wrong. Retrying does not help. |
| 403 | | The caller is not in `DEMI_ENGAGE_PRINCIPALS`. |
| 404 | `PARENT_NOT_FOUND`, `PARENT_REF_INVALID` | The parent is in neither `projects` nor `notifications`. Retry only for `PARENT_NOT_FOUND`. |
| 409 | `STALE_PUSH` | A newer push already landed. The body carries `id` and `engagePushedAt`. The only 409: treat it as already current. |
| 422 | `TRACKING_ID_CLAIMED` | Another engagement owns that Eagle period. |
| 422 | `PARENT_KIND_UNSUPPORTED` | The parent is a project notification. Send that engagement to Eagle directly. |
| 500 | `DUPLICATE_ID` | The engagement is stored in more than one row. Nothing was written. |
| 500 | | The row is stored and queued; the comments under it were not all re-derived. Or the write failed. |
| 503 | | The row changed while the push retried. Push it again. |

A 200 or 201 body is `{ id, engagementId, eagleId, engagePushedAt, queued }`. `eagleId` is null until sync-out creates the Eagle period. `queued` names the consumers the row was queued for; it is empty when none is enabled or the enqueue failed ([[Sync-Architecture]]).

To rotate the key, read the subscription's keys with `az apim subscription list-keys` and give ENGAGE the second key. Then regenerate the first. The key lives in ENGAGE's secret store, never in a repo.

## Reading the public config (no credential)

`GET /config/public` needs no credential. eagle-public calls it anonymously at boot. It serves DEMI's live mirror of eagle-api's `/api/config`, filtered to an allowlist of public keys, and answers `503` instead of a default payload when the mirror is missing. See [[ADR-012-Public-Config-Surface]] and [[Seeding]] for how the mirror stays current.

## Checking it works

`GET /api/projects` returns data anonymously, so a 200 there proves DEMI is up, not that your credential works. Call an endpoint whose response differs by privilege, and compare it with the same call without a credential. If the two agree, DEMI is not applying your credential.

- Privileged read that anonymous cannot make: `GET /api/search/summary`.
- Write, if you were granted one: it succeeds for a writer. It returns **403 `Forbidden. This credential is read-only.`** for `demi-service-read`, which is the correct answer, not a misconfiguration.

## Mirroring records from eagle-api

eagle-api pushes each project and document it writes into DEMI, fire and forget, so a DEMI outage never fails an Eagle write. The `/eagle/*` routes below take those pushes behind `authMiddleware`, `requireWrite` and `requireEagleMirror`.

`requireEagleMirror` admits only a caller that meets all of these:

- It is a registry identity (an APIM subscription or a presented registry key, never a Keycloak user token).
- Its principal id is in the app setting `DEMI_EAGLE_MIRROR_PRINCIPALS` (default `apim:eagle-api`, which is eagle-api arriving through API Management). Set but empty refuses every caller.
- It holds `demi-service-write` and carries no project scope.

Everyone else gets 403: staff users, the break-glass `ADMIN_API_KEY`, the extractor key, any other `demi-service-write` key. eagle-api authenticates with a `demi-service-write` key held in the OpenShift secret `demi-push-secret` in `6cdc9e-prod`.

The routes are `PUT /api/eagle/{kind}/{eagleId}`, where `kind` is one of `projects`, `documents`, `commentperiods`, `comments`, `organizations`, `notifications` (project notifications) or `updates` (recent-activity items).

`eagleId` is the Eagle `_id` of the record. The body is:

```json
{
  "doc": { "_id": "588511d0aaecd9001b825604", "name": "...", "read": ["public"] },
  "labels": { "type": "Application", "milestone": "Application Review" },
  "pushedAt": 1757894400000
}
```

`doc` is the **raw Eagle record**, exactly as eagle-api stores it. DEMI holds the merge and transform rules, so a push and a re-seed produce the same row.

`doc._id` must equal `eagleId` in the path, or the answer is 400. `labels` applies to documents only. It carries the resolved `List` names for `type`, `milestone`, `projectPhase` and `documentAuthorType`, and DEMI stores each label beside its id.

`pushedAt` is the time eagle-api sent the push, in milliseconds since the epoch. DEMI stores it as `eaglePushedAt` and uses it to order pushes for one record across eagle-api pods. It is optional: a push with none writes and leaves the stored stamp as it was.

- A `pushedAt` strictly older than the stored `eaglePushedAt` is refused. Nothing is written or cascaded, and the answer is `200 {"ok": true, "ignored": "stale", "eaglePushedAt": ...}`.
- An equal stamp writes, because two pushes sharing a millisecond came from one pod, which ordered them itself.
- A staff caller on the ordinary record routes can never set or clear `eaglePushedAt` or the `cascadePendingAt` marker. Every non-eagle-api write carries both off the stored row.

A landed push writes the row under the etag guard that every whole-item write uses, with up to three tries. A push that loses all three gets `503 {"error": "The record is being written by another request. Push it again."}`. Push the same body again.

eagle-api's push client retries a 5xx or a 429 and drops every other refusal, so DEMI answers a lost race with 503, never 409. One eagle-api save arrives as two project pushes milliseconds apart, possibly from two pods. The etag guard makes a lost race safe, and `pushedAt` orders the two.

Every `/api/eagle/*` route answers a landed push with `200 {"id": "...", "action": "upsert"}`, or `"delete"` for a delete push on documents and comment periods. Pushing the same `eagleId` again replaces the record, so a retry after any answer other than a lost etag race is safe.

A project push that lands but whose visibility cascade onto its documents fails answers `500`, and DEMI marks the project `cascadePendingAt`. The next push for that project that lands reruns the cascade and clears the marker.

A comment period, comment, organization, notification or document push whose parent is not yet in DEMI is refused with a **404**. Push the parent first. The refusal codes and what each allows are in [[Eagle-Mirror-Reference#refusal-codes]].

`List` has no push and no route, because Eagle has no write controller for it. DEMI's only writer of `List` rows is the backfill ([[Public-Read-Backfill]]).

DEMI decides these, not the push:

- **Identity.** A project matched to Track keeps the Track project id, and an unmatched one is keyed `eagle-<eagleId>` ([[Identity-Model]]). A document keeps its Eagle `_id`.
- **Visibility.** `read[]` comes from the pushed record, and a document's is intersected with its parent project's ([[Business-Rules]]). `isPublished` mirrors `read[]`.
- **Extraction state and enrichment.** DEMI carries extraction state off the stored row and keeps source blocks it adds itself, such as `sources.wildfire`.
