# Recent uploads

`GET /api/documents/recent-uploads` returns the projects whose newest document upload the caller may read, newest first. It backs eagle-public's homepage "Recent Uploads" panel.

Code locations:

- Route: `src/http/routes.js`.
- Controller: `src/controllers/nosql/document.js` (`getRecentUploads`, `rankRecentUploads`).
- Repository: `src/repositories/documents.js` (`projectUploadMaxima`, `newestUploads`).

## Route

Auth is passive: the route works anonymously or with a credential. It is registered ahead of `/documents/:id`, so the literal path is not read as a document id.

| Parameter | Required | Notes |
|---|---|---|
| `limit` | no | Plain integer `1`-`10`, default `5`. Padded, signed, decimal, exponent and hex spellings (`05`, `+5`, `5.0`, `5e0`, `0x5`) and a repeated query key are refused with `400`, not normalised |

## Response

```json
{
  "items": [
    {
      "projectId": "…",
      "eagleProjectId": "…",
      "projectName": "…",
      "dateUploaded": "2026-09-10T12:00:00.000Z",
      "documents": [
        { "id": "…", "eagleId": "…", "displayName": "…", "documentFileName": "…", "type": "…", "dateUploaded": "…" }
      ]
    }
  ]
}
```

Each item is one project with up to five of its newest readable documents. Fewer than `limit` items is a normal answer, because the list is never padded. Projects and documents tie-break by id, so the same data renders the same way on every call.

The project's `dateUploaded` is that of its first listed document.

## Ranking

Ranking takes two steps, so a bulk import of hundreds of documents into one project still takes one place in the list:

1. `projectUploadMaxima` groups the `documents` container by `projectId` and takes `MAX(dateUploaded)`. That gives one row per project, ranked newest first in JS, because Cosmos allows `GROUP BY` only without `ORDER BY`.
2. For each candidate project in that order, `newestUploads` runs a single-partition `TOP 5 … ORDER BY dateUploaded DESC` read scoped to that project.

The walk skips a project the caller cannot read, or whose row the redactor withholds, and continues rather than shortening the list.

Both queries exclude documents with `documentSource: 'UPDATE'`, the images uploaded through an Update's gallery or featured-image field. Those show on their Update only.

## Visibility

The aggregate query and the per-project reads carry the normal ACL predicate (`access-sql.js`). Every project and document row passes through `redactForAccess` before any field is read off it, as in [[Attribute-Level-Access]].

## Caching

Anonymous requests (no credential of any kind) are memoised in process for 60 seconds, keyed on `limit`. The response carries `Cache-Control: public, max-age=300` and `Vary: Authorization, X-Api-Key`, so a downstream cache can hold it longer than the in-process copy. The memo bounds an anonymous flood, because the read spans every partition and APIM sets no rate limit on the anonymous API.

A request with any credential is never memoised and carries `Cache-Control: private, no-store`, because the ranking can differ per caller.

## Index requirement

The ranking query needs `/dateUploaded/?` in the `documents` container's indexing policy (`azure/modules/cosmos-nosql.bicep`). Apply it with an infra deploy to test ([[Deploying-DEMI-Infrastructure]]). An index-only change can use `scripts/apply-cosmos-index.sh` instead; see the same page.
