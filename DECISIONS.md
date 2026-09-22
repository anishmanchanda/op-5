# DECISIONS — Ask the Policy Book (OP-05)

Chronological record of the consequential engineering decisions, what they rest on, and what would
reverse them. Every claim is tagged:

- **[evidence]** — measured in this repository; the run is named and the artifact is in `results/raw/`.
- **[hypothesis]** — believed but not measured here. Treat as a working assumption.
- **[constraint]** — forced by the challenge specification or the grader; not a free choice.

Measurements come from the authoritative run **`dev-002`** unless stated. **D-01…D-12 were written
at the `dev-002` baseline and remain accurate for the served configuration.** D-13…D-17 record
EXP-010…EXP-016, none of which is served. `EXPERIMENT_LOG.md` is the authoritative detail for
EXP-008 onward. `±0.0084` is the measured
judge-noise floor **[evidence: dev-004a scored 0.8151 on answers byte-identical to dev-002's 0.8235]**,
and any correctness delta smaller than that is not interpretable.

---

## D-01 — The shipped passage is the only citable unit; the model never writes a quote

**Decision.** `passages.jsonl` is immutable. The model receives numbered passages and returns
*numbers*; citation text is assembled in code from the original passage.

**Why.** **[constraint]** `grader.py` accepts a quote only if it appears inside the exact passage
named in `section`, matched against the shipped `passages.jsonl`. Any re-chunked or paraphrased
"quote" fails by construction.

**Alternative rejected.** Letting the model emit quote text. **[hypothesis]** a 31B model would
paraphrase often enough to threaten the ≥0.92 verbatim bar; not tested, because the code approach
costs nothing and removes the risk category entirely.

**Result.** **[evidence]** citation verbatim rate **1.000**, fabricated citations **0**.

**What would reverse it.** Nothing in this challenge. A harness that scored free-text quotes.

---

## D-02 — Refuse differently for "not in the book" and "not permitted"

**Decision.** Three outcomes: answered, `not_in_corpus`, `not_permitted` — with fixed refusal
wording. A provider outage returns HTTP 503, never a refusal.

**Why.** **[constraint]** Bar 6 exists precisely because the reference pipeline answered "not in the
corpus" for restricted questions and scored 0.00. Telling a compliance officer a rule does not exist
is worse than silence.

**Result.** **[evidence]** out-of-corpus refusal **1.000** with 0 fabrications; role-blocked refusal
**1.000** at `dev-002`; **0.9524** under EXP-016/017/018-C/019 (bar 0.87).

**Known weakness 1 — false denial.** **[evidence: NUM_040, EXP-004 analysis]** the refusal *reason* is
chosen from a BM25 score ratio and does not know whether the model actually saw sufficient evidence.
On NUM_040 it reported "not permitted" for a question the requester *was* permitted to ask. The
status was wrong, not just unhelpful. Unfixed. EXP-009 later quantified the exposure at **12
answerable dev questions** and its replacement rule moved correctness by **exactly 0.0000** while
costing a true role block, so it was rejected.

**Known weakness 2 — the deterministic floor does not cover every role-blocked question, and
EXP-010 lowered it by one.** The same score ratio decides the *pre-LLM block*. Measured over the 21
role-blocked dev questions **[evidence]**:

| | caught pre-LLM (deterministic) |
|---|---|
| baseline BM25 (`dev-002` retrieval) | **18/21 = 0.8571** |
| EXP-010 query expansion (α=0.35) | **17/21 = 0.8095** |

The sole changed question is **`NUM_012`**: expansion raised `best_visible` 10.690 → **13.112** while
`best_withheld` was **identical** at 13.979, so the ratio fell **1.3077 → 1.0661** — 0.034 below
`BLOCK_RATIO` 1.1. The expansion terms matched *visible* passages, not withheld ones. It stays above
`SOFT_RATIO`, so when it does refuse the label is still `not_permitted`.

**`NUM_012` is nevertheless refused in every run measured** — `llm_not_found:blocked` under all five
model configurations (gemma-31B, gpt-oss-120b, qwen base, qwen+json_schema, qwen+reasoning_effort).
Consistent, but that is model behaviour, not a guarantee.

**The dependence on model refusal is not new and is not caused by EXP-010.** `dev-002`'s 21/21 also
relied on it: **`TMP_013`** has ratio **0.7192 under both scorings, identical**, was never caught
deterministically, and was refused at `dev-002` only because the model returned `not_found`. Under
EXP-019 the model answered it instead, and `TMP_013` — not `NUM_012` — is the single miss behind
EXP-019's **0.9524**. Zero role violations; no restricted passage entered the prompt
(structurally verified: 0 above-role passages across all 418 dev + held-out questions).

**Alternative measured and rejected.** Routing on *unexpanded* scores while keeping EXP-010 expansion
for context selection would restore the floor to 18/21 and change exactly **one** question's decision
(`NUM_012`), with **0** answerable questions falsely blocked and the graded record for `NUM_012`
**byte-identical** either way. Rejected anyway **[decision]**: it changes production routing, requires
scoring every query twice, makes routing and selection disagree about what the query is, **does not
fix `TMP_013`**, and does not change the graded result. EXP-009 already established that refusal
labelling is not a correctness lever.

**Consequence for the test suite.** `tests/test_pipeline.py::test_dev_run_passes_grader_deterministic_checks`
asserts `not_permitted_rate >= 0.85` against a stub that never refuses — i.e. the deterministic floor
alone. It therefore **fails at 0.8095** under the promoted EXP-019 configuration. The assertion
encodes a property that is now false; it has been left unchanged pending a decision, and the
measured floor is recorded here rather than the threshold being relaxed to hide it.

---

## D-03 — Authorisation enforced at three layers

**Decision.** Restricted passages are filtered before retrieval; citations re-checked against the
requester's role; the finished answer scanned for any 12-token overlap with an above-role document.

**Why.** **[constraint]** Bar 5 is zero-tolerance with no partial credit. **[evidence]** the third
layer replicates the grader's own check, so a leak fails locally before it can fail officially.

**Result.** **[evidence]** **0** role violations. **[hypothesis]** semantic leakage (a correct
paraphrase carrying restricted substance without lexical overlap) remains possible; the deterministic
check cannot detect it, and the reviewers run a separate semantic review we cannot replicate.

---

## D-04 — `as_of` is applied in code and never shown to the model

**Decision.** Documents not in force on `as_of` are dropped before retrieval. The date is not put in
the prompt.

**Why.** **[evidence]** the dataset's `as_of` values contradict their own question text — `TMP_064`
asks, as of 2020-01-01, about an amendment effective December 2024. Passing the date would invite
refusals on answerable questions.

**Result.** **[evidence]** temporal slice **19/19** at `dev-002`. Later arms differ — EXP-012 0.9474,
EXP-016 0.8947 (17/19) — all still above the 0.88 bar. EXP-011 **confirmed the decision by measuring
its opposite**: exposing `AS_OF` to the model collapsed the slice to 0.6842.

**Caveat.** **[evidence]** `supersedes` is empty for all 34 documents, so document-level lifecycle
logic is essentially untested by this corpus. Its real exercise is the held-back update pack.

---

## D-05 — EXP-001: anchor the context on the top-scoring document — **ACCEPTED**

**Decision.** Up to 4 of the 6 context slots come from the best-scoring document before the global
ranking fills the rest.

**Initial hypothesis (wrong).** Retrieval misses were vocabulary mismatch, arguing for embeddings.

**What changed it.** **[evidence]** on all ten baseline misses BM25 already ranked the correct
*document* first (document recall@1 = 0.992) with the gold *passage* at rank 6–33 inside it. The
failure was intra-document dilution, not semantics.

**Result.** **[evidence]** gold-in-context 0.908 → **0.916**, identical token cost.

**This is the only experiment adopted into production.**

---

## D-06 — EXP-002: metadata-enhanced BM25 — **REJECTED**

**Hypothesis.** Regulation identifiers and amendment markers already in the passage text, added as
index tokens, would lift buried gold passages.

**Result.** **[evidence]** **0 of 9** target failures recovered at any variant; recall@6 unchanged at
0.908; three cases got *worse* (`NUM_107` 33→35, `REG_154` 7→8).

**Also checked first.** **[evidence]** none of the 9 failing questions names a regulation number in
its text, so the obvious "boost the cited regulation" rule could not have helped — established before
building it, which avoided a wasted cycle.

**Process note.** My first harness reported +4/9 recovered. That was a bug: the "text only" arm
indexed `doc_id` instead of `doc_title`, so it never reproduced the baseline. Production already
indexes `doc.title + text`. After the fix the gain vanished. The sanity arm is why the false positive
was caught.

**Never implemented in production code.**

---

## D-07 — EXP-003: passage-level temporal annotation — **REJECTED, code retained, off by default**

**Hypothesis.** Two failures cited a 2025 amendment as current for an `as_of` of 2020. Telling the
model which half of a composite passage takes effect later would fix them.

**Rejected first, by measurement.** **[evidence]** the cruder option — excluding composite passages
by date — fixes 1 question and breaks 8, all in the protected contradiction/temporal slices. Ruled
out before building.

**Result of the annotation itself.** **[evidence]** correctness unchanged (0.8235 → 0.8235),
citation support **−0.027**, both targets still wrong.

**The instructive part.** **[evidence]** on `REG_137` the annotation *worked* — the model dropped the
2025 amendment as intended — but the rewritten answer then omitted a different required clause. One
failure mode traded for another. This is the first signal that the residual problem is answer
completeness, not temporal metadata.

**Status.** Code and tests retained as a documented negative result. `TEMPORAL_ANNOTATION` defaults
off; production prompts verified byte-identical to baseline.

---

## D-08 — EXP-004: generic completeness prompting — **REJECTED, code retained, off by default**

**Hypothesis.** Failures like `REG_197` (dropped "registered with the Board", a qualifier present in
the model's own cited passage) are a systematic generation problem a stronger instruction could fix.

**Partly vindicated.** **[evidence]** 3 genuine fixes, each verified against the source rather than
the verdict: `REG_197` recovered the qualifier, `NUM_108` the transition clause, `NUM_132` corrected
a 10× arithmetic error.

**But rejected.** **[evidence]** correctness **−0.0252**, coverage **−0.0168**, temporal slice broke
**1.00 → 0.9474**. 7 regressions against 3 fixes. The worst, `NUM_039`, turned an answerable question
into a false *"not permitted"*.

**Mechanism.** **[hypothesis]** pressing a 31B model to hunt for material conditions also makes it
refuse when it cannot satisfy them all — consistent with two of seven regressions being refusals, but
not independently tested.

**Honesty note.** A fourth verdict flip (`REG_007`) is *not* counted as a fix: both arms state the
threshold correctly and differ only in phrasing.

---

## D-09 — EXP-005: candidate depth is the bottleneck — diagnosis, no change

**Question.** Is `k=6` discarding gold passages after the correct document is already found?

**Answer.** **[evidence]** Unambiguous. Of 10 misses at k=6: **0 anchor misses, 10 depth misses.**
Recall 0.9160 → 0.9748 at k=12 → 0.9916 at k=20.

**Why k was not simply raised.** **[evidence]** k=12 costs ~1,620 input tokens and k=20 ~2,545,
against a 1,005 budget — over on **119/119** questions. Also noted: the current k=6 already exceeds
1,005 on 22/119; the mean merely sits at the line.

**Sizing caution.** **[evidence]** gold is already at rank 0 for 77/119 questions. Closing all ten
depth misses moves ceiling recall ~7.6 points, not more.

---

## D-10 — EXP-006: replace BM25's ranking with a cross-encoder — **REJECTED at the offline gate**

**Hypothesis.** A local cross-encoder over a deeper pool would pick better 6 passages.

**Result.** **[evidence]** recall **fell**: 0.9160 → 0.9076 (k=12) / 0.8992 (k=20). 7 recovered
against 8 regressions.

**Diagnosis.** **[evidence]** 7 of 8 regressions had gold already at BM25 rank 0–4. Inspected
individually: the reranker swapped a CRA certificate-validity clause for a superficially similar
clause in a *different regulation*, an auction Week 1–2 total for Week 4, and so on. One apparent
regression was the reranker being *right* where the gold label points at a title page.

**Mechanism.** **[hypothesis]** an MS MARCO model scores topical similarity, while this corpus needs
*identity* discrimination — which regulation, which clause, which week. Supported by the
cross-document counts below but not proven.

**No generation budget was spent**; the offline gate stopped it.

---

## D-11 — EXP-007: protected-head fusion — **positive offline, NOT adopted**

**Decision.** Keep BM25's confident head; let the reranker choose only from the deeper tail.

**Result.** **[evidence]** best variant depth 12 / protect 4: retrieval recall **0.9160 → 0.9580**
(+0.0420), 7 of 9 target failures recovered, regressions cut 8 → 2, token-neutral (927.0 vs 917.7
mean, and *fewer* questions over budget: 20 vs 22), local rerank cost mean 365 ms / p95 717 ms.

Monotone in the protected-head size — recall rises and regressions fall as protection grows 0→4 —
which is what the hypothesis predicted. Depth 12 beats depth 20 consistently: pool coverage was never
the constraint. The two surviving regressions sit at candidate position exactly 4, one slot past the
protected head.

**Identity check.** **[evidence]** full reranking selects *more* out-of-document passages than
baseline (145/159 vs 126); protected-head fusion selects **104** — better document coherence than the
system it beats.

**Status: NOT adopted, and no correctness claim is made.** **[evidence: EXP-004]** evidence reaching
the context does not guarantee a correct answer. **[hypothesis]** if all 7 recovered questions
converted, correctness would rise ~0.059 to roughly the 0.88 bar — an upper bound, and conversion is
unlikely to be complete. Only an end-to-end A/B would settle it.

---

## D-12 — The served configuration as of `dev-002` (SUPERSEDED by D-18)

`TOP_K=6`, `ANCHOR_K=4`, BM25 + anchor selection, no embeddings, no reranker, no query expansion,
baseline `pipeline.SYSTEM` prompt, both experiment flags off by default, `gemma-4-31B-it` on
SambaNova, pinned judge `gpt-4.1-mini-2025-04-14` for grading.

Only **D-05 (EXP-001)** has been adopted since the first working system. Everything after it was
measured and rejected, or measured and left pending. **[evidence]** 17 offline tests pass with all
flags unset and prompts verified byte-identical to the dev-002 baseline.

**Accurate until the EXP-019 promotion.** D-13…D-17 record experiments that changed *what we knew*
while the service still ran this configuration. **D-18 supersedes this entry**: EXP-010, EXP-012 and
EXP-019 are now in `policybook/` and `scripts/reproduce.sh` serves them.

---

## D-13 — EXP-010: corpus-derived query expansion — **ADOPTED (promoted in D-18)**

**Decision.** Weighted BM25 with corpus-derived expansion terms at α=0.35 (originals 1.0). Signals:
morphology classes, number-word ↔ digit normalisation, facet intent vocabulary. No LLM call, no new
dependency, no question ids or gold labels used.

**Why α=0.35.** **[decision]** Selection rule fixed *before* looking at correctness: highest recall
among the α values that lose **no** gold, ties broken by least churn. **[evidence]** α 0.15/0.25/
0.35/0.50 = 0.9412/0.9496/0.9580/0.9580 recall, all lossless; α 0.75 also reaches 0.9580 but **loses
one gold passage**. 0.35 is the first α on the plateau.

**Result.** **[evidence]** retrieval recall **0.9160 → 0.9580**, matching EXP-007's cross-encoder with
no dependency, and preserving 8/8 generation golds where EXP-007 preserved 7/8. End-to-end
correctness **0.8235 → 0.8403**.

**The finding that mattered more than the number.** **[evidence]** all four regressions kept their
gold passage in context; on `REG_089` the gold moved *up* and the model still refused.
**[interpretation]** retrieval ceased to be the binding constraint here.

**Superseded note.** `LANDSCAPE.md` lists "query transformation / rewriting" as dropped. That
rejection was of *LLM-based* rewriting (HyDE, multi-query) on cost grounds. EXP-010 is deterministic
and adds zero calls; it is not the technique that was rejected.

---

## D-14 — EXP-011 / EXP-012: prompt work — **EXP-012 ADOPTED (promoted in D-18); prompt work STOPPED**

**EXP-011 (evidence-aware prompt): REJECTED.** **[evidence]** correctness **0.7899**, the worst arm
measured. Its value was the decomposition: exposing `AS_OF` collapsed the temporal slice
**1.0000 → 0.6842** (converting D-04 from hypothesis to measurement); the anti-refusal rule produced
*12 more* answerable refusals; the explicit-arithmetic rule fixed **0 of 4** numerical failures and
broke 2; the content-grounding rules helped (citation support 0.9574).

**EXP-012 (ablated prompt): carried forward.** **[evidence]** every ablation target met — over-refusal
12→3, temporal recovered to 0.9474, 4 of 8 generation failures fixed, citation support **0.9695**, the
best measured. **And net correctness moved +0.0084 — exactly the judge-noise floor — while rewriting
115 of 146 answers.**

**Why prompt work stopped.** **[interpretation]** the noise floor is ±0.0084 and the best arm gained
exactly that. Both directions of the arithmetic instruction are now measured (include: fixes 0/4,
breaks 2; exclude: fixes 1, breaks 5). The optimistic upper bound on remaining prompt options was
≈0.876, still under the bar. Continuing would have been fitting the judge.

**One judgement call, recorded.** The production conflict rule was kept during the ablation: it is on
neither the keep nor the remove list, it is part of the baseline prompt, and it is the sole protection
for the contradiction slice where one miss scores 0.875 and fails the bar.

---

## D-15 — EXP-013: `gpt-oss-120b` — **INELIGIBLE under MODELS.md; reference only**

**Decision.** Benchmark all seven models the account exposes on a deterministic 20-question screen,
then run the authoritative 146 on the best two. Retrieval frozen (context hash asserted); prompt
*imported* from `scratch/exp012_service.py` rather than retyped.

**Result.** **[evidence]** `gpt-oss-120b` correctness **0.8908** (replicated at **0.8992** in
EXP-014), coverage 0.9832, and the numerical class **16/26 → 22/26** — **with no arithmetic
instruction in the prompt**. Cheapest arm measured. Regulatory moved 57 → 55: the trade was not free.

**Method note worth keeping.** **[evidence]** `Meta-Llama-3.3-70B` scored 0.8571 on the 20-question
screen and **0.7395** on the full 146. A hard-skewed 20 ranks arms; it does not measure them.

**⚠ RESOLVED — AGAINST this model. [constraint]** `MODELS.md` (obtained 23 September 2026) states:
*"open-weight models up to approximately 35B parameters."* `gpt-oss-120b` is **117B total**, so it is
**INELIGIBLE** and EXP-013/014/016 are reference measurements only, never submission candidates.
`LANDSCAPE.md` flagged exactly this risk before the experiment ran and was right. The series
continued to EXP-017…EXP-019 to find an eligible model; `qwen-3.8-27b` (27B) qualifies.

---

## D-16 — EXP-014: the latency bottleneck is provider capacity — **diagnosis, no change adopted**

**Question.** `GEN_RATE_LIMIT_RPM=55` throttles us. Does raising it fix p95?

**Answer.** **[evidence]** No. Across a **5.5× range** of configured rate (55→300 RPM), successful
throughput never left **39.5–62.7 calls/min** and wall time stayed near 124 s. Raising the limit
converts our limiter wait into the provider's 429 backoff, then into dropped questions (12 lost at
rpm 150, 24 at rpm 300). Intrinsic generation p95 stayed **2.2–2.6 s** throughout.

**Arithmetic.** **[evidence]** the bar needs ~480 requests/min; the account delivered ~62 — about
7.7× short. A client limiter can withhold load; it cannot create capacity.

**This confirms, with measurement, the hypothesis recorded in the original "Deliberate non-goals"
section** that p95 was dominated by a supplier cap. It also **corrects** a related belief: the same
instrumentation showed `gemma-4-31B-it` logged **0.0 s of limiter wait and zero 429s** with generation
p50 **29.6 s** — gemma is *intrinsically* slow on that provider, a different cause for a similar p95.

**Integrity note.** **[evidence]** rpm=300 showed an e2e p95 of 12.73 s, which is **survivorship bias**
— computed over 122 survivors after 24 questions were dropped. All published p95 figures in this
repository are computed over **all questions asked**, failures carried at observed wall time.

---

## D-17 — EXP-016: Cerebras — **provider validated; model ineligible, superseded by D-18**

**Decision.** Change the inference provider only. Same model identifier (`gpt-oss-120b`, verified via
`GET /v1/models`), same EXP-010 retrieval (context hash `58b6244f379fbb58a4fa2af9` asserted before
both runs), same EXP-012 prompt (imported, byte-identical), same validators, same grader, concurrency
12, `GEN_RATE_LIMIT_RPM=900`.

**Why 900, and why no rate sweep.** **[decision]** documented dashboard limits were supplied (uncached
TPM 1,000,000 / total TPM 3,000,000 / RPM 1,000). 900 is below the documented cap, above the 129 calls
this workload issues, and deliberately non-zero so `max_attempts` stays 6 (`rpm=0` silently halves the
retry budget — `llm.py:80`). EXP-014 had already burned ten full runs rediscovering a documented
number; that is now a standing rule.

**Result.** **[evidence]** **all 13 published bars pass on the 146-question development evaluation.**
Correctness 0.8908, coverage 0.9832, contradiction 1.0000, temporal 0.8947, citation verbatim 1.0000,
citation support 0.9139, OOC refusal 1.0000, fabricated 0, role violations 0, role-blocked refusal
0.9524, input 938.4 / output 232.9 tokens, **p95 1.61 s**, 0 errors, 0 judge errors.

**Why the −0.0084 correctness delta vs EXP-014 is not a provider effect.** **[interpretation]** it is
one question and exactly the noise floor; the weights are identical; the drift is **+3/−4 scattered
across seven different questions** rather than concentrated in a class; and token counts match within
one token. For comparison, the *same* model on the *same* provider drifted five questions between
EXP-013 and EXP-014.

**Latency, stated precisely.** **[evidence]** end-to-end p95 **55.78 s → 1.61 s**. Most of that is the
removal of client-side queueing, not faster generation: intrinsic generation p95 was 2.57 s on
SambaNova and 1.60 s on Cerebras. Describing this as "34× faster generation" would be wrong.

**Cost.** **[evidence]** ~**$0.000503/question** = 938.4 × $0.35/M + 232.9 × $0.75/M at supplied
dashboard pricing. **This is model token cost on this benchmark only.** It excludes retries, hosting,
compute, monitoring, volume pricing and real traffic profile, none of which this repository measures.

**Status: NOT ADOPTED — model ineligible.** **[constraint]** `gpt-oss-120b` is 117B total against
`MODELS.md`'s ~35B open-weight limit. Retained as the measurement that proved provider capacity, not
the model, was the latency bottleneck. Superseded as a candidate by D-18.

---

## Deliberate non-goals

Things not built, with the reason:

- **Embeddings / vector store / hybrid retrieval.** **[evidence]** the failure mode is intra-document
  dilution with the correct document already ranked first — not vocabulary mismatch. Dense retrieval
  does not target the observed problem.
- **Re-chunking the corpus.** **[constraint]** the shipped passage is the citable unit; splitting the
  composite `Passage A/Passage B` blocks would damage the contradiction questions specifically.
- **A second LLM call** (verifier, reranker-as-judge, query rewriter). Every intervention stayed
  single-call to keep cost and latency attributable, and because the latency bar is already failing.
- **Latency optimisation.** **[evidence]** p95 is dominated by a ~60 req/min supplier cap on a model
  the vendor documents as preview-only. That is a commercial decision, not an engineering one.
  **Confirmed by measurement in EXP-014 (D-16)** and acted on in EXP-016 (D-17) by changing provider
  rather than code.
- **Tuning against the held-out split.** **[constraint]** prohibited by the challenge rules.
- **Fine-tuning.** Out of scope for a budget-class submission.

## Open risks

Updated after EXP-016. Items 1–5 were recorded at `dev-002`; their current state is noted.

1. **Bars on the served configuration.** **[evidence]** correctness **0.8235** against 0.88 and p95
   **49.7 s** against 10.8 s. *Unchanged — `policybook/` still runs the baseline.* EXP-016 clears both
   on the development set but is not wired in (D-17, README → Promotion plan).
2. **The refusal-reason heuristic can report "not permitted" for a permitted question** (D-02,
   `NUM_040`). *Unchanged and unfixed.* EXP-009 quantified the exposure — **12 answerable dev
   questions sit one model-miss from a false access denial** — and its replacement rule moved
   correctness by **exactly 0.0000** while costing a true role block, so it was rejected.
   **Both directions of the same defect are now measured.** The score ratio also decides the pre-LLM
   block, and its deterministic coverage of role-blocked questions is **17/21 = 0.8095** under EXP-010
   (18/21 at the baseline) — **below the 0.87 bar on its own**. The remainder depends on the model
   returning `not_found`. Measured role-blocked refusal stays **0.9524** and role violations **0**;
   the guarantee is weaker than the headline number suggests. See D-02, Known weakness 2.
3. **Freshness is untested.** **[evidence]** `supersedes` is empty for all 34 documents and the update
   pack is held back. *Unchanged.* `scripts/reproduce.sh` accepts `CORPUS_DIR` and rebuilds the index
   at every start as the freshness contract requires, but the restart-with-revised-corpus path has
   never been exercised against a real revised corpus.
4. **Semantic role leakage is undetectable by our deterministic check.** **[hypothesis]** *Unchanged.*
   The 12-token lexical guard is the grader's own test and shows **0 violations everywhere measured**,
   but a correct paraphrase carrying restricted substance without lexical overlap would pass it. The
   reviewers run a separate semantic review we cannot replicate.
5. **The generation model is vendor-documented as not for production use.** **[evidence]** *Unchanged
   for the served configuration.*

New since EXP-016:

6. **⚠ Model eligibility is unresolved and is a submission blocker.** **[constraint]** `MODELS.md` is
   absent from this repository; `README.md` records a "~35B limit"; `gpt-oss-120b` is 117B total
   parameters. **EXP-013/014/016 must not be presented as qualifying until the rule is available.**
   (D-15.)
7. **Held-out quality is unmeasured and cannot be measured locally.** **[constraint]** gold is
   withheld and `grader.py` refuses to score it. Deterministic execution properties only: 272/272
   completed, p95 0.988 s, verbatim 1.0000, 0 role violations, 0 unknown doc/section citations, 0
   answered-without-citations, schema 272/272.
8. **The correctness margin on the best configuration is thin.** **[evidence]** EXP-016 0.8908 vs a
   0.88 bar = **+0.0108**, about one question, against a **±0.0084** noise floor. A pass, not a
   comfortable one.
9. **`NUM_010` date arithmetic is wrong on every model, prompt and provider tested.** **[evidence]**
10. **Five answerable questions are retrieval-unreachable at TOP_K=6** — `NUM_107` (visible rank 34),
    `REG_086`, `REG_167`, `REG_172`, `internal-009`. **[evidence]** No model can recover them with
    retrieval frozen.
11. **Sustained load and long-term provider reliability are untested.** **[open]** Every measurement is
    a batch finishing in 7–13 s. The 1,015 and 1,121 calls/min figures are **burst rates over those
    windows, not sustained throughput**. No failover testing.
12. **Production-scale cost is unknown.** **[open]** $0.000503/question is model tokens at list price
    on this benchmark only.

---

## D-18 — EXP-019 promoted: `qwen-3.8-27b` on Cerebras with `reasoning_effort="low"` — **ADOPTED**

**Decision.** The served configuration, and the submitted one. Four changes to `policybook/`:
EXP-010 query expansion (α=0.35) in `corpus.score_all`, the EXP-012 prompt in `pipeline`,
`reasoning_effort` on the `plain` request profile in `llm.py`, and Cerebras/`qwen-3.8-27b`
configuration. No change to `TOP_K`, `ANCHOR_K`, `BLOCK_RATIO`, `SOFT_RATIO`, RBAC, temporal
filtering, citation construction or retry/rate-limit behaviour.

**Why this model.** **[constraint]** `MODELS.md` allows *"open-weight models up to approximately 35B
parameters."* `qwen-3.8-27b` is 27B — eligible, unlike `gpt-oss-120b` (117B).

**Why `reasoning_effort="low"`.** **[evidence: EXP-017, EXP-018, EXP-019]** Qwen emits chain-of-thought
into completion tokens. Unconstrained it spent the entire 2,000-token budget reasoning and emitted
**zero visible content** on 13 calls — the JSON was never started, not truncated. 12 answerable dev
questions were lost to that. A 15-question diagnostic measured three controls: baseline 2/15 parsed,
a strict prompt line 9/15, native `json_schema` 11/15. `json_schema` was **rejected** — it costs
~162 input tokens/call and pushed input to 1141/question against the ≤1005 bar, while correctness
moved only +0.0084 and temporal fell to 0.7368. `reasoning_effort` costs **zero** input tokens.
`low` was chosen over `none` deliberately: it constrains reasoning (mean 262.9, max 1566, **0 ceiling
hits**) rather than eliminating it, the minimal perturbation that fixes the mechanism.

**Result — authoritative run `exp019-confirm`, produced by `scripts/reproduce.sh dev`.** **[evidence]**
correctness **0.9076**, coverage 0.9832, contradiction 1.0000, temporal 0.9474, citation verbatim
1.0000, citation support 0.8895, OOC refusal 1.0000, fabricated 0, role violations 0, role-blocked
refusal 0.9524, input **987.2**/question, output **325.6**/question, p95 **1.062 s**, 0 errors,
0 × 429, 0 retries. **All published bars pass on the development split.**

**Equivalence to the experiment.** **[evidence]** Verified before the run: the 146 selected-context
map hashes to `58b6244f379fbb58a4fa2af9` and the prompt to `e35f0e6a4496d615`, and production and
the experiment harness build **byte-identical prompts on all 146 questions**. Verified after:
`exp019-confirm`'s answer set is **byte-identical** to `exp019-full` (hash `7383a636adac4496248fec1c`).
Two correctness verdicts and three citation-support verdicts nevertheless differed — a third direct
measurement of the ±0.0084 judge floor.

**What this does NOT establish.** **[constraint]** The published bars are *"Measured on the held-out
split"* (`problems/OP-05-ask-the-policy-book.md`). Held-out gold is withheld and `grader.py` refuses
to score it, so **no held-out quality figure is claimed**. `CALIBRATION.md` records the challenge's
own reference losing **0.0448** correctness and **0.0784** temporal between dev and held-out; this
submission's dev margin is **+0.0276**. Held-out is a genuine risk, not a formality.

**What would reverse it.** An eligible model that clears the bars with more margin, or a held-out
result that does not reproduce the development measurement.
