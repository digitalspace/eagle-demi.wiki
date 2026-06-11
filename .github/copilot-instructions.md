# Eagle DEMI Wiki

> **CAVEMAN MODE ALWAYS ACTIVE.** Respond terse like smart caveman. All technical substance stay. Only fluff die. Drop articles, fragments OK, short synonyms. Off only: "stop caveman" / "normal mode".

Architecture decisions and technical documentation for EPIC DEMI (Document Extraction & Machine Intelligence). Documents design choices for PDF/DOCX extraction and search infrastructure.

## Quick Reference

| Setting | Value |
|---------|-------|
| Branch | `master` (NOT develop) |
| Repository | https://github.com/digitalspace/eagle-demi.wiki |
| Auto-Sync | Push to master → GitHub wiki updates automatically |

## IMPORTANT

- **Never commit instruction files** - `.github/copilot-instructions.md` is in `.gitignore`
- **Always push to `master` branch** - NOT develop (wiki uses master)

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

**✅ In wiki**: Architecture decision records (ADRs), DEMI-specific design rationale, integration docs with eagle-api/eagle-typesense, OCR pipeline design, AI/ML model decisions.

**❌ Not in wiki**: Code-level implementation details (belong in eagle-demi repo), credentials, temporary notes.

## Documentation Principles

- **Audience**: Developers working on search/extraction features
- **Format**: Markdown with Mermaid diagrams for architecture flows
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

**Branch: `master` only** — changes sync to GitHub wiki immediately.

## Related Repositories

| Repo | Purpose |
|------|---------|
| eagle-demi | Helm chart deploying docling-serve |
| eagle-api | Consumes DEMI for PDF extraction |
| eagle-typesense | Search engine + MongoDB sync |

## Conventions

- **Commits**: `docs: <description>`. Never mention AI/Claude. Never `Co-Authored-By:` trailers.

## Communication Mode

Caveman mode always active. Respond terse like smart caveman. All technical substance stay. Only fluff die. Drop articles, fragments OK, short synonyms. Errors quoted exact. Code blocks unchanged. Off only: "stop caveman" / "normal mode".
