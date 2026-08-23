# ADR-006: AI summarization over BM25 results

## Status

**Accepted**, 2026-08-04. Built and live on `main` (verified 2026-08-23): `src/routes/api.js:54`, `src/ai/summarize.js`; `SUMMARY_ENABLED=true` in test app settings; returns 401 anonymous.

Extends [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]] and [[Search-and-Retrieval]]: retrieval is
unchanged by this decision. It only adds a step after it.

## Context

Search returns three columns of hits and nothing that answers the question. We want a short
generated summary above the results, grounded in the retrieved chunks and citable back to them.

The constraint that shapes everything below was settled before this ADR and is not reopened by it:

> **Retrieval stays lexical BM25. AI is a summarizer over the final top-N, not a retriever.**

It is already written into `src/search/ai-search.js:6-7` and `azure/modules/ai-search.bicep:8-12`.
No embeddings, no vector field, no per-query semantic reranker.

**CORRECTION 2026-08-23:** a per-query semantic reranker IS live on chunks — `azure/search/indexes/chunks.json:145-160` declares the `chunks-semantic` config and `src/search/ai-search.js:714` enables it by default for every chunk query. The `ai-search.bicep:8-15` 'classic lexical only' comment is stale committed config; code wins.

## Decision

Bring our own summarizer. A small chat model (`gpt-5-mini` / 4o-mini class) deployed in a Foundry
account, called from `demi-api` over the top 8 chunks a normal BM25 search already returned.

```
"pipeline safety near watercourse"
  1. tokenize + build Lucene query        ai-search.js:208-329   plain code
  2. BM25 + OData ACL filter              ai-search.js:335-429   lexical, no AI
  3. top 8 chunk ids by BM25 score                               no AI
  4. fetch those 8 chunks from Cosmos     chunks.js:69           DB read, no AI
  5. LLM: 8 chunks → 3 sentences + [n] citations                 ← the only AI call
```

The model never selects documents, re-ranks, rewrites the query, or sees anything outside those
eight chunks. Delete the Foundry account and steps 1–4 still work; only the panel disappears.

| | |
|---|---|
| Model | `gpt-4.1-mini` (2025-04-14), Standard (regional) deployment. Not gpt-5-mini or 4o-mini — both are GlobalStandard-only in canadaeast, which would move inference out of country |
| Region | **canadaeast** |
| Network | `publicNetworkAccess: Disabled`, inbound private endpoint into the canadacentral `10.0.2.0/24` PE subnet |
| Auth | Keyless — `demi-identity-dev` UAMI + `Cognitive Services User` |
| Callers | **Privileged only.** No anonymous or public AI in v1. |
| Cost | ~0.0023 CAD/query → ~2.32 CAD/mo at 1k queries. Derived, not billed: 2,835 prompt / 124 completion tokens measured on dev 2026-08-05, priced against the canadaeast `gpt 4.1 mini Inp/Outp regnl` retail meters (0.70 / 2.70 CAD per 1M, checked 2026-08-06). CAD because the subscription bills in CAD — `az consumption budget list` reports `demi-budget-dev` in CAD. This row read ~$0.00063 USD until 2026-08-06 — it priced 4o-mini, which is not what is deployed |

This is Microsoft's own documented RAG pattern — search retrieves, the app calls the LLM, the LLM
composes; `azure-search-openai-demo` is the canonical sample. Steps 3→5 are that pattern verbatim.
The *retrieval* half is deliberately more conservative than Microsoft's current guidance, which
pushes hybrid BM25 + vector + semantic ranker.

## Why not the built-in AI Search features

Both were evaluated. Neither avoids provisioning our own LLM.

### Semantic answers / captions — not summarization, and blocked three ways

Extractive, no LLM to provision, 1000 free requests/month then per-1000 on Basic+. It is the only
option here that needs no Foundry account, and it still does not work:

1. **It does not summarize.** The docs are explicit — "verbatim content in your search index…
   It's not a generated answer", and the extraction model "doesn't compose new language".
2. **It only fires on question-shaped queries** ("what is", "how to"). DEMI's box is a keyword box.
   `pipeline` returns `@search.answers: []`, always. Answer processing is skipped outright when the
   string does not look like a question.
3. **It needs `queryType: semantic` + a semantic configuration**, replacing the Lucene fuzzy/prefix
   query at `ai-search.js:307-358`. That is the per-query semantic reranker the boundary rules out,
   and it costs the fuzzy search that [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]] rejected an
   entire cheaper database over.

And the blocker that ends it regardless: extraction reads text from the fields named in the semantic
config, but `content` is `retrievable: false`. That is not a mutable field property — flipping it
means a full reindex, and it puts full chunk text in reach of anything that can query the index.

**CORRECTION 2026-08-23:** `content` is `retrievable: true, stored: true, searchable: true` (`chunks.json:114-130`). What keeps whole chunks out of responses is the `select` list (`ai-search.js:719`), not retrievability. The Cosmos point-read still runs as the second ACL gate (`search.js:895-905`) — keep that conclusion, correct the reason.

### Agentic retrieval `outputMode: "answerSynthesis"` — real, but the LLM is still ours

This one genuinely generates summaries with `[ref_id:n]` citations. It does not save the Foundry
account: the knowledge base *specifies* our deployment, the search service needs `Cognitive Services
User` **on our resource**, and synthesis bills to **our** Azure OpenAI. It changes who places the
call, not whether we provision the model.

What it adds on top:

- Preview-only API (`2026-05-01-preview`); only parts of agentic retrieval are GA in `2026-04-01`.
- LLM query planning replacing BM25, plus mandatory semantic reranking of every subquery — the
  boundary, twice.
- A second token meter on AI Search, on top of the Azure OpenAI one.
- Knowledge base and knowledge source objects that would live only in the live service, with no
  export path back into the repository. The index, indexer and data-source definitions were in
  exactly that state when this ADR was written; they have since been exported and committed under
  `azure/search/`, which is what the same problem looks like once someone does the work. Nobody has
  done it for knowledge bases, and the API offers no equivalent.

## Consequences

### One extra round-trip, by design

A normal Azure RAG app gets chunk text back in the search response — one call. Ours cannot, because
`content` is `retrievable: false`, so step 4 point-reads ≤8 chunks from Cosmos. Cheap (~2–5 ms each
on a PK'd container) and off the paved path. It is the price of keeping full chunk text out of
anything that can query the index, and that trade was made deliberately.

**CORRECTION 2026-08-23:** `content` is `retrievable: true, stored: true, searchable: true` (`chunks.json:114-130`). What keeps whole chunks out of responses is the `select` list (`ai-search.js:719`), not retrievability. The Cosmos point-read still runs as the second ACL gate (`search.js:895-905`) — keep that conclusion, correct the reason.

### The summarizer inherits BM25's recall ceiling, and no probe covers it

Recall@10 is 0.620 on 71 labels, one standard error ~0.059 — see [[Search-and-Retrieval]] and the
label debt in `TODO.md`. If BM25 misses the right chunk, the model will fluently summarize the wrong
ones.

The grounding probe proves the model refuses when handed *nothing*. It says nothing about the model
being handed the *wrong* thing, and no cheap probe does. The honest mitigation is label debt, which
is already blocking further retrieval work. **Do not read a confident summary as evidence retrieval
was correct.**

### Privileged-only bounds the blast radius

A `<mark>` fragment discloses a phrase; a synthesized cross-chunk paraphrase discloses substance.
Gating v1 to privileged callers reduces cost, abuse, and disclosure to a small known population.
Opening it later is a middleware swap plus the ACL probe in [[ADR-004-Read-ACL-Authorization-Model]].

`ADMIN_API_KEY` grants `['sysadmin','staff','demi-admin']` unconditionally (`helpers/auth.js`).
Anything holding that key gets unfiltered summaries — not new, but the summarizer widens what one
request with it can pull out.

### Two gates, both load-bearing

The search leg is ACL-filtered by `filterFor(access)` and the Cosmos fetch re-checks via
`chunks.getById(access, …)`. Neither is belt-and-braces; keep both. The `empty` flag must
short-circuit before any request is issued — **OData has no `false` literal**, so a null or empty
filter is *unrestricted*.

## Notes

- Deployment is by hand. `azure/main.bicep` did not build this environment, and CI only runs
  `az bicep build`, so `azure/modules/foundry.bicep` is a dead module until someone applies it.
  Record the steps actually used in [[Azure-Environments]].
- Provisioning a `Microsoft.CognitiveServices` account is what the BC Gov **AI Services Hub** process
  governs (<https://bcgov.github.io/ai-hub-tracking/>). It was skipped for `demi-search-dev`. Submit
  before provisioning, not after — see [[BC-Gov-Azure-Landing-Zone]].
- `Deny-PublicPaaSEndpoints` rejects the deployment with `RequestDisallowedByPolicy` unless
  `publicNetworkAccess: 'Disabled'`. Do not declare a private DNS zone; the landing zone attaches one
  by policy and the A-record appears ~10 min later, which looks like a missing zone if checked early.

### Why canadaeast and not canadacentral

Everything else in `c4b0a8-dev-rg` is canadacentral, and this one resource is not. **canadacentral
has no Standard (regional) pay-per-token deployments** — only `global-standard`, which routes
inference to any Microsoft region worldwide. canadaeast is the only Standard option in the Canada
geography, so it is the only way to keep inference in-country. Private endpoints work cross-region,
so the PE still lands on the existing canadacentral PE subnet.

## References

- [[Search-and-Retrieval]] — the pipeline this attaches to, and the recall numbers
- [[ADR-004-Read-ACL-Authorization-Model]] — the ACL both gates compose
- [[ADR-005-Cosmos-Full-Text-Search-Ruled-Out]] — why fuzzy is a hard requirement
- [[BC-Gov-Azure-Landing-Zone]] — `Deny-PublicPaaSEndpoints`, DNS zone attachment
