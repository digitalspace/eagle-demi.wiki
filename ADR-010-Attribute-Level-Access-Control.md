# ADR-010: Attribute-level access control

## Status

Accepted 2026-08-26.

## Context

DEMI gates records two ways: row visibility (`read[]`, `readClause`/`canRead`, OData `filterFor`)
and project scope (`project:<id>` roles). Neither controls which *fields* of a visible record a
caller sees. A staff member and an anonymous visitor who can both read a project get the same
document today.

The design comes from "DEMI Role-Based Access Control & Field-Level Redaction" (Mark Lise,
Digitalspace), audited against the codebase and corrected in several places. Full model and audit:
[docs/rbac-architecture.md](https://github.com/digitalspace/eagle-demi/blob/main/docs/rbac-architecture.md).

## Decision

Add a third plane, field visibility, alongside the two that exist. Row visibility and project scope
are unchanged.

Every caller resolves to one integer **level**: 0 most privileged, 3 least privileged EAO group, 4
anonymous public, derived from roles in `src/vis/level.js`. Every field of every entity is
classified in code, `src/vis/catalog/<entity>.js`, with a `defaultVis` and a `maxVis` ceiling. This
catalog is security policy, reviewed in diffs and tested as data, never read from Cosmos.

A record may carry a sparse `vis` dial (`{ eacExpires: 3 }`) that overrides a field's baseline,
clamped to `[0, maxVis]`. Where no dial is set, a named predicate function can lift a field from
`defaultVis` up to `maxVis`; predicates never narrow, only the dial restricts. Core rule, per field
per record:

```
effVis = clamp(dial) ?? (predicate true ? maxVis : defaultVis)
visible = level <= effVis
```

Redaction runs at the response boundary, not inside `getById`: `redactForAccess(entity, doc,
access)` is called at every `res.json` of an entity and on each repository row before search
mapping. A redacting `getById` would erase hidden fields on the next write by a lower-privilege
caller, since Cosmos upsert replaces the whole item. List reads also use a catalog-derived `select`
so never-visible values do not leave Cosmos.

Unknown role, missing `access.level`, uncatalogued field, unknown entity, or an out-of-range dial
all fail closed toward restriction. `read[]` keeps carrying role types only, never levels; a
whole-record restriction is a catalog rule, not ACL vocabulary.

Changing a dial needs its own role (`demi-classify`) and its own endpoint (`PATCH
/api/projects/:id/visibility`), validated and audited. Ordinary POST and PUT strip `vis` from
request bodies.

## Consequences

- Every entity response site must call the redactor; a coverage test enforces this per call site,
  not per file.
- The field catalog must track what the merge and seed pipelines actually emit, not a source
  document's field list; a completeness test diffs the two.
- Day-one field defaults reproduce today's public output rather than the source design's defaults,
  to avoid a silent tightening or loosening of what `eagle-public` already renders anonymously.
- Four questions remain open with the EAO (nested vs. lateral internal groups, whether lead/EPD
  contact fields are public by policy, a `forMAEE` mapping, two `???` ceilings); until answered they
  sit at the most restrictive plausible value. See §3 of the design doc.
- `demi-vis-0..3` and `demi-classify` are realm roles DEMI does not own; creating them in `eao-epic`
  is an external dependency.

## See also

- [docs/rbac-architecture.md](https://github.com/digitalspace/eagle-demi/blob/main/docs/rbac-architecture.md) — full model, audit corrections, open questions
- [ADR-004: Read ACL Authorization Model](ADR-004-Read-ACL-Authorization-Model) — row visibility, unchanged by this ADR
- [ADR-007: Service-to-Service Credentials](ADR-007-Service-to-Service-Credentials) — `demi-service-write`, lands before `demi-classify`
