# ADR-010: Attribute-level access control

## Status

Accepted.

## Context

DEMI gates records two ways: row visibility (`read[]`, `readClause`/`canRead`, OData `filterFor`)
and project scope (`project:<id>` roles). Neither controls which *fields* of a visible record a
caller sees; a staff member and an anonymous visitor who can both read a project get the same
document.

The design comes from "DEMI Role-Based Access Control & Field-Level Redaction" (Mark Lise,
Digitalspace), audited against the codebase, then revised against the EAO's sharing model. Full
model and audit in the design doc linked below.

## Decision

Add a third plane, field visibility, alongside the two that exist. Row visibility and project scope
are unchanged in mechanism; the row plane now carries an explicit sharing ladder.

**Row plane: a four-value ladder.** `read[]` holds ladder tokens, role types only, never ids, and is
not cumulative: a level-2 row's `read[]` carries no `team` token, so a `team`-only caller cannot
read an All-EAO row even in its own project.

| Level | Name | `read[]` | Matched by |
|---|---|---|---|
| 1 | Team only | `['team']` | `team`, matched as an OR arm against the caller's `project:<id>` roles |
| 2 | All EAO | `['staff']` | `staff` realm role |
| 3 | All IDIR | `['staff','idir']` | `staff` or IDIR login |
| 4 | Public | `['staff','idir','public']` | anyone |

Levels 2-4 all carry `staff`, so a staff caller reads every row at level 2+ with one token; level 1
rows are reached only through the team arm. A key's `projectScope` is a separate, unrelated
RESTRICTION set by the key's issuer: it ANDs against every read regardless of level, never merged
with the team grant.

A record's level is derived from `read[]`, never stored separately: the widest token present, or 1
when none. **Default on admission is level 1** — every write site creating a record starts it at
`team` only. **Widening is an explicit, audited act**: `PUT /api/{projects,documents}/:id/level`
with `{ level, confirm }` changes a record's level; nothing widens a record automatically. Level 4
requires `confirm: true` and refuses without it. A document cannot out-rank its project.

**Level 0: a sealed compartment, outside the ladder.** Not a fifth rung. A level-0 record is
encrypted; the plaintext never reaches Cosmos. `sysadmin` has no access to it — only the
`compliance` role can read it. A record leaves level 0 only through an explicit release to level 1
(`team`); there is no path back in.

**Selected Credentials (planned, Phase 3).** A named party (person, group, or API key) gets a
time-bound, revocable grant to see specific records at levels 1-3, without changing the record's
level, anyone else's access, or the field plane. Level 4 needs no credential.

**Field plane.** Every caller resolves to one integer level (1-4); a role not on the ladder
resolves to 4. Every field of every entity is classified in code, `src/vis/catalog/<entity>.js`,
with a `defaultVis` and a `maxVis` ceiling, reviewed in diffs, never read from Cosmos.

A record may carry a sparse `vis` dial (`{ eacExpires: 3 }`) overriding a field's baseline,
clamped to `[0, maxVis]`. A dial only refines visibility within the record's own level, never above
it: `effVis = min(effVis, levelOfRead(doc.read))`. Narrowing a record narrows its fields for free;
widening a record never widens a field.

Redaction runs at the response boundary, not inside `getById`: `redactForAccess(entity, doc,
access)` runs at every `res.json` and on each repository row before search mapping. A redacting
`getById` would erase hidden fields on the next write by a lower-level caller, since Cosmos upsert
replaces the whole item. List reads use a catalog-derived `select` so hidden values never leave
Cosmos.

Unknown role, missing `access.level`, uncatalogued field, unknown entity, or an out-of-range dial
fail closed toward restriction.

## Consequences

- Every entity response site must call the redactor; a coverage test enforces this per call site.
- The field catalog must track what the merge and seed pipelines emit, not a source document's
  field list; a completeness test diffs the two.
- Day-one field defaults reproduce today's public output, not the source design's defaults, to
  avoid silently tightening or loosening what `eagle-public` already renders anonymously.
- `sysadmin` is superuser across levels 1-4 and has no route into level 0; only `compliance` does.
- The level-0 release flow is Phase 3 work, not live.
- Open EAO questions (who issues `project:<id>` roles, who holds `compliance`) are tracked in the
  design doc, not here.

## See also

- [docs/rbac-architecture.md](https://github.com/digitalspace/eagle-demi/blob/main/docs/rbac-architecture.md) — full model, audit, open questions
- [Attribute-Level-Access](Attribute-Level-Access) — level table, catalog format, `/api/me`
- [ADR-004: Read ACL Authorization Model](ADR-004-Read-ACL-Authorization-Model) — row visibility
- [ADR-007: Service-to-Service Credentials](ADR-007-Service-to-Service-Credentials) — `demi-service-write`
</content>
</invoke>
