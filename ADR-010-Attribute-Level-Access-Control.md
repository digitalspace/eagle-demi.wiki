# ADR-010: Attribute-level access control

## Status

Accepted.

## Context

DEMI gates records two ways: row visibility (`read[]`, `readClause`/`canRead`, OData `filterFor`)
and project scope (`project:<id>` roles). Neither controls which *fields* of a visible record a
caller sees. A staff member and an anonymous visitor who can both read a project get the same
document.

The design comes from "DEMI Role-Based Access Control & Field-Level Redaction" (Mark Lise,
Digitalspace), audited against the codebase, then revised against the EAO's own sharing model.
Full model and audit in the design doc linked below.

## Decision

Add a third plane, field visibility, alongside the two that exist. Row visibility and project scope
are unchanged in mechanism; the row plane now carries an explicit sharing ladder.

**Row plane: a five-value ladder.** `read[]` holds ladder tokens, cumulative — a record at level N
carries the tokens of every level ≤ N.

| Level | Name | `read[]` token added | Matched by |
|---|---|---|---|
| 1 | Team only | `team` | caller holds a `project:<id>` role for the row's project |
| 2 | All EAO | `staff` | `staff` realm role |
| 3 | All IDIR | `idir` | `identity_provider` claim is `idir` |
| 4 | Public | `public` | anyone |

A record's level is derived from `read[]`, never stored separately: the widest token present, or 1
when none. **Default on admission is level 1** — every write site creating a record starts it at
`team` only. **Widening is an explicit, audited act**: `PUT /api/{projects,documents}/:id/level`
with `{ level, confirm }` changes a record's level; nothing widens a record automatically. Level 4
requires `confirm: true` and refuses without it. A document cannot out-rank its project.

**Level 0: a sealed compartment, outside the ladder.** Not a fifth rung. A level-0 record is
encrypted; the plaintext never reaches Cosmos. `sysadmin` has no access to it — only the
`compliance` role can read it. A record leaves level 0 only through an explicit release to level 1
(`team`); there is no path back in.

**Selected Credentials: time-bound grants to named external parties.** A credential lets a named
party (a person, a group, or an API key) see specific records at levels 1-3, without changing the
record's level or anyone else's access. It has a start and end date and is revocable. Credentials
never touch the field plane; field visibility for the holder still follows their resolved level.
Level 4 needs no credential.

**Field plane.** Every caller resolves to one integer level, matching the ladder (1-4); a role not
on the ladder resolves to 4. Every field of every entity is classified in code,
`src/vis/catalog/<entity>.js`, with a `defaultVis` and a `maxVis` ceiling, reviewed in diffs and
tested as data, never read from Cosmos.

A record may carry a sparse `vis` dial (`{ eacExpires: 3 }`) overriding a field's baseline,
clamped to `[0, maxVis]`. A dial only refines visibility within the record's own level, never above
it: `effVis = min(effVis, levelOfRead(doc.read))`. Narrowing a record narrows its fields for free;
widening a record never widens a field on its own.

Redaction runs at the response boundary, not inside `getById`: `redactForAccess(entity, doc,
access)` runs at every `res.json` of an entity and on each repository row before search mapping. A
redacting `getById` would erase hidden fields on the next write by a lower-level caller, since
Cosmos upsert replaces the whole item. List reads use a catalog-derived `select` so never-visible
values do not leave Cosmos.

Unknown role, missing `access.level`, uncatalogued field, unknown entity, or an out-of-range dial
fail closed toward restriction. `read[]` keeps carrying role types only, never field levels.

## Consequences

- Every entity response site must call the redactor; a coverage test enforces this per call site.
- The field catalog must track what the merge and seed pipelines emit, not a source document's
  field list; a completeness test diffs the two.
- Day-one field defaults reproduce today's public output, not the source design's defaults, to
  avoid silently tightening or loosening what `eagle-public` already renders anonymously.
- `sysadmin` is superuser across levels 1-4 and has no route into level 0; only `compliance` does.
- Selected Credentials and the level-0 release flow are Phase 3 work, not live.
- Open EAO questions (who issues `project:<id>` roles, who holds `compliance`, credential
  defaults) are tracked in the design doc, not here.

## See also

- [docs/rbac-architecture.md](https://github.com/digitalspace/eagle-demi/blob/main/docs/rbac-architecture.md) — full model, audit, open questions
- [Attribute-Level-Access](Attribute-Level-Access) — level table, catalog format, `/api/me`
- [ADR-004: Read ACL Authorization Model](ADR-004-Read-ACL-Authorization-Model) — row visibility
- [ADR-007: Service-to-Service Credentials](ADR-007-Service-to-Service-Credentials) — `demi-service-write`
</content>
</invoke>
