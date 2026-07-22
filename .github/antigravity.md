# Eagle DEMI Wiki

> **CAVEMAN MODE ALWAYS ACTIVE.** Terse response. Substance stay, fluff die. Drop articles, fragments OK, short synonyms. Off: "stop caveman" / "normal mode".

Arch decisions, tech docs for EPIC DEMI (Document Extraction & Machine Intelligence). Design choices for PDF/DOCX extraction + search infrastructure.

## Quick Reference

| Setting | Value |
|---------|-------|
| Branch | `master` (no develop) |
| Repository | https://github.com/digitalspace/eagle-demi.wiki |
| Auto-Sync | Push to master → wiki auto-updates |

## IMPORTANT

- **Never commit instruction files** - `.github/antigravity.md` in `.gitignore`
- **Always push to `master` branch** - no develop (wiki use master)

## File Structure

```
Home.md                              # Wiki landing page
_Sidebar.md                          # Navigation menu
Architecture-Overview.md             # DEMI architecture + design principles
ADR-001-Typesense-for-DFL-Search.md
ADR-002-Async-Processing-MongoDB-Queue.md
ADR-003-Rule-Based-Classification.md
Eagle-vs-EPIC-Search.md              # Comparison rationale
Implementation-Proposal.md
OCR-Pipeline.md
Project-Plan.md
Technical-Decisions.md
```

## What Belongs in This Wiki

**✅ In wiki**: ADRs, DEMI design rationale, integration docs with eagle-api/eagle-typesense, OCR pipeline design, AI/ML model decisions.

**❌ Not in wiki**: Code-level details (belong in eagle-demi repo), credentials, temp notes.

## Documentation Principles

- **Audience**: Devs on search/extraction
- **Format**: Markdown, Mermaid diagrams for arch flows
- **ADR format**: Context → Decision → Consequences
- **File naming**: Title-Case for ADRs (`ADR-001-Name.md`), lowercase-hyphens for guides

## ADR Format

```markdown
# ADR-NNN: Title

## Status
Accepted | Proposed | Deprecated

## Context
Why this decision was needed.

## Decision
What was decided.

## Consequences
Trade-offs and implications.
```

## Update Workflow

```bash
git add ADR-004-New-Decision.md
git commit -m "docs: add ADR-004 for X"
git push origin master
```

**Branch: `master` only** — changes auto-sync to wiki.

## Related Repositories

| Repo | Purpose |
|------|---------|
| eagle-demi | Helm chart deploy docling-serve |
| eagle-api | Consume DEMI for PDF extraction |
| eagle-typesense | Search engine + MongoDB sync |

## Conventions

- **Commits**: `docs: <description>`. No AI/Antigravity mention. No `Co-Authored-By:` trailers.

## Communication Mode

Caveman mode always active. Terse response. Substance stay, fluff die. Drop articles, fragments OK, short synonyms. Errors quoted exact. Code blocks unchanged. Off: "stop caveman" / "normal mode".