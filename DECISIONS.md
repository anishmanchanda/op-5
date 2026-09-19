# DECISIONS — Ask the Policy Book (OP-05)

Chronological record of the consequential engineering decisions, what they rest on, and what would
reverse them. Every claim is tagged:

- **[evidence]** — measured in this repository; the run is named and the artifact is in `results/raw/`.
- **[hypothesis]** — believed but not measured here. Treat as a working assumption.
- **[constraint]** — forced by the challenge specification or the grader; not a free choice.

Measurements come from the authoritative run **`dev-002`** unless stated. `±0.0084` is the measured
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
**1.000**.

**Known weakness.** **[evidence: NUM_040, EXP-004 analysis]** the refusal *reason* is chosen from a
BM25 score ratio and does not know whether the model actually saw sufficient evidence. On NUM_040 it
reported "not permitted" for a question the requester *was* permitted to ask. The status was wrong,
not just unhelpful. Unfixed.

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

**Result.** **[evidence]** temporal slice **19/19**.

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

## D-12 — Current production baseline

`TOP_K=6`, `ANCHOR_K=4`, BM25 + anchor selection, no embeddings, no reranker, both experiment flags
off by default, `gemma-4-31B-it` on SambaNova, pinned judge `gpt-4.1-mini-2025-04-14` for grading.

Only **D-05 (EXP-001)** has been adopted since the first working system. Everything after it was
measured and rejected, or measured and left pending. **[evidence]** 17 offline tests pass with all
flags unset and prompts verified byte-identical to the dev-002 baseline.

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
- **Latency optimisation.** **[evidence]** p95 is dominated by a 60 req/min supplier cap on a model
  the vendor documents as preview-only. That is a commercial decision, not an engineering one.
- **Tuning against the held-out split.** **[constraint]** prohibited by the challenge rules.
- **Fine-tuning.** Out of scope for a budget-class submission.

## Open risks

1. **[evidence]** correctness 0.8235 against a 0.88 bar, and **[evidence]** p95 49.7s against 10.8s.
2. **[evidence]** the refusal-reason heuristic can report "not permitted" for a permitted question
   (D-02).
3. **[hypothesis]** freshness is untested — `supersedes` is unused in this corpus and the update pack
   is held back.
4. **[hypothesis]** semantic role leakage is undetectable by our deterministic check.
5. **[evidence]** the generation model is vendor-documented as not for production use.
