# ADR-003: Rule-Based Classification Over LLM Inference

## Status

**Accepted — ASPIRATIONAL, not implemented in code (verified 2026-08-23).** Replaces the previous
"Reuse EPIC.search Embedder" ADR.

There is no classifier in DEMI. No `configs/` directory exists; nothing in `src/` reads
`document-types.yaml`, maps a document type to an ORCS code, or derives a retention class.
`orcsClassification` (`src/seed/transform.js:129`) is copied verbatim from Eagle's document
metadata. `classify()` in `src/chunker.js:99` is text-quality scoring for chunking and is unrelated
to this ADR. The decision below stands as the chosen approach for when AICT is built.

## Context

AICT needs to suggest metadata for uploaded files: document type, topic tags, ORCS classification, retention class. The original DEMI brief assumed LLM-based classification.

**Cost analysis of LLM classification (GPT-4.1-nano, May 2026 pricing):**
- GPT-4.1-nano: ~$0.0001 per document (~2,000 input tokens at $0.10/1M + ~200 output at $0.40/1M)
- 65,000 existing documents (Priority 1A): ~$26 one-time
- Ongoing: ~$0.02/day at peak upload volume (50 docs/day)
- Annual: ~$7/year for classification alone

> Note: Even though LLM classification is cheap with GPT-4.1-nano, the rule-based approach is preferred because it has **zero external dependencies**, works offline, and is deterministic/explainable.

**Question**: Is LLM accuracy necessary, or can simpler methods achieve "good enough" suggestions that a human reviewer confirms anyway?

Key insight: **The Metadata Verification Hold means a human ALWAYS reviews classifications.** The suggestions need to be "helpful starting points" — not production-grade autonomous decisions. 80% accuracy from rules is fine when humans verify 100%.

## Decision

**v1 uses rule-based classification exclusively. No LLM inference for metadata suggestions.**

### Classification Methods

| Metadata | Method | Expected Accuracy |
|----------|--------|-------------------|
| Document type | Keyword scoring against controlled vocabulary | ~70-80% |
| Topic tags | Term frequency matching against tag definitions | ~60-70% |
| ORCS code | Document type → ORCS mapping table (deterministic) | ~90% (given correct type) |
| Retention class | ORCS code → retention schedule (lookup) | 100% (given correct ORCS) |
| Title | PDF metadata `Title` field / first heading / filename parse | ~50-70% |
| Creator/Author | PDF metadata `Author` field / email From header | ~80% |
| Date | PDF metadata `CreationDate` / email Date header / filename pattern | ~85% |

### Controlled Vocabulary Structure

```yaml
# configs/document-types.yaml
- name: "Environmental Assessment Certificate"
  code: "EAC"
  indicators:
    high: ["environmental assessment certificate", "eac amendment"]
    medium: ["certificate holder", "certified project"]
    low: ["assessment", "certificate"]
  orcs_code: "15400-30"

- name: "Assessment Report"
  code: "AR"
  indicators:
    high: ["assessment report", "environmental assessment report"]
    medium: ["public comment period", "valued component"]
    low: ["assessment", "report", "environment"]
  orcs_code: "15400-20"
```

### Scoring Algorithm

```javascript
function classifyDocument(text, vocabulary) {
  const results = vocabulary.map(entry => {
    let score = 0;
    for (const keyword of entry.indicators.high) {
      if (text.toLowerCase().includes(keyword)) score += 10;
    }
    for (const keyword of entry.indicators.medium) {
      if (text.toLowerCase().includes(keyword)) score += 3;
    }
    for (const keyword of entry.indicators.low) {
      if (text.toLowerCase().includes(keyword)) score += 1;
    }
    return { name: entry.name, code: entry.code, score, orcsCode: entry.orcs_code };
  });

  return results
    .filter(r => r.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, 3);
}
```

### Deduplication

Not built. The original plan used Typesense's `similar_document_id` feature, which went with Typesense
in 2026-07-31. There is no equivalent in the current stack: retrieval is lexical BM25 with no vector
component, so there is no embedding to take a cosine of. Anything here would have to be built from
scratch — see [[Search-and-Retrieval]].

## Consequences

### Positive

- **$0 per-document cost** — no API calls, no tokens, no billing
- Deterministic and explainable — "scored 10 because text contains 'environmental assessment certificate'"
- Fast — classification runs in <100ms per document (just string matching)
- No external service dependencies (no Azure OpenAI, no API keys, no rate limits)
- Easy to tune — adjust keywords/weights in YAML without code changes
- Human reviewer sees top 3 suggestions with scores — can override easily
- Works offline, in air-gapped environments

### Negative

- Lower accuracy than LLM for ambiguous documents (~70% vs ~90%)
- Requires curating and maintaining keyword vocabularies
- Doesn't handle novel document types not in vocabulary
- No understanding of context — can't infer "this is a compliance report about fish habitat" from contextual clues alone

### Upgrade Path (v2+)

If rule-based accuracy proves insufficient after production deployment:

The original first step was Typesense `ts/e5-small` embedding similarity against known-type centroids.
That option no longer exists — the embeddings were never enabled and Typesense is gone — so an
embedding step would mean introducing a vector pipeline the project has deliberately not built.

What remains: add LLM classification as an opt-in per project, using a small model only where
confidence from rules is below threshold. AI is already in the stack as a search-result summarizer, so
this is no longer a question of adding a first external dependency.

### Decision Criteria for Upgrade

Move to LLM only if:
- Rule-based accuracy consistently below 60% in production
- Human reviewers report suggestions are unhelpful
- Volume justifies the API cost (not for 50 docs/day)
