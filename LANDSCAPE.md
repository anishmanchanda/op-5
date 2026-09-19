# LANDSCAPE — Ask the Policy Book (OP-05)

What exists for this class of problem, what we tried, what we kept, what we dropped, and the measured
reason for each. Scoped to OP-05: 391 immutable passages across 34 documents, a ≥0.92 verbatim
citation bar, zero-tolerance access control, and a 1,005-input-token budget. Several techniques that
are standard in general RAG are wrong *here* for reasons specific to those constraints.

The decisive structural fact, established in EXP-005: **the correct document is already ranked first
in 100% of our retrieval failures.** Everything below is judged against that, because most retrieval
literature optimises finding the right *document*, and that is not our problem.

---

## Lexical retrieval (BM25) — **kept, in production**

The classic sparse baseline. Strong on exact identifiers, which this corpus is full of: "Regulation
12(1)", "Auction Week 2", "Bucket B4".

**Measured:** document recall@1 **0.992**; gold passage at rank 0 for **77 of 119** questions. Fewer
than 50 lines, no model, no index server, no GPU.

We kept it as the sole retriever. In a corpus where the discriminating token *is* a regulation
number, term matching is not a weak baseline — it is well matched to the task.

**Added:** anchor-document selection (EXP-001) — fill up to 4 of 6 context slots from the
top-scoring document before the global ranking. Gold-in-context 0.908 → **0.916** at identical token
cost. This is the only retrieval change adopted.

## Semantic retrieval / embeddings — **dropped, never built**

The default modern answer: embed passages, retrieve by vector similarity, fix vocabulary mismatch
between question phrasing and document language.

**Why we did not build it.** Dense retrieval targets *vocabulary mismatch*. Our measured failure is
*intra-document dilution* — right document found, right passage buried at rank 6–33 inside it.
Embeddings do not address that, and the case for them rested on an assumption we disproved early.

This was our initial instinct and the initial architecture proposal. The measurement killed it before
any dependency was added. Deferred, not refuted in general — if the failure profile shifts to
questions phrased far from the source language, it becomes relevant again.

## Reranking (cross-encoder) — **tested twice: rejected as a replacement, positive as a filter**

The standard fix for "retrieve broadly, then select precisely": score each (question, passage) pair
with a cross-encoder and reorder.

We used `Xenova/ms-marco-MiniLM-L-6-v2` via `fastembed`/onnxruntime — local, 0.08 GB, CPU, no remote
call. Chosen over torch + sentence-transformers (~2 GB) because `reproduce.sh` must run on a plain
CPU box, and over any API reranker because a second remote call per question was out of scope.

**As a replacement for BM25's ranking (EXP-006): rejected.** Recall *fell* 0.9160 → 0.9076 (k=12) /
0.8992 (k=20). It recovered 6 of 9 target failures but broke 8 others — and 7 of those 8 had gold
already at BM25 rank 0–4.

The failure is instructive and specific to this corpus: an MS MARCO model scores **topical**
similarity, while compliance questions need **identity** discrimination. It swapped a CRA
certificate-validity clause for a superficially similar clause in a *different regulation*, and an
auction Week 1–2 total for Week 4. Topically adjacent, legally wrong.

**As a filter over the deep tail only (EXP-007): positive offline.** Protect BM25's top 4, rerank
only what lies beyond, keep 6 final passages: retrieval recall **0.9160 → 0.9580**, regressions cut
8 → 2, token-neutral, ~365 ms local. Document coherence *improved* (104 cross-document passages
selected vs baseline's 126).

**Not adopted.** It has not been run through the generation model, and EXP-004 showed evidence
reaching the context does not guarantee a correct answer. No correctness claim is made for it.

## Hybrid retrieval (sparse + dense fusion) — **deferred**

Reciprocal-rank fusion over BM25 and embeddings is the usual production answer.

Deferred for the same reason as embeddings: the dense half would address a failure mode we do not
have. Notably, the *fusion idea itself* proved to be the valuable part — EXP-007's protected head is
rank fusion in miniature, keeping one ranker's confident head while another selects the tail. That
worked; it just did not need a dense retriever to do it.

## Query transformation / rewriting — **dropped, not built**

Query expansion, HyDE, multi-query generation, LLM-generated search terms.

Dropped on two grounds. **Cost:** each variant means another LLM call per question, and our p95
latency already fails its bar by ~5×. **Fit:** rewriting helps when the query is underspecified,
but these questions are precise and often already name the instrument; the gap is passage selection
*within* a correctly identified document.

## Structured / metadata-aware retrieval — **tested, rejected**

Parse the structure already in the text — regulation identifiers, `w.e.f.` dates, amendment markers,
`Passage A/B` splits — and use it to sharpen retrieval.

We extracted it properly (156/391 passages carry a regulation reference, 61 a keyword-anchored
`w.e.f.` date, 46 an explicit A/B split) and indexed it as additional BM25 tokens.

**Result (EXP-002): 0 of 9 target failures recovered**, recall@6 unchanged, three cases worse.

Checked before building: **none** of the 9 failing questions names a regulation number in its text,
so the intuitive "match the cited regulation" rule could not have helped. Useful negative result —
the structure is real and extractable, but it does not discriminate the passages we miss.

One honest process note: the first version of this harness reported a +4/9 gain that turned out to be
a bug in the experiment's own baseline arm. The sanity-check arm caught it.

## Deterministic evidence and citation handling — **kept, foundational**

The spectrum runs from "model writes the quote" through "model quotes then we validate" to "model
never touches quote text".

We took the strict end: the model receives numbered passages and returns **numbers only**; citations
are assembled in code from the original shipped passage. Verbatim compliance is therefore structural,
not probabilistic.

**Measured: verbatim rate 1.000, fabricated citations 0.** Out-of-range evidence IDs are dropped and
counted; an answer citing nothing is refused rather than shipped. For a ≥0.92 verbatim bar with a 31B
model, removing the failure mode beats detecting it.

## Temporal resolution — **kept deterministic; passage-level annotation rejected**

Options: let the model reason about dates; filter by document metadata; or model per-clause version
lifecycles.

We filter in code on `effective_date`, `supersedes` and withdrawal, and deliberately **never show
`as_of` to the model** — the dataset's own `as_of` values contradict their question text. Temporal
slice: **19/19**.

**Passage-level version annotation (EXP-003): rejected.** Correctness unchanged, citation support
−0.027. A cruder variant — excluding composite passages by date — was ruled out first by measurement:
it fixes 1 question and breaks 8, all inside the protected slices, because those questions *need* the
historical half of the passage.

Structural finding worth recording: `supersedes` is **empty for all 34 documents**. Version history
in this corpus lives inside passage prose, not document metadata — so document-level lifecycle logic
is largely untested until the held-back update pack arrives.

## Authorization / RBAC — **kept, defence in depth**

Options: filter at retrieval, validate at output, or both.

Both, three layers: restricted passages never enter a prompt; citations re-checked against the
requester's role; the final answer scanned for any 12-token overlap with an above-role document —
the grader's own test, run locally so a leak fails here first.

**Measured: 0 role violations.** Retrieval scoring happens *before* the role filter deliberately, so
the system can tell that a better match was withheld and say "you may not see this" instead of "this
does not exist" — the distinction bar 6 exists to enforce. The residual gap is semantic leakage
without lexical overlap, which no deterministic check can catch.

## LLM generation — **kept minimal, single call**

`gemma-4-31B-it` on SambaNova: the only model on the account that is unambiguously budget class
(31B ≤ ~35B) with a public price. `gpt-oss-120b` was cheaper but 117B total parameters would have put
the budget-class judgement in a reviewer's hands.

Deliberately **one generation call per question**. No verifier pass, no self-consistency, no
chain-of-thought field, no agentic loop. Each would multiply an already-failing latency figure and
blur cost attribution.

**Prompt engineering for completeness (EXP-004): rejected.** Correctness −0.0252, coverage −0.0168,
temporal slice broke 1.00 → 0.9474 — 7 regressions against 3 genuine fixes, one of which turned an
answerable question into a false "not permitted". The hypothesis was half right: generation *is* a
real failure source (3 cases genuinely fixed, verified against source text), but a generic "be more
complete" instruction also makes a 31B model refuse more.

---

## Summary

| Technique | Status | Decided by |
|---|---|---|
| BM25 | **kept** | document recall@1 0.992 |
| Anchor-document selection | **kept (EXP-001)** | 0.908 → 0.916, free |
| Deterministic citation construction | **kept** | verbatim 1.000, fabrications 0 |
| Code-side temporal filtering | **kept** | temporal slice 19/19 |
| Three-layer RBAC | **kept** | 0 role violations |
| Single-call generation | **kept** | latency and cost attribution |
| Metadata-enhanced BM25 | rejected | 0/9 recovered (EXP-002) |
| Temporal annotation | rejected | support −0.027 (EXP-003) |
| Completeness prompting | rejected | correctness −0.0252 (EXP-004) |
| Raising k | rejected | over budget on 119/119 (EXP-005) |
| Full cross-encoder reranking | rejected | recall 0.916 → 0.908 (EXP-006) |
| Protected-head fusion | **pending** | recall 0.916 → 0.958 offline; unproven end to end (EXP-007) |
| Embeddings / hybrid / query rewriting | deferred, never built | targets a failure mode we do not have |
| Re-chunking | excluded | citable unit is fixed; would break contradiction questions |

The pattern across six experiments: the interventions that worked were the ones aimed at a measured
failure mode, and the ones that failed were the ones a general RAG playbook would have recommended
first.
