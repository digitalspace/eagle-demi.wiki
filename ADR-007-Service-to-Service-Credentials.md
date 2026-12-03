# ADR-007: Service-to-Service Credentials

## Status

Accepted 2026-08-06. Supersedes the single-`ADMIN_API_KEY` model.

Amended 2026-12-02: the extraction host named under decision 2 is no longer the only extraction caller. The
Azure Container Apps extraction job is a second one. It holds its own registry key (principal
`extraction-job`, `demi-service-write`), not a Keycloak client. The decision is unchanged.

## Context

DEMI was built as one service with one consumer. It is becoming a shared EAO service: eagle-admin
reads it, and Track and Submit are expected to follow. The credential model did not move with it.

The one inbound credential was:

```js
// src/helpers/auth.js
const validKeys = [process.env.ADMIN_API_KEY].filter(Boolean);
if (apiKey && matchesConfiguredKey(apiKey, validKeys)) {
  return onSuccess({
    preferred_username: 'internal-service',
    realm_access: { roles: ['sysadmin', 'staff', 'demi-admin'] }
  });
}
```

Every consequence of that is structural, not a bug to patch:

| Property | State of the single key |
|---|---|
| Per-caller identity | None. Every key holder is the same principal, `internal-service` |
| Least privilege | Impossible. The one key grants full `sysadmin` |
| Revocation | Rotating the single key breaks every consumer at once |
| Expiry | None |
| Audit | None. A *successful* authentication was never logged, and `http-logger` recorded no identity field |
| Registry | None. The set of live credentials was whoever holds the string |

With five consumers, a leak from any one is indistinguishable from any other and cannot be revoked
without an outage for all of them.

A second problem: `authMiddleware` asked only *is this caller privileged?* and used the answer to
guard `GET /db/stats` and `DELETE /projects/:id` identically. A read-only consumer could not be
expressed, so every integration would have received the ability to delete every project.

## Decision

**Keycloak service accounts are the standard for applications. A key registry serves callers that
cannot hold a Keycloak client. Consumers get least privilege, not blanket sysadmin.**

### 1. Applications use Keycloak service accounts

A CSS integration request creates a client in realm `eao-epic` with its service account enabled and
only the DEMI roles it needs. The consumer performs `client_credentials`, caches the token, and
calls DEMI with a normal `Authorization: Bearer`.

This needs no change to the authentication path. DEMI verifies RS256 against the realm JWKS with
the issuer pinned, and `resolveAccess` turns `realm_access.roles` into a visibility predicate.
`DEMI_ALLOWED_CLIENTS` supplies the missing piece: which clients may act privileged.

The allowlist defaults to **empty, meaning permissive**, and an unlisted client is **demoted to the
public tier rather than rejected**. DEMI's own frontend and eagle-admin's staff users authenticate
against this same realm, so a default-on allowlist would log real users out. A 401 would also break
a page that only needs public reads.

### 2. Non-Keycloak callers use registry keys

Some callers cannot hold a Keycloak client — the extraction host is one. They get a key from a
registry in the `apikeys` container:

```js
{ id: keyId, name, hash, roles, projectScope, createdAt, createdBy, expiresAt, revokedAt, lastUsedAt }
```

Format is `demi_<env>_<keyId>_<secret>`. The `keyId` is public and carried in the key on purpose:
verification is a single-partition point read instead of a scan that hash-compares every stored key.
It also lets a leaked key be traced to its consumer from a log line without logging the secret.

Issuance is `POST /admin/api-keys`, which returns the plaintext **exactly once**. There is no update
endpoint. Rotation is issue-new-then-revoke-old, so the consumer never lacks a working credential
and a key's roles can never be widened after issuance.

### 3. Read privilege and write privilege are separated

`demi-service-read` joins `SECURE_ROLES`, so it reads everything the ACL allows and **no row's
`read[]` array had to change**. The `requireWrite` middleware guards every mutating route, keyed
on `WRITE_ROLES` — exactly the older privileged set, so no caller that could write lost the ability.
The only thing added is a tier that cannot write.

### 4. Every request logs its caller

`http-logger` records the principal, plus `keyId` or `azp`. `ADMIN_API_KEY` remains as a documented
break-glass credential: the registry cannot mint its first key without something to
authenticate the minting call.

## Alternatives rejected

**Keep one shared key, hand it to everyone.** Fails on revocation first: the first consumer to leak
it takes the rest down with it.

**A key registry alone, no service accounts.** DEMI would become an identity provider, with its own
issuance, rotation, revocation and audit, all reimplementing what CSS already operates. The landing
zone expects client secrets in Key Vault with rotation, which a homegrown store fits poorly.

**Password grant against a public client**, which is how ENGAGE reaches eagle-api
(`met-api/src/met_api/services/rest_service.py:143-165`, a human-shaped account driven through
`eagle-admin-console`). It gives a service identity that is indistinguishable from a staff user and
cannot be scoped separately. Its credential is a username and password.

**Azure API Management or Front Door in front of DEMI.** Rejected on cost. Authentication is not
the problem an API gateway is bought for.

## Consequences

- Each new consumer needs a CSS integration request. The list of things that can reach DEMI becomes
  something someone approves rather than something that accumulates.
- Consumers must cache tokens. `met-api` caches for 55s against 60s token lifetimes; copy that.
- **Revocation is eventually consistent, bounded by a 60s lookup cache.** Immediate on the instance
  that processed the revocation, up to 60s elsewhere. Acceptable for a service credential; it would
  not be for a human session.
- The `apikeys` container must be created out of band — container creation is control-plane and the
  app's managed identity cannot do it. See [[Azure-Environments]].
- Key expiry defaults to 90 days, matching the landing zone's maximum secret lifetime. `lastUsedAt`
  finds the keys nobody uses before they lapse in production.
- Registry keys that DEMI itself presents, such as the PDF title worker's `pdf-title-worker-api-key`
  held in `demi-kv-<env>`, are still replaced by hand with issue-new-then-revoke-old. The secret
  rotator renews the vault copy's expiry but does not touch the registry row, so the key lapses at
  its own `expiresAt`.
- The shared secrets between DEMI's own components are not registry keys: `edge-secret`,
  `apim-gateway-secret`, `analytics-shared-header` and `analytics-audit-header`. They live in Key
  Vault and the secret rotator replaces them every cycle with no revocation step, because checkers
  accept the old and the new value for the overlap. See the eagle-demi README, "Secret rotator".
