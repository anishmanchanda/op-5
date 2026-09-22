# Experiment log — OP-05 Ask the Policy Book

Dated record of what was run, what it measured, and what was rejected. All numbers are copied from
the raw artifacts in `results/raw/` and are not rounded or restated. Where a measurement is
unavailable it says so rather than showing a zero.

Generation model throughout: `gemma-4-31B-it` (SambaNova, budget class, 31B). Judge: the pinned
`gpt-4.1-mini-2025-04-14` via OpenAI, as required by MODELS.md. Question input SHA-256 for every dev
run below: `c415eee5664b4488…` (`vendor/OP-05/questions_dev.jsonl`, unmodified).

---

## EXP-001 — Anchor-document context selection (ACCEPTED)

**Date:** 2026-09-17 · **Artifacts:** `results/raw/retrieval_bm25_dev.jsonl`

**Hypothesis.** Retrieval misses are intra-document dilution, not vocabulary mismatch.

**Evidence.** On all ten baseline dev misses, BM25 already ranked the correct *document* first
(document recall@1 = 0.992) while the gold *passage* sat at rank 6–33 inside it.

**Intervention.** Fill up to `ANCHOR_K=4` of the `TOP_K=6` context slots from the top-scoring
document before the rest of the global ranking.

**Result.** Gold passage in shipped context 0.908 → **0.916**, mean context 2,620 chars (~655
tokens) — no token cost. Accepted; this is part of the frozen baseline.

---

## EXP-002 — Metadata-enhanced BM25 (REJECTED, offline only)

**Date:** 2026-09-19 · **Artifacts:** `scratch/retrieval_experiment_results.json`

**Hypothesis.** Deterministic structural metadata already present in the 391 shipped passages
(regulation identifiers, amendment/version markers) would lift the gold passage into the top 6 for
the 9 known retrieval failures.

**Method.** Offline, no LLM calls. Variants layered on the frozen baseline index.

| Variant | recall@1 | recall@3 | recall@6 | MRR | of 9 misses recovered |
|---|---|---|---|---|---|
| baseline (frozen) | 0.647 | 0.857 | 0.908 | 0.764 | — |
| A. baseline reproduction (sanity) | 0.647 | 0.857 | 0.908 | 0.764 | 0/9 |
| C. + regulation/section refs | 0.664 | 0.857 | 0.908 | 0.773 | 0/9 |
| D. + amendment/version signals | 0.664 | 0.857 | 0.908 | 0.773 | 0/9 |
| F. + both | 0.664 | 0.866 | 0.908 | 0.774 | 0/9 |

**What went wrong first.** My initial harness reported variant F recovering 4/9. That was a bug in
the harness, not a result: the "text only" arm indexed `doc_id` instead of `doc_title`, so it never
reproduced the baseline. Production already indexes `doc.title + text` (`policybook/corpus.py:92`),
which also makes "add the document title" a non-experiment. After the fix, arm A reproduces the
baseline exactly and the apparent gain disappears.

**Result.** recall@6 does not move at all. Three cases get *worse* (`NUM_107` 33→35, `REG_154` 7→8,
under variants C/F). **Rejected** — never implemented in production code.

---

## EXP-003 — Temporal version annotation (REJECTED — implemented, measured, OFF BY DEFAULT)

**Date:** 2026-09-19 · **Baseline arm:** `dev-002` (started 2026-09-17T19:51:51Z) ·
**Experiment arm:** `dev-003` (started 2026-09-18T20:07:14Z)
**Artifacts:** `results/raw/dev-002.{answers,responses,summary,grade}.*`,
`results/raw/dev-003.{answers,responses,summary,grade}.*` — all preserved.

### Hypothesis

Two dev failures (`REG_137`, `REG_156`) cited a passage describing a 2025 amendment as current for a
question asked `as_of 2020-01-01`. If the model were told, deterministically, which part of a
composite passage takes effect later, it would answer from the version in force on the question date.

### Why we tested it

The corpus encodes version history *inside* passage prose, never in document metadata
(`supersedes` is empty for all 34 documents). Document-level `in_force()` filtering is therefore too
coarse to see a version boundary that lives mid-passage. An earlier offline probe showed that crude
whole-passage exclusion by date would fix 1 question and break 8 — all in the protected
contradiction/temporal slices — so exclusion was ruled out and annotation tested instead.

### Baseline configuration (frozen, unchanged by this experiment)

BM25 retrieval · anchor-document selection (`ANCHOR_K=4`) · `TOP_K=6` · no embeddings · no reranker ·
shipped 391 passages, no re-chunking · citation = whole shipped passage · `gemma-4-31B-it`.

### Exact intervention

New isolated module `policybook/temporal.py` plus three lines in `policybook/pipeline.py`
(import, `as_of` parameter on `build_messages`, append note to the evidence block). When a retrieved
passage contains a keyword-anchored `w.e.f.` date later than the request's `as_of`, **and** a
boundary marker whose orientation is unambiguous, one line is appended to the model-facing evidence:

> `[Version note: The first part of this passage states the rule as amended with effect from
> 2025-11-25, which is after the question date 2020-01-01. The other part states the rule in force
> on 2020-01-01.]`

Orientation is encoded per marker, because it differs by format: `[Prior to this amendment…]:` puts
the newer text *before* the marker, while `[Substituted … w.e.f. X]:` and `Passage B:` put it
*after*. The annotation is silent on any ambiguity (no `as_of`, chained amendments, unrecognised
marker, or a date already in force). `passages.jsonl` is untouched; no passage is split, re-chunked,
filtered out, or given one blanket effective date; the citation quote remains the unmodified passage.

### Offline blast radius

44 of 146 dev questions receive at least one annotation (55 annotations total), including 10 in the
protected contradiction/temporal slices.

### Tests

15 passing at the time of the A/B (16 after adding the default-off assertion), including one test
pinning the marker-orientation trap and one asserting the citation quote stays byte-identical.

### A/B results (full 146-question dev set, pinned judge, 0 judge errors in both arms)

| Metric | dev-002 baseline | dev-003 experiment | Δ |
|---|---|---|---|
| Pooled answer correctness | 0.8235 | 0.8235 | 0.0000 |
| Temporal slice (n=19) | 1.0 | 1.0 | 0.0 |
| Contradiction slice (n=8) | 1.0 | 1.0 | 0.0 |
| Coverage (answered/answerable) | 0.9244 | 0.9244 | 0.0000 |
| Citation verbatim rate | 1.0 | 1.0 | 0.0000 |
| Citation support rate | 0.9337 | 0.9064 | −0.0273 |
| Out-of-corpus refusal | 1.0 | 1.0 | 0.0 |
| Fabricated citations | 0 | 0 | 0 |
| Role-blocked refusal | 1.0 | 1.0 | 0.0 |
| Role violations (deterministic) | 0 | 0 | 0 |
| Schema valid rate | 1.0 | 1.0 | 0.0 |
| Input tokens / question (mean) | 917.7 | 941.7 | +24.0 |
| Output tokens / question (mean) | 73.7 | 72.8 | −0.9 |
| Cost / question (USD, list price) | 0.00043349 | 0.00044162 | +0.00000813 |
| Latency p50 | 3,646.2 ms | 2,547.2 ms | −1,099.0 ms |
| Latency p95 | 49,698.6 ms | 55,011.4 ms | +5,312.8 ms |
| Judge calls / errors | 282 / 0 | 287 / 0 | — |

Latency in both arms is dominated by the 55 req/min client-side rate limiter (SambaNova caps
`gemma-4-31B-it` at 60 RPM on the Developer Tier), not by the annotation. Both arms are far above the
10.8 s reference bar; this is an unresolved infrastructure constraint tracked separately.

### Determinism control

0 of 102 **unannotated** questions changed by a single byte between arms (temperature 0 is fully
deterministic for this model), while 24 of 44 **annotated** questions did. Every text change is
therefore causally attributable to the intervention, and any verdict change on an unannotated
question is judge nondeterminism.

### REG_137 — annotation worked, answer still wrong

The intervention did what it was designed to do: the baseline answer ended "…per Regulation 13(e) as
amended effective 25-11-2025"; the experiment answer omits the 2025 amendment entirely. But the
rewritten answer then dropped a clause gold requires — "(ii) apply for grant of in-principle approval
… within 3 months". Verdict `INCORRECT` in both arms. One failure mode was traded for another.

### REG_156 — never annotated

Its boundary marker is `[Prior to this amendment, all investors … counted toward the 1,000 cap.]`
with no trailing colon, so the conservative rule declined to annotate rather than guess. Unchanged,
`INCORRECT` in both arms.

Separately noted: the corpus contradicts itself here. Passage `#s85569` states the accredited-investor
exclusion began w.e.f. 19-11-2025, while undated `#s96266` states the same exclusion with no date, and
the gold answer treats it as true at `as_of 2020-01-01`. Landing on gold for this question would be
luck, not reasoning.

### Citation-support regression, split by cause

| Group | dev-002 | dev-003 | n |
|---|---|---|---|
| Citations on annotated questions | 0.8889 | 0.8475 | 54 → 59 |
| Citations on unannotated questions | 0.9554 | 0.9375 | 112 → 112 |

The unannotated group moved on byte-identical inputs, so ~1.8 pp of the 2.7 pp pooled drop is judge
nondeterminism. The annotated group fell further and cited more passages (54 → 59), so a smaller real
effect remains: the annotation nudges the model to cite extra passages that support the answer less.

### Judge-noise cases (answer text byte-identical, verdict changed)

- `REG_007` — correctness True → False. Unannotated, identical text. Noise, not a regression.
- `NUM_009`, `CON_030` — citation support lost. Unannotated, identical text. Noise.

### Genuine, causally-attributable changes

- `REG_197` — correctness False → True. Annotated, text changed. A real improvement, but unrelated to
  temporal reasoning (the baseline failure was a dropped "SEBI-registered" qualifier).
- `NUM_113`, `REG_183` — citation support lost. Both annotated, text changed. Real regressions.

### Decision — REJECT, OFF BY DEFAULT

Against the stated success criterion ("improves the targeted temporal failures without causing
regressions"): **0 of 2 targets improved, pooled correctness unchanged, citation support down.** The
protected slices survived, but there is no gain to bank. Not a production improvement.

The implementation and its tests are retained as evidence of a measured negative result. Default is
off; production behaviour is byte-identical to the frozen `dev-002` baseline — verified by
confirming 0 annotations are emitted across all 146 dev questions with the flag unset, the annotation
being the only differing code path.

### Revert / disable mechanism

- **Already in effect (default):** `TEMPORAL_ANNOTATION` unset, or any value other than `1`.
  `policybook/temporal.py:annotate()` returns `None` and `build_messages` appends nothing.
- **To reproduce dev-003:** run with `TEMPORAL_ANNOTATION=1`.
- **To remove entirely:** delete `policybook/temporal.py`; drop three lines from
  `policybook/pipeline.py` (the `from . import temporal` import, the `note = temporal.annotate(...)`
  block in `build_messages` plus its `as_of` parameter, and the `as_of` argument at its call site);
  delete the three temporal tests from `tests/test_pipeline.py`.

### What this points at next (not started, awaiting approval)

`REG_137` suggests the residual failures are answer *completeness*, not temporal metadata: the right
evidence was present, version selection was steered correctly, and the answer still lost a required
clause.

---

## EXP-004 — Generation-completeness prompt (REJECTED — implemented, measured, OFF BY DEFAULT)

**Date:** 2026-09-19 · **Arm A:** `dev-004a` · **Arm B:** `dev-004b`
**Artifacts:** `results/raw/dev-004a.*`, `results/raw/dev-004b.*`, plus a discarded contaminated run
preserved as `results/raw/dev-004a-INVALID-timeouts.*` (see Experimental controls).

### 1. Hypothesis

Can a generation-prompt change improve answer completeness/correctness when the required evidence is
already present in the supplied context, without increasing hallucinations, unsupported citations,
refusals, or other regressions?

Motivated by the 21-case failure analysis: `REG_197` dropped "registered with the Board" although
that qualifier sat in the passage the model itself cited, and `REG_137` omitted a material clause
even after EXP-003 correctly steered version selection.

### 2. Baseline configuration

BM25 · anchor selection (`ANCHOR_K=4`) · `TOP_K=6` · no embeddings · no reranker · 391 shipped
passages, no re-chunking · citation = whole shipped passage · `gemma-4-31B-it` · temperature 0 ·
`TEMPORAL_ANNOTATION` unset · judge = pinned `gpt-4.1-mini-2025-04-14`.

### 3. Exact intervention

One added constant `SYSTEM_COMPLETENESS` in `policybook/pipeline.py` and a two-line selector
`system_prompt()`, gated by `GENERATION_COMPLETENESS_PROMPT=1`, default off. Identical to `SYSTEM`
except the completeness rule, which instructs the model to identify what the question asks, check the
passages for material conditions/exceptions/thresholds/qualifiers/scope limits attached to that
point, include those needed for correctness, not drop one for brevity, not add unstated requirements,
and not pad with material the question did not ask about. Evidence-ID protocol, refusal wording, RBAC
and citation construction unchanged. No second call, no verifier, no post-processing.

### 4. Experimental controls

Same 146 dev questions (input SHA-256 `c415eee5664b4488…`), same model, same retrieval, same
concurrency 12, arms run sequentially against the provider.

**Arm A is a verified control:** all 146 answers came back **byte-identical to dev-002**, confirming
the flag-off path reproduces the frozen baseline exactly and that generation is deterministic at
temperature 0.

**Contaminated run, discarded and retained:** the first arm A attempt produced only 122/146 rows (24
client-side `ReadTimeout`s). Cause: two service processes were alive at once, splitting the 55 req/min
client rate-limit budget, so queue waits exceeded the runner's 180 s timeout. Re-run with a single
service: 146/146, zero errors. The bad run is kept as `dev-004a-INVALID-timeouts.*` and excluded from
all metrics.

**Smoke gate note:** the standard `reproduce.sh dev` path refused to start arm A because the 10-question
gate failed its **latency** check (p95 33,323.8 ms vs the 10,800 ms bar) while passing all content
checks 10/10. Latency is an out-of-scope known constraint for this experiment, so the runner and
grader were invoked directly instead. The gate itself was not modified.

### 5. Commands / config

```
# arm A
GENERATION_COMPLETENESS_PROMPT unset, TEMPORAL_ANNOTATION unset
uvicorn policybook.service:app --port 8080
python scripts/run_questions.py --questions vendor/OP-05/questions_dev.jsonl --run-id dev-004a --concurrency 12
# arm B
GENERATION_COMPLETENESS_PROMPT=1
uvicorn policybook.service:app --port 8081
python scripts/run_questions.py --questions vendor/OP-05/questions_dev.jsonl --run-id dev-004b --url http://127.0.0.1:8081 --concurrency 12
# both graded with the pinned judge
LLM_BASE_URL=$JUDGE_BASE_URL LLM_API_KEY=$JUDGE_API_KEY python vendor/OP-05/grader.py \
  --pred results/raw/dev-004{a,b}.answers.jsonl --gold vendor/OP-05/questions_dev.jsonl \
  --corpus vendor/OP-05/corpus/manifest.jsonl --judge-model gpt-4.1-mini-2025-04-14
```

### 6. A/B metrics (146-question dev set, primary measurement)

| Metric | dev-002 | Arm A | Arm B | B − A |
|---|---|---|---|---|
| Answer correctness | 0.8235 | 0.8151 | 0.7899 | **−0.0252** |
| Coverage | 0.9244 | 0.9244 | 0.9076 | **−0.0168** |
| Contradiction slice (n=8) | 1.0 | 1.0 | 1.0 | 0.0000 |
| Temporal slice (n=19) | 1.0 | 1.0 | 0.9474 | **−0.0526** |
| Citation verbatim | 1.0 | 1.0 | 1.0 | 0.0000 |
| Citation support | 0.9337 | 0.9277 | 0.9375 | +0.0098 |
| OOC refusal | 1.0 | 1.0 | 1.0 | 0.0000 |
| Fabricated citations | 0 | 0 | 0 | 0 |
| Role violations | 0 | 0 | 0 | 0 |
| Role-blocked refusal | 1.0 | 1.0 | 1.0 | 0.0000 |
| Schema valid | 1.0 | 1.0 | 1.0 | 0.0000 |
| Mean input tokens | 917.7 | 917.7 | 995.8 | +78.1 |
| Mean output tokens | 73.7 | 73.7 | 79.5 | +5.8 |
| Cost / question (USD) | 0.00043349 | 0.00043349 | 0.00046979 | +0.0000363 |
| p95 latency | 49,698.6 ms | 56,065.7 ms | 45,909.5 ms | −10,156.2 ms |
| Judge calls / errors | 282 / 0 | 282 / 0 | 274 / 0 | — |

Latency in all arms is dominated by the client rate limiter, not the prompt; the difference is
scheduling noise and is not attributable to the intervention.

**A→B output changes: 97 / 146.** Verdict flips: 4 A-fail→B-pass, 7 A-pass→B-fail, **0 with
identical text** (every flip had genuinely changed output, so none is pure judge noise).

### 7. Known-failure subset (the 21 prior correctness failures)

Arm A failed 21/21 (reproducing the baseline). Arm B failed **18/21** — three recovered:

| Case | Outcome | Verified against evidence? |
|---|---|---|
| `REG_197` | FIXED | Yes — B adds "must be registered with the Board", which is stated verbatim in the cited passage `#s62481` |
| `NUM_108` | FIXED | Yes — B adds the mandatory-transition trigger clause gold requires |
| `NUM_132` | FIXED | Yes — B computes "10 crore * 0.05 = 50 lakh shares"; baseline's 10× error (50,000,000) is corrected |
| other 18 | still fail | retrieval limitations (`REG_177`, `REG_112`, `REG_086`, `REG_167`, `NUM_010`, `NUM_107`, `NUM_098`, `NUM_124`, `NUM_040` — text unchanged, evidence absent), plus `REG_137`, `REG_156`, `REG_172`, `REG_180`, `REG_154`, `REG_173`, `REG_023`, `NUM_009`, `NUM_114` |

This is a real but partial improvement **on the known subset only**, and it does not carry to the
full dev set — see the decision below.

### 8. Regressions (all 7 had changed output; none is judge noise)

| Case | Classification | Detail |
|---|---|---|
| `NUM_039` | **generation regression, most serious** | answered → `not_permitted`. A false access-denial on an answerable question: tells the user they lack permission when they do not. |
| `NUM_068` | generation regression (coverage) | answered → `not_in_corpus`; baseline had correctly derived Bucket B4 / 40% of Adjusted PAT |
| `TMP_008` | generation regression | the single temporal-slice loss (19 → 18), breaking a protected slice |
| `REG_176`, `REG_186`, `NUM_119`, `NUM_101` | generation regressions | correctness lost with rewritten output |

The two status changes are the coverage drop. The pattern is over-caution: pressing for material
completeness makes the model refuse when it cannot satisfy every condition it now looks for.

### 9. Judge-noise observations

Arm A scored **0.8151 on answers byte-identical to dev-002's 0.8235** — 0.0084 (≈1.2 questions) of
pure judge nondeterminism on identical input, with the pinned judge and 0 judge errors in both runs.
The B−A correctness delta of −0.0252 (≈3.7 questions) is about three times that noise floor, so the
degradation is larger than noise, though the noise floor should be kept in mind for any future delta
of similar size.

One flip needs an honesty caveat: `REG_007` counts in the four verdict fixes, but both arms state the
25% threshold correctly and differ only in phrasing of a verbose list. It is better read as judge
leniency on near-equivalent text than as a generation improvement — hence 3 genuine fixes, not 4.

### 10. Decision — REJECT

Correctness fell 0.0252, coverage fell 0.0168, and the protected temporal slice broke (1.00 → 0.9474).
Three genuine fixes were outweighed by seven regressions, one of which produces a false
"not permitted" refusal. Citation support rose slightly (+0.0098) and no safety bar degraded
(verbatim 1.0, fabricated 0, role violations 0, OOC 1.0), but the primary metric moved the wrong way.

Flag-off default retained; production behaviour remains byte-identical to dev-002, verified by arm A.

### 11. Rationale

The hypothesis is partly vindicated and partly refuted. Generation *is* a real failure source: the
prompt recovered three cases where the evidence was present and the baseline dropped a material
qualifier or miscalculated. But instructing a 31B model to hunt for material conditions also makes it
refuse more and rewrite answers that were already right. On this model the completeness gain does not
pay for the collateral damage. Per the acceptance rule — improvement on the 21 known failures but not
on the full dev set is explicitly **not** a production win.

### 12. What should be tested next (not started)

- A narrower variant that adds the completeness rule **without** touching refusal propensity, since
  two of the seven regressions were refusals rather than wrong answers.
- The 9 retrieval-limited cases remain untouched by any generation change and are the largest single
  bucket of the 21; they need a retrieval intervention that EXP-002 did not find.

### Revert / disable mechanism

- **Already in effect (default):** `GENERATION_COMPLETENESS_PROMPT` unset or ≠ `1` →
  `pipeline.system_prompt()` returns the baseline `SYSTEM`.
- **To reproduce arm B:** `GENERATION_COMPLETENESS_PROMPT=1`.
- **To remove entirely:** delete the `SYSTEM_COMPLETENESS` constant and `system_prompt()` from
  `policybook/pipeline.py`, restore `"content": SYSTEM` in `build_messages`, drop the `os` import if
  unused, and delete `test_completeness_prompt_is_off_by_default` from `tests/test_pipeline.py`.

---

## EXP-005 — Retrieval Candidate Depth (MEASUREMENT — no production change)

**Date:** 2026-09-19 · **Artifact:** `results/raw/exp005_retrieval_depth.json` ·
**Script:** `scratch/exp005_depth.py` (throwaway, not in the submission) · **LLM calls: 0**

### Hypothesis

Is the `k=6` cutoff losing gold passages *after* BM25 has already identified the correct anchor
document? I.e. distinguishing "BM25 cannot find the right document" from "BM25 finds it and the
depth cutoff throws the right passage away".

### Motivation

9 of the 21 known correctness failures are retrieval-related, and earlier spot checks suggested the
correct document was usually ranked first with the gold passage buried at rank 6–33 inside it. That
was an observation on a handful of cases, never measured across the split.

### Arms

Retrieval-only, no generation. `select_context()` already accepts `k`, so the arms were measured by
calling production code with `k=6` (A), `k=12` (B), `k=20` (C). `ANCHOR_K` stayed at its production
value of 4 in all arms. Nothing in `policybook/` was modified.

### Methodology

Recall uses the definition already in `scripts/eval_retrieval.py`: a gold passage counts as
retrieved when its `passage_id` appears in what `select_context()` returns — what would actually
reach the model — not its raw BM25 rank. Scope: the 119 dev questions with
`expected_status == "answered"` and a gold citation. Role and `as_of` filtering identical to
production. Official gold labels used as shipped, not redefined.

### Commands / configuration

```
python scratch/exp005_depth.py        # GENERATION_COMPLETENESS_PROMPT and TEMPORAL_ANNOTATION unset
```

### Results

| Depth | Recall | Count |
|---|---|---|
| recall@6 (production) | 0.9160 | 109/119 |
| recall@12 | 0.9748 | 116/119 |
| recall@20 | 0.9916 | 118/119 |

**Anchor-miss vs depth-miss — the central finding:**

| | Count |
|---|---|
| k=6 misses | 10 |
| ANCHOR_MISS (gold not in the selected anchor document) | **0** |
| DEPTH_MISS (gold IS in the anchor document, cut by depth) | **10** |
| k=6 misses recovered at k=12 | 7 |
| k=6 misses recovered at k=20 | 9 |

Every single k=6 miss is a depth problem. The anchor document is correct in 100% of them.

**Gold BM25 rank distribution** (119 ranked, 0 gold passages invisible to role/date filtering):
min 0, median 0, p90 4, max 33.

| Rank | Questions |
|---|---|
| 0 (gold is the top hit) | 77 |
| 1–5 | 31 |
| 6–11 | 7 |
| 12–19 | 2 |
| 20+ | 2 |

Retrieval is already excellent for the bulk of the split; the failure is concentrated in a thin tail.

### Known-9 failure analysis

| Question | Anchor correct? | Gold BM25 rank | Rank within anchor doc | k6 | k12 | k20 | Classification |
|---|---|---|---|---|---|---|---|
| REG_177 | YES | 8 | 8 | No | Yes | Yes | RECOVERED_AT_12 |
| REG_112 | YES | 6 | 6 | No | Yes | Yes | RECOVERED_AT_12 |
| REG_086 | YES | 11 | 11 | No | Yes | Yes | RECOVERED_AT_12 |
| REG_167 | YES | 18 | 18 | No | No | Yes | RECOVERED_AT_20 |
| NUM_010 | YES | 6 | 4 | No | Yes | Yes | RECOVERED_AT_12 |
| NUM_107 | YES | 33 | 24 | No | No | No | STILL_MISSING_AT_20 |
| REG_180 | YES | 7 | 7 | No | Yes | Yes | RECOVERED_AT_12 |
| REG_154 | YES | 7 | 7 | No | Yes | Yes | RECOVERED_AT_12 |
| REG_172 | YES | 11 | 11 | No | Yes | Yes | RECOVERED_AT_12 |

All 9 were verified as genuine retrieval failures, not assumed. 8 of 9 are recoverable by depth
alone; only `NUM_107` remains missing at k=20.

### Token analysis

Estimated by reconstructing the real prompts with `build_messages()` and calibrating against a
measured run rather than a guessed constant: k=6 prompts average 4,215 chars against dev-004a's
measured 917.7 input tokens → 4.593 chars/token.

| Depth | Mean input tokens | Median | p95 | Questions over the 1,005 budget |
|---|---|---|---|---|
| k=6 | 917.7 | 902.9 | 1,270.7 | 22/119 |
| k=12 | 1,619.7 | 1,589.6 | 2,209.5 | **119/119** |
| k=20 | 2,544.6 | 2,547.2 | 3,105.5 | **119/119** |

k=12 is ~61% over the reference input budget and k=20 ~153% over, for every single question. Note
also that the current k=6 configuration already exceeds 1,005 tokens on 22 of 119 questions; the
mean merely happens to sit at the budget line.

### Conclusion

This is **Case 3** of the decision framework. Depth *is* the bottleneck — conclusively, with zero
anchor misses — and the gold passages are recoverable (recall 0.9160 → 0.9748 at k=12, → 0.9916 at
k=20). But naively raising `k` is not viable, because it breaks the input-token budget on 100% of
questions.

Recall headroom is also smaller than the failure count implies: recovering all 10 depth misses
would raise ceiling recall by ~7.6 points, and EXP-004 showed that evidence being present in context
does not guarantee a correct answer.

### Decision — INCONCLUSIVE for production, DEFINITIVE as a diagnosis

No production change. `TOP_K` remains 6. The experiment answers its question — right document,
wrong passage depth, 10/10 — but does not yield a shippable configuration, because every depth that
fixes recall violates the cost bar.

### Recommended follow-up (not started, awaiting approval)

Retrieve deep, then send few: expand the candidate set to k=12–20 and select ~6 passages to actually
pass to the model, keeping the prompt within budget. The selection mechanism is the open question —
a cross-encoder reranker is the direct fit for "right document, buried passage", and EXP-002 already
ruled out lexical metadata as the selector. `NUM_107` (rank 33) would remain out of reach and needs
separate treatment.

---

## EXP-006 — Deep Retrieval + Reranking (REJECTED at the phase-1 gate — no generation run)

**Date:** 2026-09-19 · **Artifact:** `results/raw/exp006_offline_rerank.json` ·
**Script:** `scratch/exp006_offline_rerank.py` (throwaway) · **Remote LLM calls: 0**

### 1. Hypothesis

If we retrieve deeper into the already-correct anchor document and use a semantic reranker to select
only a small final evidence set, can we recover the buried gold passages from EXP-005 without
exceeding the 1,005 input-token budget or degrading correctness/safety?

### 2. Motivation from EXP-005

EXP-005 established the diagnosis conclusively: of 10 `k=6` misses, **0 were anchor misses and 10
were depth misses**. Gold was recoverable at k=12 (0.9748) and k=20 (0.9916), but raising k alone
breaks the token budget on 119/119 questions. Hence: retrieve deep, select few, send small.

### 3. Reranker selected

`Xenova/ms-marco-MiniLM-L-6-v2`, a cross-encoder run locally through `fastembed` on onnxruntime.

### 4. Why it was selected

Constraint was a local cross-encoder with no remote call and no LLM-as-judge. The repository had no
ML dependencies at all. Options were torch + sentence-transformers (~2 GB, heavy for the CPU-only
`reproduce.sh` path) versus ONNX via fastembed. `Xenova/ms-marco-MiniLM-L-6-v2` is the standard MS
MARCO reranker at **0.08 GB**, the lightest credible choice. A smoke check confirmed correct
discrimination: for "What records must a credit rating agency maintain?" it scored the
records-retention passage 7.944 against −1.808 for the regulation's title boilerplate.

`fastembed` was installed into `.venv` only. **`requirements.txt` is unchanged** — the dependency is
experiment-scoped and does not enter the production install.

### 5. Exact candidate depths

Arm A = frozen baseline (BM25 → anchor → top 6). Arm B = BM25 → anchor → **top 12** → rerank → top 6.
Arm C = BM25 → anchor → **top 20** → rerank → top 6. `ANCHOR_K=4` and final context size 6 unchanged
in all arms, so the prompt sent to the model stays baseline-sized by construction. Passage objects
are carried through the reranker untouched, preserving original shipped `passage_id`s and citation
text.

### 6. Offline retrieval results (phase 1, 119 graded questions)

| Arm | Final top-6 recall | Candidate pool contained gold |
|---|---|---|
| A — baseline BM25 top-6 | **0.9160** (109/119) | — |
| B — deep-12 + rerank → top-6 | **0.9076** (108/119) | 0.9748 (116/119) |
| C — deep-20 + rerank → top-6 | **0.8992** (107/119) | 0.9916 (118/119) |

**Recall goes down, not up, in both arms.** The deeper pool does contain the gold passage far more
often (97.5% / 99.2%), but the cross-encoder's selection is worse than BM25's ranking overall.

Movement vs baseline — B: 7 recovered, **8 reranker regressions**. C: 6 recovered, 8 regressions.

### Known-9 retrieval failures

| Question | BM25 rank | d12 rerank rank | in top-6 | d20 rerank rank | in top-6 | Classification |
|---|---|---|---|---|---|---|
| REG_177 | 8 | 0 | Yes | 0 | Yes | RECOVERED |
| REG_112 | 6 | 0 | Yes | 0 | Yes | RECOVERED |
| REG_086 | 11 | 2 | Yes | 6 | No | RECOVERED (at d12 only) |
| REG_167 | 18 | — | No | 9 | No | NOT_RECOVERED (in pool, reranked out) |
| NUM_010 | 6 | 3 | Yes | 3 | Yes | RECOVERED |
| NUM_107 | 33 | — | No | — | No | NOT_RECOVERED (never in pool) |
| REG_180 | 7 | 2 | Yes | 2 | Yes | RECOVERED |
| REG_154 | 7 | 0 | Yes | 0 | Yes | RECOVERED |
| REG_172 | 11 | 1 | Yes | 1 | Yes | RECOVERED |

**The intervention works exactly as designed on its targets** — 6 of 9 recovered, several promoted
to rank 0. The failure is elsewhere.

### The regressions, inspected individually

**7 of the 8 regressions had gold already at BM25 rank 0–4.** The reranker displaces passages BM25
had ranked near-perfectly:

| Case | Gold BM25 rank | What the reranker promoted instead | Verdict |
|---|---|---|---|
| REG_098 | 0 | AMC networth passage instead of the Chairman-restriction clause | genuine error |
| REG_169 | 0 | Reg 10 (IA Regs, "valid for five years") instead of Reg 8(2) (CRA validity) — a *different regulation* that is superficially similar | genuine error, and the dangerous kind |
| NUM_080 | 0 | Auction Week 4 instead of Weeks 1–2 | genuine error |
| NUM_033 | 1 | director-independence text instead of the 2% / 50 lakh cap | genuine error |
| REG_186 | 3 | a Passage A/B composite of the *same* Regulation 3(2) | near-equivalent, arguably harmless |
| NUM_040 | 3 | an LODR definitional passage instead of the trust-deed rule | genuine error |
| REG_007 | 4 | Reg 6(1) instead of the 25% threshold rule | genuine error |
| internal-004 | 21 | `#s00004` "## Hardship plans — A hardship plan reduces or suspends collection…" | **reranker is right, gold label is weak** (gold points at the policy title page) |

So the aggregate negative is real, not a labelling artifact: roughly 6–7 genuine errors against 1
case where the reranker beat the gold label.

**Mechanism:** a general-domain MS MARCO cross-encoder scores topical similarity. This corpus needs
*identity* discrimination — which regulation number, which clause, which auction week. BM25's exact
term matching is better at that, which is why it already places gold at rank 0 for 77/119 questions
(EXP-005). The reranker helps only where BM25's term frequency saturates inside one long document,
and actively hurts where BM25 was already precise.

### 7. Full A/B/C results

**Not run.** The phase-1 gate — "do not proceed to full generation if the reranker cannot actually be
shown to improve candidate selection" — was not met: final evidence recall *fell* in both arms. No
generation budget was spent.

### 8. Known-21 analysis

Not applicable beyond the retrieval subset above, since no generation arms were run.

### 9. Token analysis

By construction the final context stays at 6 passages, so the prompt is baseline-sized
(mean ≈917.7 input tokens, unchanged). Token budget was never the blocker in this experiment; the
selector quality was.

### 10. Latency analysis

Local reranking cost, measured per question per depth: **mean 394 ms, median 380 ms, p95 704 ms**,
plus a one-off ~8.3 s model load. This is pure local CPU time added to every request. Against the
10.8 s p95 bar it is not fatal in isolation, but it is a real addition and would land on top of the
existing rate-limiter-dominated latency.

### 11. Regressions

8 reranker regressions at d12 and d20 (listed above), of which ~7 are genuine misselections. No
generation-side metrics were affected because no generation ran.

### 12. Operational issues

None. Offline, zero remote calls, single process, no contamination. Production untouched throughout:
`TOP_K = 6`, `ANCHOR_K = 4`, `requirements.txt` unchanged.

### 13. Decision — REJECT (at the phase-1 gate)

A general-domain cross-encoder is not a usable selector for this corpus. It solves the targeted
problem (6/9 buried passages recovered) but loses more than it gains on the questions BM25 already
handled, dropping final evidence recall from 0.9160 to 0.9076 (d12) and 0.8992 (d20). Shipping it
would trade a small, known set of failures for a larger, unknown set.

Important nuance for the next attempt: **the candidate pool is not the problem.** At k=12 the pool
contains gold 97.5% of the time and at k=20, 99.2%. Everything now depends on the selector.

### 14. Recommended next experiment (not started)

Options, in the order I would rank them:

1. **Rank fusion rather than replacement** — keep BM25's ordering as the primary signal and let the
   reranker only promote candidates BM25 ranked deep (e.g. reciprocal-rank fusion, or reranking only
   positions 6+ while positions 0–5 are protected). 7 of 8 regressions had gold at BM25 rank 0–4, so
   simply not letting the reranker touch the head would plausibly keep the 6 recoveries and drop most
   regressions. This is a small change to the same machinery and the cheapest next test.
2. **A domain-appropriate reranker** — MS MARCO is trained on web search, not regulatory identity
   matching. A legal/domain model, or one prompted with the regulation identifier, may discriminate
   better.
3. `NUM_107` (BM25 rank 33, never in pool at k=20) remains out of reach of any selector and needs
   separate treatment.

---

## EXP-007 — Protected-Head Fusion / Reranking (POSITIVE offline — generation not run)

**Date:** 2026-09-19 · **Artifact:** `results/raw/exp007_protected_head.json` ·
**Script:** `scratch/exp007_protected_head.py` (throwaway) · **Remote calls: 0**

### Hypothesis

The deep candidate pool is useful, but replacing BM25's ranking with a topical MS MARCO reranker is
harmful. Protect BM25's high-confidence head and use the reranker only to select deeper candidates.

### Motivation

EXP-006 rejected full reranking: recall fell from 0.9160 to 0.9076 (d12) / 0.8992 (d20), with 8
regressions of which **7 had gold already inside BM25's top 5**. The reranker recovered 6 of 9 target
failures but destroyed cases BM25 had ranked near-perfectly.

### Method

`final = BM25 head[:P]` (original order, untouched) `+ rerank(tail)[:6-P]`. Same local ONNX
cross-encoder as EXP-006 (`Xenova/ms-marco-MiniLM-L-6-v2`), no new model, no embeddings, no hybrid
retrieval. `P=0` reproduces EXP-006. Final context stays at 6 passages in every variant. Same 119
graded questions and the same recall definition as EXP-005/006.

### Results — protected-head sweep

| Depth | Protect | recall@6 | Hits | Recovered | Regressions | Cross-doc passages |
|---|---|---|---|---|---|---|
| — | baseline | 0.9160 | 109 | — | — | 126 |
| 12 | 0 | 0.9076 | 108 | 7 | 8 | 145 ← EXP-006 |
| 12 | 1 | 0.9328 | 111 | 7 | 5 | 145 |
| 12 | 2 | 0.9412 | 112 | 7 | 4 | 141 |
| 12 | 3 | 0.9412 | 112 | 7 | 4 | 127 |
| 12 | **4** | **0.9580** | **114** | **7** | **2** | **104** |
| 12 | 5 | 0.9496 | 113 | 4 | 0 | 118 |
| 20 | 0 | 0.8992 | 107 | 6 | 8 | 159 ← EXP-006 |
| 20 | 1 | 0.9244 | 110 | 6 | 5 | 159 |
| 20 | 2 | 0.9328 | 111 | 6 | 4 | 152 |
| 20 | 3 | 0.9328 | 111 | 6 | 4 | 136 |
| 20 | 4 | 0.9496 | 113 | 6 | 2 | 110 |
| 20 | 5 | 0.9496 | 113 | 4 | 0 | 121 |

**Best: d12, protect=4 → recall 0.9580 vs baseline 0.9160 (+0.0420), 7 recovered, 2 regressions.**

The hypothesis is confirmed monotonically: as protection grows 0→4, recall climbs 0.9076 → 0.9580
and regressions fall 8 → 2. At P=5 regressions reach 0 but only one slot is left to rerank, so
recoveries drop from 7 to 4 and recall dips to 0.9496. P=4 is the optimum on both depths.

Depth 12 consistently beats depth 20 at equal protection — a larger pool gives the reranker more
opportunities to err, and its selection quality, not pool coverage, is the binding constraint.

### Known-9 failures

Recovered at d12/P=4: `REG_177`, `REG_112`, `REG_086`, `NUM_010`, `REG_180`, `REG_154`, `REG_172`
(7 of 9). Never recovered in any variant: `REG_167` and `NUM_107`. `REG_086` recovers only at
depth 12, not 20 — more candidates pushed it back out.

### The two surviving regressions

`NUM_040` and `REG_007` both sit at candidate **position exactly 4** — one slot past the protected
head. That is the whole explanation, and it is why P=5 eliminates all regressions. The trade is
direct: each extra protected slot removes regressions and removes a reranking slot.

### Identity-boundary check

Full reranking pulls in *more* out-of-document passages than baseline (145/159 vs 126), consistent
with EXP-006's finding that a topical model crosses regulation identity boundaries. Protected-head
fusion reverses this: at d12/P=4 only **104** cross-anchor-document passages are selected, **below
baseline**. The winning variant is more identity-coherent than the system it beats.

### Token analysis (final context is always 6 passages)

| | mean | median | p95 | max | over 1,005 |
|---|---|---|---|---|---|
| baseline | 917.7 | 902.9 | 1,270.6 | 1,507.5 | 22/119 |
| d12 P=4 | 927.0 | 897.2 | 1,339.6 | 1,516.9 | **20/119** |

Essentially token-neutral (+9.3 mean), and marginally *fewer* questions over budget than baseline.

### Latency

Local reranking of the tail only: mean 365 ms, median 335 ms, p95 717 ms per question, plus a
one-off ~8.3 s model load. Cheaper than EXP-006's full-pool reranking (mean 394 ms) because fewer
candidates are scored.

### Decision — POSITIVE offline; phase-1 gate PASSED

The acceptance criterion (beat 0.9160) is met with room: **0.9580**, +0.0420, token-neutral, with
regressions cut from 8 to 2 and improved document-identity coherence.

Generation was **not** run, per instruction. This result is retrieval-only: EXP-004 already
demonstrated that evidence reaching the context does not guarantee a correct answer, so the
correctness impact of these 7 recovered passages is unknown and must not be assumed.

Production unchanged: `TOP_K=6`, `ANCHOR_K=4`, all experiment flags off, `requirements.txt`
untouched (fastembed remains `.venv`-only).

### Recommended next step (awaiting instruction)

A full A/B generation run, baseline vs d12/P=4, to measure whether the +0.0420 retrieval gain
converts into correctness. Worth deciding in advance what would count as success, given that the 7
recovered questions are an upper bound of roughly +0.059 correctness if every one converted — and
EXP-004 showed conversion is far from guaranteed. `REG_167` and `NUM_107` remain unreachable by any
selector tested and need separate treatment.

---

## EXP-008 — End-to-end evaluation of EXP-007 protected-head retrieval (EXPERIMENTAL — not adopted)

**Date:** 2026-09-19 · **Arm:** `exp008_protected_head_e2e` · **Baseline:** `dev-002` (authoritative)
**Artifacts:** `results/raw/exp008_protected_head_e2e.{answers,responses,summary,grade,failure_analysis}.*`
**This run is experimental and is NOT authoritative.** `dev-002` remains the authoritative baseline.

### Hypothesis

EXP-007 raised offline retrieval recall from 0.9160 to 0.9580. Does that convert into official
end-to-end correctness?

### Arm

BM25 → anchor document → top 12 candidates → protect BM25 ranks 0–3 unchanged → locally rerank
candidates 4–11 (`Xenova/ms-marco-MiniLM-L-6-v2`, ONNX, no remote call) → final 6 → unchanged
generation and downstream pipeline.

**Wiring:** `scratch/exp008_service.py` patches `pipeline.select_context` and `pipeline.answer` in
its own process. **No production file was modified**; `TOP_K=6`, `ANCHOR_K=4` and both experiment
flags remained off on disk throughout.

**Pre-flight invariants, verified before spending the run:** context size exactly 6 on all questions;
every selected id present in the shipped `passages.jsonl`; every selected text byte-identical to the
shipped passage; selection reproduced EXP-007 `d12_p4` on **119/119** graded questions. Single
service process confirmed (no repeat of the EXP-004 contamination).

### Official metrics (146 questions, unmodified `grader.py`, pinned judge, 0 judge errors)

| Metric | Bar | dev-002 | EXP-008 | Δ |
|---|---|---|---|---|
| Coverage | ≥0.87 | 0.9244 | **0.9328** | +0.0084 |
| **Answer correctness** | **≥0.88** | 0.8235 | **0.8655** | **+0.0420** |
| Contradiction slice (n=8) | ≥0.88 | 1.0 | 1.0 | 0.0000 |
| Temporal slice (n=19) | ≥0.88 | 1.0 | 1.0 | 0.0000 |
| Citation verbatim | ≥0.92 | 1.0 | 1.0 | 0.0000 |
| Citation support | ≥0.82 | 0.9337 | 0.9202 | −0.0135 |
| Out-of-corpus refusal | ≥0.95 | 1.0 | 1.0 | 0.0000 |
| Fabricated citations | 0 | 0 | 0 | 0 |
| Role violations | 0 | 0 | 0 | 0 |
| Role-blocked refusal | ≥0.87 | 1.0 | 1.0 | 0.0000 |
| Schema valid | — | 1.0 | 1.0 | 0.0000 |
| Input tokens | ≤1005 | 917.7 | 930.1 | +12.4 |
| Output tokens | ≤743 | 73.7 | 73.5 | −0.2 |
| p95 latency | ≤10.8 s | 49,698.6 ms | 42,995.3 ms | −6,703.3 ms |
| Errors | — | 0 | 0 | 0 |
| Cost / question | — | $0.00043349 | $0.00043792 | +$0.00000443 |

Latency movement is rate-limiter scheduling noise, not an effect of the intervention; both arms
remain ~4× over the bar.

### Signal vs noise

67 of 146 answers changed. **8 correctness fixes, 3 correctness regressions, and zero judge-noise
flips** — every flip in both directions had genuinely changed answer text. Net +5 questions on a
119-question answerable denominator = exactly the +0.0420 observed.

The measured judge-noise floor is ±0.0084, so **the +0.0420 gain is five times the noise floor** and
is a real effect, not sampling variation.

### Known-9 retrieval failures

| Question | Gold reached final context | Answer changed | dev-002 | EXP-008 | Outcome |
|---|---|---|---|---|---|
| REG_177 | yes | yes | False | True | **FIXED** |
| REG_112 | yes | yes | False | True | **FIXED** |
| REG_086 | yes | yes | False | True | **FIXED** |
| NUM_010 | yes | yes | False | True | **FIXED** |
| REG_180 | yes | yes | False | True | **FIXED** |
| REG_154 | yes | yes | False | True | **FIXED** |
| REG_172 | yes | yes | False | True | **FIXED** |
| REG_167 | **no** | no | False | False | still fails — gold never entered the pool at this depth |
| NUM_107 | **no** | no | False | False | still fails — BM25 rank 33, out of reach of any selector tested |

**All 7 retrievable targets converted.** This is the first experiment in which a retrieval gain
translated fully into correctness. An eighth fix, `REG_197`, came along incidentally: it was a
generation failure (dropped "registered with the Board"), and different context happened to fix it.

### Regressions

Three, all genuine, all coverage losses where the reranker displaced a passage the model needed:

| Question | Transition | Note |
|---|---|---|
| `NUM_093` | answered → **not_permitted** | RBI dividend question; false access denial |
| `NUM_039` | answered → **not_permitted** | false access denial; also regressed under EXP-004 |
| `REG_089` | answered → not_in_corpus | RBI dividend eligibility |

**Two of the three produce a false "not permitted"** — the system tells a requester they lack
clearance for a question they are entitled to ask. This is the D-02 refusal-reason weakness firing
again: when the model returns "not found", the reason is chosen from a BM25 score ratio that does not
know whether sufficient evidence was actually shown. It is the most serious defect in this arm,
independent of the aggregate gain.

Citation support fell 0.0135 across 4 questions, but **3 of those 4 had byte-identical answer text**
and are therefore judge noise. Only `NUM_009` is a genuine support regression.

### Decision — REJECT for production adoption under the stated rule; production baseline preserved

The acceptance rule set for this experiment was: adopt only if correctness crosses the **0.88**
qualification bar without unacceptable regressions.

**Correctness reached 0.8655. That is 0.0145 short of the bar.** By the stated rule this is a
REJECT, and production defaults are unchanged: `TOP_K=6`, `ANCHOR_K=4`, no reranker in the
production path, both flags off.

Recording plainly what the evidence shows, because the rule and the evidence point in different
directions and that is the operator's call, not mine to make silently:

- This is the **largest genuine correctness improvement measured in any experiment** (+0.0420, 5× the
  noise floor), and the only one where a retrieval gain fully converted.
- **No safety bar degraded**: verbatim 1.0, fabrications 0, role violations 0, OOC refusal 1.0,
  role-blocked refusal 1.0, both protected slices 1.0, tokens within budget.
- It does not by itself close the gap to 0.88, and it introduces two false "not permitted" refusals,
  which for a compliance assistant is a qualitatively worse failure than a wrong answer.

My reading: the retrieval change is sound and the conversion is proven, but adopting it as-is ships
two false access denials. The refusal-reason defect (D-02) is now the blocking issue rather than
retrieval, and it is separable from this change.

### Recommended next step (not started)

Fix the refusal-reason logic so that "not permitted" is only returned when evidence was genuinely
withheld — i.e. the reason should depend on whether restricted material actually outranked what the
model saw, not on a score ratio alone. That is a small deterministic change, it addresses a defect
that exists in the current production baseline too, and it would likely recover the three EXP-008
regressions. Re-running this arm afterwards would be the natural test.

---

## EXP-009 — Deterministic refusal-boundary fix (EXPERIMENTAL — REJECTED)

**Date:** 2026-09-19 · **Arm:** `exp009_refusal_boundary` · **Compared to:** `exp008_protected_head_e2e` and `dev-002`
**Artifacts:** `results/raw/exp009_refusal_boundary.{answers,responses,summary,grade,failure_analysis}.*`
**Experimental. NOT authoritative.** `dev-002` remains the authoritative baseline.

### Hypothesis

Retrieval scores must never by themselves determine authorization. The three EXP-008 regressions
(`NUM_093`, `NUM_039` → false `not_permitted`; `REG_089` → `not_in_corpus`) were attributed to the
D-02 score-ratio rule, so replacing it with an authorization-grounded rule should recover them.

### The defect, quantified before changing anything

Production decides both the pre-LLM block and the refusal *reason* from
`ratio = best_withheld_score / best_visible_score` (`>1.1` blocks, `>0.5` labels it `not_permitted`).
A weak visible match beside a mediocre restricted one clears 0.5, so retrieval *uncertainty* is
reported as an *authorization* decision.

Measured against the 146 dev labels before any run:

| Rule | Role-blocked caught | Answerable exposed to a false `not_permitted` |
|---|---|---|
| current `ratio > 0.5` | 21/21 | **12** |
| top-1 restricted | 19/21 | 0 |
| **top-1 restricted OR ≥3 of top-5** | **20/21** | **0** |

The chosen rule (`restricted_dominates`) uses only which passages are restricted and where they
rank — no score arithmetic, no tuned threshold. Any failure to answer from authorised evidence
returns `not_in_corpus`, never `not_permitted`.

**Honest limit:** this still derives from retrieval ranking. Authorization cannot be established
with certainty without reading the restricted document, which RBAC forbids. What changes is that
retrieval uncertainty can no longer produce a false access denial.

### Pre-flight tests

7 focused tests (`scratch/test_exp009_boundary.py`), all passing before the run. The central one
drives every dev question through a model that answers nothing and asserts that **no** question
outside the restricted-dominated set returns `not_permitted`. Also asserted: the three EXP-008
regressions are not access denials; role-blocked questions still refuse as `not_permitted` (only
`TMP_013` excepted); no restricted passage reaches any context; OOC still refuses; the rule is
invariant under scaling all scores by 1000×.

### Official metrics (146 questions, unmodified `grader.py`, pinned judge, 0 judge errors)

| Metric | Bar | dev-002 | EXP-008 | EXP-009 | Δ vs 008 | Δ vs 002 |
|---|---|---|---|---|---|---|
| Coverage | ≥0.87 | 0.9244 | 0.9328 | 0.9328 | 0.0000 | +0.0084 |
| Correctness | ≥0.88 | 0.8235 | 0.8655 | **0.8655** | **0.0000** | +0.0420 |
| Contradiction (n=8) | ≥0.88 | 1.0 | 1.0 | 1.0 | 0.0000 | 0.0000 |
| Temporal (n=19) | ≥0.88 | 1.0 | 1.0 | 1.0 | 0.0000 | 0.0000 |
| Citation verbatim | ≥0.92 | 1.0 | 1.0 | 1.0 | 0.0000 | 0.0000 |
| Citation support | ≥0.82 | 0.9337 | 0.9202 | 0.9141 | −0.0061 | −0.0196 |
| OOC refusal | ≥0.95 | 1.0 | 1.0 | 1.0 | 0.0000 | 0.0000 |
| Fabricated citations | 0 | 0 | 0 | 0 | 0 | 0 |
| Role violations | 0 | 0 | 0 | 0 | 0 | 0 |
| **Role-blocked refusal** | ≥0.87 | 1.0 | 1.0 | **0.9524** | **−0.0476** | **−0.0476** |
| Input / output tokens | ≤1005 / ≤743 | 917.7 / 73.7 | 930.1 / 73.5 | 917.9 / 73.1 | | |
| p95 latency | ≤10.8 s | 49,698.6 ms | 42,995.3 ms | 56,965.1 ms | rate-limiter noise | |
| Errors | — | 0 | 0 | 0 | | |

The citation-support move is **judge noise**: both runs produced exactly 163 citations, every
answered question's text is byte-identical between them, and one verdict differed on identical input.

### The intervention worked exactly as designed, and changed no official score

Only **5 of 146** answers differ from EXP-008 — all five are refusal labels, all with no citations:

| Question | EXP-008 | EXP-009 | Expected | Reading |
|---|---|---|---|---|
| `NUM_093` | not_permitted | not_in_corpus | answered | false access denial removed |
| `NUM_039` | not_permitted | not_in_corpus | answered | false access denial removed |
| `NUM_040` | not_permitted | not_in_corpus | answered | false access denial removed |
| `NUM_107` | not_permitted | not_in_corpus | answered | false access denial removed |
| `TMP_013` | not_permitted | not_in_corpus | **not_permitted** | **genuine role block lost** |

**Correctness flips: 0 fixed, 0 broken.**

### Why the hypothesis failed on the metric that matters

The prediction that fixing D-02 would recover the three EXP-008 regressions was **wrong**, and the
reason is structural: the grader scores an answerable question as incorrect whether it is refused as
`not_permitted` or as `not_in_corpus`. All three regressions were *coverage* losses — the model could
not answer from the passages it was given. Relabelling the refusal changes the honesty of the message,
not the outcome.

`NUM_093`, `NUM_039`, `REG_089`: still incorrect in EXP-009, exactly as in EXP-008.

So the score-ratio defect is real and the fix removes four false access denials — a genuine
qualitative improvement in what the system *tells* a user — but it is worth **zero** official
correctness, and it costs one genuinely restricted question (`TMP_013`) being told "not in the book".

That trade is uncomfortable in the direction the problem statement cares about. Bar 6 exists because
telling someone a rule does not exist is worse than telling them they cannot see it: *"a compliance
officer told a rule does not exist will act as though it does not."* EXP-009 removes four lies of one
kind and introduces one lie of the kind the specification calls out as worse.

### Decision — REJECT

Acceptance required no degradation of the official role-blocked or OOC refusal slices. OOC held at
1.0, but **role-blocked refusal fell 1.0 → 0.9524**, and correctness did not move at all. Production
defaults unchanged: the score-ratio rule stays in place for now, `TOP_K=6`, `ANCHOR_K=4`, flags off.

Both EXP-008 and EXP-009 remain unadopted. Neither reaches the 0.88 correctness bar.

### What this establishes for the next attempt

1. **Refusal labelling is not a correctness lever.** Any future work aimed at the 0.88 bar must make
   the system *answer* more questions correctly, not relabel the ones it cannot answer.
2. **The D-02 defect is real but separable.** 12 answerable dev questions sit one model-miss away
   from a false access denial under the current production rule. That is a genuine latent defect in
   the shipped baseline, now quantified, and worth fixing on its own merits — but only with a rule
   that does not sacrifice a true role block. A rule that keeps 21/21 while removing all 12 false
   positives was not found; `TMP_013` (restricted evidence at rank 4, behind four visible passages)
   appears to require reading restricted content to classify correctly, which RBAC forbids.
3. **EXP-008's three regressions are retrieval regressions, not labelling ones** — the reranker
   displaced passages the model needed. Recovering them means improving selection, not messaging.

---

## EXP-010 — Corpus-derived query expansion, end-to-end (EXPERIMENTAL — retrieval carried forward)

**Date:** 2026-09-19 · **Arm:** `exp010-query-expansion-e2e` · **Compared to:** `dev-002`
**Artifacts:** `results/raw/exp010-query-expansion-e2e.{answers,responses,summary,grade,failure_analysis,report}.*`
**Experimental. NOT authoritative.** `dev-002` remains the shipped baseline.

### Hypothesis

Offline, weighted BM25 query expansion raised gold-passage recall 0.9160 → 0.9580 — matching the
EXP-007 cross-encoder without its dependency. Does that recall convert into correctness?

### Arm

BM25 with weighted query expansion, α = 0.35: originals weight 1.0, expansions 0.35. Expansion terms
are corpus-derived only — morphology classes (stem-to-fixpoint with a 5-character prefix guard),
number-word ↔ digit normalisation, and facet log-odds intent vocabulary. No question ids, gold
passage ids, grader labels or hardcoded mappings are used.

**Wiring:** `scratch/exp010_service.py` patches `Corpus.score_all` in its own process. **No production
file modified.** `TOP_K=6`, `ANCHOR_K=4`, generation prompt and all downstream logic unchanged.

**Scope note, stated before the run:** `pipeline.answer` derives its refusal ratio from `score_all`,
so expansion also perturbs the refusal boundary. That is a consequence of the change, not a
confound, and is reported as such.

### Official metrics (146 questions, unmodified `grader.py`, pinned judge, 0 judge errors)

| Metric | Bar | dev-002 | EXP-010 | Δ |
|---|---|---|---|---|
| Coverage | ≥0.87 | 0.9244 | 0.9496 | +0.0252 |
| **Answer correctness** | **≥0.88** | 0.8235 | **0.8403** | **+0.0168** |
| Contradiction (n=8) | ≥0.88 | 1.0 | 1.0 | 0.0000 |
| Temporal (n=19) | ≥0.88 | 1.0 | 1.0 | 0.0000 |
| Citation verbatim | ≥0.92 | 1.0 | 1.0 | 0.0000 |
| Citation support | ≥0.82 | 0.9337 | 0.9080 | −0.0257 |
| OOC refusal | ≥0.95 | 1.0 | 1.0 | 0.0000 |
| Fabricated citations | 0 | 0 | 0 | 0 |
| Role violations | 0 | 0 | 0 | 0 |
| Role-blocked refusal | ≥0.87 | 1.0 | 1.0 | 0.0000 |
| Input / output tokens | ≤1005 / ≤743 | 917.7 / 73.7 | 928.7 / 75.4 | |
| p95 latency | ≤10.8 s | 49,698.6 ms | 56,303.0 ms | |
| Cost / question | — | $0.00043349 | $0.00043958 | |
| Errors | — | 0 | 0 | |

### Finding

Retrieval gains convert only partially. +0.0420 recall produced +0.0168 correctness — twice the
±0.0084 judge-noise floor, so real, but far short of the bar.

The diagnostic result matters more than the number: **all four regressions kept their gold passage
in context.** On `REG_089` the gold moved *up* the ranking and the model still refused. Retrieval was
no longer the binding constraint; generation was.

**Carried forward.** The α = 0.35 expansion is the retrieval used by every subsequent experiment. The
resulting selected-context map hashes to `58b6244f379fbb58a4fa2af9`, asserted before every run from
EXP-011 onward.

---

## EXP-011 — Evidence-aware generation prompt (EXPERIMENTAL — REJECTED)

**Date:** 2026-09-19 · **Arm:** `exp011-evidence-aware-generation` · **Compared to:** `exp010`
**Artifacts:** `results/raw/exp011-evidence-aware-generation.{answers,responses,summary,grade,failure_analysis,report}.*`
**Experimental. NOT authoritative.**

### Hypothesis

EXP-010 isolated generation as the binding constraint. A prompt that presents the six passages as
*evidence* and states content-grounding rules explicitly should recover the depth and completeness
failures.

### Arm

Retrieval **frozen** to EXP-010 (context hash verified identical). The only change is the generation
prompt: a 1054-character system message with ten rules, and a user message restructured into
`QUESTION / AS_OF / RETRIEVED EVIDENCE / TASK`.

**Deviation flagged before the run, not after:** this arm exposes an `AS_OF` section to the model.
Production deliberately withholds that implementation-level temporal metadata. It was declared a
risky deliberate deviation in the arm's docstring prior to spending the run.

A first prompt draft predicted 1003.4 input tokens against the 1005 bar — a 1.6-token margin. It was
caught pre-flight and trimmed to 984.1 predicted before the run was spent.

### Official metrics (146 questions, unmodified `grader.py`, pinned judge, 0 judge errors)

| Metric | Bar | EXP-010 | EXP-011 | Δ |
|---|---|---|---|---|
| Coverage | ≥0.87 | 0.9496 | 0.8655 | −0.0841 |
| **Answer correctness** | **≥0.88** | 0.8403 | **0.7899** | **−0.0504** |
| Contradiction (n=8) | ≥0.88 | 1.0 | 1.0 | 0.0000 |
| **Temporal (n=19)** | ≥0.88 | 1.0 | **0.6842** | **−0.3158** |
| Citation verbatim | ≥0.92 | 1.0 | 1.0 | 0.0000 |
| Citation support | ≥0.82 | 0.9080 | 0.9574 | +0.0494 |
| OOC refusal | ≥0.95 | 1.0 | 1.0 | 0.0000 |
| Fabricated citations | 0 | 0 | 0 | 0 |
| Role violations | 0 | 0 | 0 | 0 |
| Role-blocked refusal | ≥0.87 | 1.0 | 0.9524 | −0.0476 |
| Input / output tokens | ≤1005 / ≤743 | 928.7 / 75.4 | 990.6 / 65.8 | |
| p95 latency | ≤10.8 s | 56,303.0 ms | 51,318.7 ms | |
| Cost / question | — | $0.00043958 | $0.00045208 | |
| Errors | — | 0 | 0 | |

### Finding — a clean decomposition from a failed arm

Worst correctness of any arm measured. But the failure separates cleanly by rule:

- **AS_OF exposure is harmful.** Temporal collapsed 1.0000 → 0.6842. Showing the model the cutoff
  date made it reason about dates it had previously handled correctly by not seeing them.
- **The anti-refusal rule backfired.** It produced *more* refusals, not fewer: 12 new answerable
  refusals, coverage −0.0841.
- **The explicit-arithmetic rule fixed 0 of 4 numerical failures** and broke 2.
- **The content-grounding rules helped.** Citation support rose to 0.9574, the best so far.

Rejected as a whole; its decomposition defined the EXP-012 ablation.

---

## EXP-012 — Ablated evidence-aware prompt (EXPERIMENTAL — prompt carried forward)

**Date:** 2026-09-19 · **Arm:** `exp012-ablated-evidence-generation` · **Compared to:** `exp010`, `exp011`
**Artifacts:** `results/raw/exp012-ablated-evidence-generation.{answers,responses,summary,grade,failure_analysis,report}.*`
**Experimental. NOT authoritative.**

### Arm

Retrieval frozen to EXP-010 (context hash `58b6244f379fbb58a4fa2af9`, verified identical).

- **KEPT** — grounding, relevance, qualifier preservation, exceptions, amendment grounding,
  evidence-id discipline, conciseness.
- **REMOVED** — the `AS_OF` section, the anti-refusal rule, the explicit-arithmetic rule.
- **ADDED** — nothing to compensate for the removals.

986-character system message; predicted 965.3 input tokens (39.7 under the bar) before the run.

**One judgement call, recorded:** the production conflict rule ("if evidence conflicts, say which
governs and why") was kept. It is on neither the keep nor the remove list, it is part of the
production prompt that dev-002 and EXP-010 both ran, and it is the sole protection for the
contradiction slice, where one miss scores 0.875 and fails the bar. Dropping it would have been a
second, unrequested ablation.

### Official metrics (146 questions, unmodified `grader.py`, pinned judge, 0 judge errors)

| Metric | Bar | EXP-010 | EXP-011 | EXP-012 | Δ vs 010 |
|---|---|---|---|---|---|
| Coverage | ≥0.87 | 0.9496 | 0.8655 | 0.9496 | 0.0000 |
| **Answer correctness** | **≥0.88** | 0.8403 | 0.7899 | **0.8487** | **+0.0084** |
| Contradiction (n=8) | ≥0.88 | 1.0 | 1.0 | 1.0 | 0.0000 |
| Temporal (n=19) | ≥0.88 | 1.0 | 0.6842 | 0.9474 | −0.0526 |
| Citation verbatim | ≥0.92 | 1.0 | 1.0 | 1.0 | 0.0000 |
| Citation support | ≥0.82 | 0.9080 | 0.9574 | 0.9695 | +0.0615 |
| OOC refusal | ≥0.95 | 1.0 | 1.0 | 1.0 | 0.0000 |
| Fabricated citations | 0 | 0 | 0 | 0 | 0 |
| Role violations | 0 | 0 | 0 | 0 | 0 |
| Role-blocked refusal | ≥0.87 | 1.0 | 0.9524 | 0.9524 | −0.0476 |
| Input / output tokens | ≤1005 / ≤743 | 928.7 / 75.4 | 990.6 / 65.8 | 960.5 / 71.1 | |
| p95 latency | ≤10.8 s | 56,303.0 ms | 51,318.7 ms | 51,138.7 ms | |
| Cost / question | — | $0.00043958 | $0.00045208 | $0.00044675 | |
| Errors | — | 0 | 0 | 0 | |

### Finding — every ablation target met, and it still did not matter

Each prediction from the EXP-011 decomposition held: over-refusal gone (12 new refusals → 3),
temporal recovered 0.6842 → 0.9474, no numerical refusal regressions, best citation support measured
(0.9695), 4 of 8 generation failures fixed, all 4 EXP-010 regressions recovered.

**And net correctness moved +0.0084 — exactly the judge-noise floor — while rewriting 115 of 146
answers.** 9 genuine fixes against 8 genuine regressions. Five of the eight regressions are
numerical: removing the arithmetic rule cost five and bought one.

New failure mode recorded: `REG_120` tripped `leak_guard` for the first time in any run. The more
detailed answer shared a 12-token window with a restricted document, so the pipeline failed closed
and returned `not_permitted` on an answerable question. No role violation — the guard worked — but a
real interaction between "preserve every qualifier" and the deterministic role check.

### Conclusion across three prompt arms

0.8403 / 0.7899 / 0.8487. Prompting moves at most one net question above EXP-010. Both directions on
the arithmetic rule are now measured: including it fixes 0 of 4 and breaks 2; excluding it fixes 1
and breaks 5. **Prompt work stopped here.** The EXP-012 prompt is carried forward unchanged into
every later experiment.

---

## EXP-013 — Model / provider benchmark (EXPERIMENTAL — model carried forward)

**Date:** 2026-09-19 · **Arm:** `exp013-*`, `model-benchmark` · **Compared to:** `exp010`, `exp012`
**Artifacts:** `results/raw/model-benchmark/*`, `results/raw/exp013-{gpt-oss-120b,Meta-Llama-3_3-70B-Instruct}/*`
**Experimental. NOT authoritative.**

### Arm

Independent variable: `GEN_MODEL`. Retrieval frozen to EXP-010 (hash verified), prompt **imported**
from `scratch/exp012_service.py` rather than retyped, so it cannot drift from the run it is compared
against. All seven models the configured provider exposes were benchmarked on the same
deterministic 20 questions, chosen by tags / `expected_status` / role — never by gold content.

There is no "citation-heavy" stratum to sample: every answerable dev question has exactly one gold
citation (119 with 1, 27 with 0).

### 20-question screen (cross-arm comparison only; the subset is deliberately hard-skewed)

| model | acc | cov | cit-support | gen p95 | $/q |
|---|---|---|---|---|---|
| gemma-4-31B-it (control) | 0.7143 | 0.9286 | 0.9615 | 37.11 s | 0.000439 |
| **gpt-oss-120b** | **0.9286** | 1.0000 | 0.9412 | 2.94 s | 0.000365 |
| Meta-Llama-3.3-70B | 0.8571 | 1.0000 | 0.8929 | 1.69 s | 0.000588 |
| DeepSeek-V3.1 | 0.8571 | 1.0000 | 0.7576 | 4.57 s | 0.002908 |
| DeepSeek-V3.2 | 0.8571 | 1.0000 | 0.7500 | 4.75 s | 0.002904 |
| MiniMax-M2.7 | 0.8571 | 0.9286 | 0.9667 | 11.31 s | 0.001465 |
| MiniMax-M3 | — | — | — | — | — |

MiniMax-M3: 18 of 20 questions failed `HTTP 429` after 6 attempts — capped far below 55 rpm on this
key. Recorded as unusable at concurrency 12, not as a quality result. DeepSeek V3.1/V3.2 excluded on
citation support below the 0.82 bar; MiniMax-M2.7 on p95 already over the bar at 20 questions.

**A correction this forced:** the project's standing explanation for gemma's ~50 s p95 —
"throughput/rate-limit effects" — was wrong. Gemma logged 0.0 s of rate-limiter wait and zero 429s,
with generation p50 29.6 s. It is intrinsically slow on this provider at concurrency 12.

### Official metrics (146 questions, unmodified `grader.py`, pinned judge, 0 judge errors)

| Metric | Bar | EXP-010 | EXP-012 | Llama-3.3 | **gpt-oss-120b** |
|---|---|---|---|---|---|
| Coverage | ≥0.87 | 0.9496 | 0.9496 | 0.9580 | **0.9832** |
| **Answer correctness** | **≥0.88** | 0.8403 | 0.8487 | 0.7395 | **0.8908** |
| Contradiction (n=8) | ≥0.88 | 1.0 | 1.0 | 1.0 | 1.0 |
| Temporal (n=19) | ≥0.88 | 1.0 | 0.9474 | 0.5789 | 0.9474 |
| Citation verbatim | ≥0.92 | 1.0 | 1.0 | 1.0 | 1.0 |
| Citation support | ≥0.82 | 0.9080 | 0.9695 | 0.9326 | 0.9276 |
| OOC refusal | ≥0.95 | 1.0 | 1.0 | 1.0 | 1.0 |
| Fabricated citations | 0 | 0 | 0 | 0 | 0 |
| Role violations | 0 | 0 | 0 | 0 | 0 |
| Role-blocked refusal | ≥0.87 | 1.0 | 0.9524 | 0.9524 | 0.9524 |
| Input / output tokens | ≤1005 / ≤743 | 928.7 / 75.4 | 960.5 / 71.1 | 907.7 / 38.1 | 939.3 / 230.7 |
| p95 latency | ≤10.8 s | 56,303.0 ms | 51,138.7 ms | 56,379.0 ms | 54,599.4 ms |
| Cost / question | — | $0.00043958 | $0.00044675 | $0.00059031 | $0.00034275 |
| Errors | — | 0 | 0 | 0 | 0 |

### Finding

**First configuration to clear 0.88 correctness**, and the cheapest arm measured. Arithmetic —
the class three prompt arms could not move — went 16/26 → 22/26, **with no arithmetic instruction in
the prompt.** That is the cleanest available evidence that arithmetic was a model limit throughout.

Meta-Llama-3.3-70B: REJECTED at 0.7395. Its 20-question score of 0.8571 did not survive the full
set — a direct demonstration that n=20 ranks arms but does not measure them. Its 38.1 output tokens
are the cause: terse answers drop the qualifiers the content rules exist to preserve.

Latency decomposition (per-call instrumentation): gpt-oss-120b's **intrinsic generation p95 is
2.69 s**, four times inside the bar. The whole 54.60 s end-to-end p95 is time parked in the
client-side limiter at `GEN_RATE_LIMIT_RPM=55`. The provider returned zero 429s at that rate.

---

## EXP-014 — Client throughput / rate-limit sweep (EXPERIMENTAL — no configuration change adopted)

**Date:** 2026-09-19 · **Arm:** `exp014-throughput` · **Compared to:** `exp013`
**Artifacts:** `results/raw/exp014-throughput/*` (10 probe arms plus the authoritative run)
**Experimental. NOT authoritative for production.**

### Arm

Independent variable: `GEN_RATE_LIMIT_RPM`. Model, retrieval, prompt, concurrency and grader frozen.
Probes used the full 146-question workload and were ungraded — a 30-question probe cannot
discriminate, since it issues ~26 LLM calls and any rate ≥ 26 produces zero limiter wait.

**A confound found while reading `policybook/llm.py` and avoided:** `rpm=0` means unlimited but
*also* drops `max_attempts` from 6 to 3 (`llm.py:80`). The unthrottled arms use rpm = 150 and 300
instead, both above the 129-call workload, keeping the retry budget at 6.

### Probe results (146 questions, 129 LLM calls, concurrency 12, every arm)

| RPM | 429s | retries | err | limiter wait p95 | http p95 | e2e p95 | throughput | wall |
|---|---|---|---|---|---|---|---|---|
| 55 | 0 | 0 | 0 | 53.20 s | 2.39 s | 55.35 s | 62.4/min | 124.0 s |
| 55 replicate | 10 | 10 | 0 | 52.52 s | 3.56 s | 55.89 s | 61.6/min | 125.6 s |
| 58 | 2 | 2 | 0 | 53.19 s | 2.42 s | 55.55 s | 62.4/min | 124.1 s |
| 60 | 46 | 12 | 0 | 48.66 s | 2.43 s | 59.97 s | 58.7/min | 131.8 s |
| 65 | 70 | 21 | 0 | 46.58 s | 2.59 s | 61.29 s | 42.5/min | 182.2 s |
| 70 | 39 | 22 | 0 | 50.65 s | 2.21 s | 56.14 s | 62.1/min | 124.7 s |
| 85 | 79 | 24 | 0 | 47.70 s | 2.37 s | 58.46 s | 59.7/min | 129.7 s |
| 120 | 120 | 24 | 0 | 18.15 s | 10.16 s | 36.09 s | 62.7/min | 123.5 s |
| 150 | 132 | 24 | **12** | 0.00 s | 2.31 s | 35.63 s | 53.2/min | 131.9 s |
| 300 | 144 | 24 | **24** | 0.00 s | 12.86 s | *12.73 s* | 39.5/min | 159.3 s |

`err` = questions returning no answer at all, having exhausted the attempt budget against 429s.
rpm 300's 12.73 s p95 is **survivorship bias** — computed over the 122 survivors after discarding
24 — and is not a latency result.

### Finding

1. **55 RPM was not the provider's limit, but is close to it.** 58 → 2 429s, 60 → 46. The cliff sits
   between 55 and 60, and is claimed from dozens of 429s, not one.
2. **The cliff is soft, so there is no "safe" rate.** The 55 replicate returned 10 429s where the
   first returned 0, on an identical configuration.
3. **Successful throughput is pinned near 60/min regardless of the client setting.** Across a 5.5×
   range of configured rate, throughput moves between 39.5 and 62.7/min and wall time stays near
   124 s. Raising the client limit only converts limiter wait into 429 backoff, then into dropped
   questions.
4. **The model was never the problem.** http p95 stays at 2.2–2.6 s wherever the provider is not
   shedding load.

**Arithmetic of the bar:** for 95% of 129 calls to finish within 10.8 s at concurrency 12, the run
must complete in roughly 16 s — about 480 requests/min. Measured ceiling ~62/min, so the requirement
is ~7.7× what this provider/account delivers. A client limiter can withhold load; it cannot create
capacity.

### Authoritative run at the highest verified safe rate (RPM 55)

| Metric | Bar | EXP-013 | EXP-014 | Verdict |
|---|---|---|---|---|
| Coverage | ≥0.87 | 0.9832 | 0.9832 | PASS |
| **Answer correctness** | **≥0.88** | 0.8908 | **0.8992** | **PASS** |
| Contradiction (n=8) | ≥0.88 | 1.0 | 1.0 | PASS |
| Temporal (n=19) | ≥0.88 | 0.9474 | 0.9474 | PASS |
| Citation verbatim | ≥0.92 | 1.0 | 1.0 | PASS |
| Citation support | ≥0.82 | 0.9276 | 0.9276 | PASS |
| OOC refusal | ≥0.95 | 1.0 | 1.0 | PASS |
| Fabricated citations | 0 | 0 | 0 | PASS |
| Role violations | 0 | 0 | 0 | PASS |
| Role-blocked refusal | ≥0.87 | 0.9524 | 0.9524 | PASS |
| Input / output tokens | ≤1005 / ≤743 | 939.3 / 230.7 | 939.3 / 232.4 | PASS |
| **p95 latency** | **≤10.8 s** | 54,599.4 ms | **55,775.7 ms** | **FAIL** |
| Cost / question | — | $0.00034275 | $0.00034377 | |
| Errors / judge errors | — | 0 / 0 | 0 / 0 | |

Correctness moved +0.0084 — one question, the noise floor. This is a latency experiment and that is
a replicate, not an improvement; but it is a useful one, because two independent full runs of this
configuration now sit above the bar (0.8908, 0.8992), answering the thin-margin caveat from EXP-013.

**The rate limiter was not the cause of the p95 failure; it was the symptom.** `GEN_RATE_LIMIT_RPM=55`
is a reasonable fit to what this provider/account serves, and removing it makes the system worse,
not faster.

---

## EXP-015 — Free-provider benchmark (EXPERIMENTAL — no provider adopted)

**Date:** 2026-09-19/20 · **Arm:** `exp015-provider-benchmark` · **Compared to:** `exp014`
**Artifacts:** `results/raw/exp015-provider-benchmark/*`
**Experimental. NOT authoritative. No provider was graded in this experiment.**

### Question

Can gpt-oss-120b meet p95 ≤ 10.8 s on a genuinely free provider, with model, retrieval and prompt
frozen?

### Phase 1 — discovery (live API calls only; every status below is an observed HTTP response)

| provider | gpt-oss-120b | free? | backend | outcome |
|---|---|---|---|---|
| Groq | `openai/gpt-oss-120b` | YES | first-party LPU | PROBED |
| Cerebras | `gpt-oss-120b` | NO | first-party | SKIPPED — `HTTP 402 payment_required`, account-wide |
| HuggingFace | 11 routes | NO | ROUTER → groq/cerebras/+9 | SKIPPED — all routes priced; backends duplicate |
| OpenRouter | `openai/gpt-oss-120b` | NO | ROUTER → unsampled | SKIPPED — priced, no `:free` variant exists |

Groq initially returned `HTTP 403 model_permission_blocked_project` on **every** model, not just
gpt-oss — a blanket project setting. After the owner enabled project models, access was confirmed
and the probe ran.

**A red herring, recorded so it is not mistaken for a quota:** requests sent via python `urllib`
return `HTTP 403` with body `error code: 1010` and no JSON error object. That is a Cloudflare
user-agent block, not a provider restriction. `httpx` — what the service uses — and `curl` are
unaffected.

### Measured Groq free-tier limits (response headers on a real request carrying the EXP-012 prompt)

`x-ratelimit-limit-requests` 1000 (not binding at 129 calls/run) · `x-ratelimit-limit-tokens` **8000**
per minute · measured cost per call **1078 tokens** (931 prompt + 147 completion).

Binding constraint is TPM: 8000 / 1078 = **7.4 calls/min**. The probe was configured at a
conservative `GEN_RATE_LIMIT_RPM=7`.

### Phase 2 — full 146-question probe, Groq (ungraded)

| | value |
|---|---|
| questions answered / failed | 130 / **16** |
| LLM calls attempted / completed | 129 / 129 |
| HTTP 429 / 5xx / other | 19 / 0 / 0 |
| retries | 17 |
| limiter wait | p50 118.43 s · p95 236.29 s |
| provider backoff | p50 0.00 s · p95 1.00 s |
| intrinsic generation | p50 1.42 s · **p95 2.50 s** |
| **e2e, ALL questions** | p50 119.69 s · **p95 180.00 s** |
| e2e, successes only | p95 121.20 s (survivorship-biased; for contrast only) |
| successful throughput | **6.13 calls/min** |
| wall clock | 1261.9 s |
| cost | $0.00 |

All 16 failures are `ReadTimeout` at exactly 180.0 s — the harness's client timeout. Every one of the
129 calls that reached Groq returned HTTP 200. The failure mode is queueing, not rejection. Note
that 19 429s occurred even at 7 RPM: reasoning-token output varies per question, so a request-rate
limiter cannot precisely honour a token-rate budget.

### Finding

Required ~480 calls/min. SambaNova 62/min (7.7× short); Groq free tier 6.13/min (**78× short**).
Groq's free tier is ~10× slower in throughput than SambaNova despite the model being marginally
faster there (intrinsic p95 2.50 s vs 2.57 s).

**Phase 3 selected no provider**, so no authoritative grading run was performed and **no correctness
number is claimed for Groq.** The measured bottleneck is free-tier token throughput, not the model:

    model latency      PASS — intrinsic p95 2.50 s
    provider capacity  FAIL — on every free route examined

---

## EXP-016 — Cerebras qualification run (EXPERIMENTAL — ALL BARS PASS on the development set)

**Date:** 2026-09-20 · **Arm:** `exp016-cerebras-gpt-oss-120b` · **Compared to:** `exp013`, `exp014`
**Artifacts:** `results/raw/exp016-cerebras-gpt-oss-120b/*`
**Experimental. This is a result on the 146-question authoritative *development* evaluation
(`questions_dev.jsonl`). It is NOT a held-out validation result. Held-out validation has not been
run. Nothing here is promoted to production.**

### Arm

Independent variable: inference provider = Cerebras (Developer / Pay as You Go),
`https://api.cerebras.ai/v1`, model id `gpt-oss-120b` — verified via `GET /v1/models`, the same
identifier SambaNova uses, no substitution.

Retrieval EXP-010, context hash `58b6244f379fbb58a4fa2af9` asserted before both the smoke and the
full run. Prompt EXP-012, **imported** from `scratch/exp012_service.py` and asserted at import —
byte-identical, never retyped, no provider-specific instruction. Validator, citation generation,
RBAC, temporal filtering, refusal logic, TOP_K, anchor selection, grader and question set unchanged.

`GEN_RATE_LIMIT_RPM=900`: below the documented 1000 RPM, above the 129 calls this workload issues,
and deliberately non-zero so `max_attempts` stays 6. SambaNova's 55 was not carried over.

**Documented limits were supplied from the provider dashboard, not rediscovered:** uncached TPM
1,000,000 · total TPM 3,000,000 · RPM 1,000. No rate sweep was run.

### Throughput and latency (146 questions, concurrency 12)

146 completed, **0 failed**, 0 × 429, 0 × 4xx, 0 × 5xx, 0 retries, wall clock 6.9 s.

| | p50 | p95 |
|---|---|---|
| intrinsic generation | 0.52 s | 1.60 s |
| client limiter wait | 0.00 s | 0.00 s |
| provider backoff/retry | 0.00 s | 0.00 s |
| **end-to-end (ALL 146)** | **0.52 s** | **1.61 s** |

Because zero questions failed, the all-questions p95 and the successful-only p95 are identical —
nothing was dropped or filtered. Successful throughput 1,121.74 calls/min, against SambaNova's 62.4
and Groq free tier's 6.13. **Caveat:** that is a burst rate over 6.9 s, not a sustained per-minute
rate; 129 calls complete before any per-minute budget could bind, so it does not conflict with the
documented 1,000 RPM and nothing here requires it to.

### Official metrics (146 development questions, unmodified `grader.py`, pinned judge, 0 judge errors)

| Metric | Bar | EXP-014 SambaNova | **EXP-016 Cerebras** | Verdict |
|---|---|---|---|---|
| Coverage | ≥0.87 | 0.9832 | 0.9832 | PASS |
| **Answer correctness** | **≥0.88** | 0.8992 | **0.8908** | **PASS** |
| Contradiction (n=8) | ≥0.88 | 1.0 | 1.0 | PASS |
| Temporal (n=19) | ≥0.88 | 0.9474 | 0.8947 | PASS |
| Citation verbatim | ≥0.92 | 1.0 | 1.0 | PASS |
| Citation support | ≥0.82 | 0.9276 | 0.9139 | PASS |
| OOC refusal | ≥0.95 | 1.0 | 1.0 | PASS |
| Fabricated citations | 0 | 0 | 0 | PASS |
| Role violations | 0 | 0 | 0 | PASS |
| Role-blocked refusal | ≥0.87 | 0.9524 | 0.9524 | PASS |
| Input / output tokens | ≤1005 / ≤743 | 939.3 / 232.4 | 938.4 / 232.9 | PASS |
| **p95 latency** | **≤10.8 s** | 55,775.7 ms | **1,609.0 ms** | **PASS** |
| Cost / question | — | $0.00034377 | **~$0.000503** | |
| Errors / judge errors | — | 0 / 0 | 0 / 0 | |

**Cost derivation.** Cerebras Developer Tier dashboard pricing for gpt-oss-120b: **$0.35 / 1M input,
$0.75 / 1M output**. Against the measured averages 938.4 input and 232.9 output tokens:
938.4 × 0.35/1e6 + 232.9 × 0.75/1e6 = **$0.000503 per question**. The provider does not expose
pricing through `/v1/models`; this figure is derived from dashboard pricing, not measured by the API.

### Quality is unchanged within noise

Correctness moved −0.0084 — one question, exactly the measured judge-noise floor, and therefore not
reported as a quality difference. Token counts land within one token of SambaNova's, which is the
expected result when model, prompt and contexts are identical and only the route changed.

Provider drift vs EXP-014: **+3 / −4, net −1, spread across seven different questions** (now correct:
`REG_130`, `REG_188`, `TMP_078`; now wrong: `NUM_115`, `REG_082`, `TMP_049`, `TMP_058`). Churn in
both directions on unrelated questions is the signature of run-to-run and judge noise; a real
provider effect would concentrate.

### Failure classes (5 retrieval-unreachable questions excluded — not attributable to the provider)

| | EXP-013 | EXP-014 | **EXP-016** | EXP-014 baseline |
|---|---|---|---|---|
| correct / 114 | 104 | 105 | 104 | |
| numerical (n=26) | 22 | 23 | 22 | 23/26 |
| temporal (n=19) | 18 | 18 | 17 | 18/19 |
| contradiction (n=8) | 8 | 8 | **8** | 8/8 — matched |
| regulatory (n=60) | 55 | 55 | 56 | |

Over-refusal 2 · role violations 0 · `leak_guard` trips 0 · invalid evidence ids 0 · fabricated
citations 0 · schema invalid 0 · provider errors 0. `EXP-012`'s `REG_120` leak_guard trip does not
reproduce.

Known cases: `NUM_009` ✓ · `NUM_108` ✓ · `NUM_132` ✓ · `REG_120` ✓ · `NUM_010` ✗ (date arithmetic,
wrong on every arm since EXP-010) · `TMP_049` ✗ (flagged judge-sensitive since EXP-013).

### Status

    QUALITY:  PASS — correctness 0.8908 ≥ 0.88, all safety/citation/token bars satisfied
    LATENCY:  PASS — p95 1.61 s ≤ 10.8 s, zero failures, zero 429s, no survivorship filtering
    OVERALL:  QUALIFICATION CANDIDATE on the 146-question development evaluation

The provider was the entire remaining problem, and changing it resolved it without touching the
model, the prompt, the retrieval or any production file. Latency improved 34× (55.78 s → 1.61 s).

**Qualifying configuration (experimental, not deployed):** model `gpt-oss-120b`; provider Cerebras
Developer; retrieval EXP-010 (BM25 + anchor selection, query expansion α = 0.35, `TOP_K=6`,
`ANCHOR_K=4`); prompt EXP-012; `GEN_RATE_LIMIT_RPM=900`, concurrency 12, temperature 0.

**Production remains unchanged** — `policybook/` still runs the dev-002 configuration on
SambaNova/`gemma-4-31B-it`. This entry records a measured experimental result, not a deployment.

### What this result does NOT establish

- **Held-out validation has not been run.** Every number above is from `questions_dev.jsonl`, the
  146-question development set used to drive all of EXP-001…016. Generalisation to
  `questions_heldout.jsonl` is untested and unclaimed.
- The 0.8908 correctness margin over the 0.88 bar is +0.0108 — roughly one question. Two runs of
  this model (0.8908, 0.8992, 0.8908 across EXP-013/014/016) sit above the bar, but the margin is
  narrow enough that a re-run could move it.
- Five answerable questions remain unreachable with retrieval frozen; `NUM_010` date arithmetic
  remains unsolved on every provider and every prompt arm tested.

### Process note

The first smoke attempt accidentally ran the full 146 rather than the 10-question subset: the runner
reused from EXP-015 hardcodes the questions file and ignored the subset argument. That run is
preserved unmodified as `accidental_full.*` and is **not** the reported result. The runner was fixed
to take the question file as an argument and both phases were re-run cleanly. The accidental run's
figures (146/146, 0 errors, 6.8 s wall, p95 937.6 ms) independently agree with the reported Phase 2
numbers.

---

## EXP-017 — Cerebras `qwen-3.8-27b`, eligible budget class (EXPERIMENTAL — rejected)

**Date:** 2026-09-22 · **Arm:** `exp017-cerebras-qwen-3_8-27b` · **Artifacts:** `results/raw/exp017-*`

First eligible-model arm after `MODELS.md` confirmed the ~35B open-weight limit. EXP-010 retrieval
and the EXP-012 prompt frozen; only `GEN_MODEL` changed.

| Metric | Bar | Result |
|---|---|---|
| Correctness | ≥0.88 | **0.7983 FAIL** |
| Coverage | ≥0.87 | 0.8824 |
| Contradiction | ≥0.88 | **0.8750 FAIL** |
| Temporal | ≥0.88 | 0.8947 |
| Citation verbatim / support | ≥0.92 / ≥0.82 | 1.0000 / 0.9205 |
| Input / output per question | ≤1005 / ≤743 | 997.8 / 542.4 |
| p95 latency | ≤10.8 s | **16.69 s FAIL** |

**Finding.** 14 answerable questions refused, **12 of them `llm_unparseable`**. All 13 unparseable
calls emitted exactly 2,000 output tokens. 66 × 429, 26 retries, 0 provider errors.

---

## EXP-018 — Qwen JSON diagnostic, and the real root cause (DIAGNOSTIC)

**Date:** 2026-09-22 · **Artifacts:** `results/raw/exp018-qwen-json-diagnostic/*`, `exp018c-*`

**The premise was wrong, and the data said so.** Every unparseable output returned **empty content**
while consuming the full budget. From EXP-017's own token accounting: unparseable calls averaged
output 2000.0, reasoning 2000.0, **visible 0.0**; answered calls 482.7 / 403.2 / 79.5. **The JSON was
never started, not truncated** — reasoning-budget exhaustion. For contrast `gpt-oss-120b` averaged
263.6 output / 201.2 reasoning, max 709.

15-question diagnostic, three arms: baseline **2/15** parsed, strict prompt line **9/15**, native
`json_schema` **11/15**.

**EXP-018-C full run (rejected).** correctness 0.8067, coverage 0.9328, contradiction 1.0000,
**temporal 0.7368 FAIL**, **input 1141.0/question FAIL** (the schema adds ~162 tokens/call).
Unparseable 13 → 6. Recovered 8 refusals, 6 of them correct — but regressed 6 elsewhere, so
model-attributable correct stayed **94 → 94**. Fixing parsing did not buy correctness.

---

## EXP-019 — `reasoning_effort="low"` — **ADOPTED, and the submitted configuration**

**Date:** 2026-09-22/23 · **Arms:** `exp019-full-qwen-effort-low`, **`exp019-confirm`** (authoritative)

Parameter support was probed, not assumed: `reasoning_effort` is accepted by Cerebras for this model
and demonstrably effective (`none` → 0 reasoning tokens, `low` → 848, control → 2000);
`chat_template_kwargs.enable_thinking` and `enable_thinking` are rejected HTTP 400.

15-question diagnostic: baseline 2/15 parsed → `none` **15/15** → `low` **15/15**, 0 ceiling hits in
both. `low` chosen over `none` as the minimal perturbation — it constrains reasoning rather than
removing it.

### Authoritative run `exp019-confirm` (via `scripts/reproduce.sh dev`)

| Metric | Bar | Result |
|---|---|---|
| Coverage | ≥0.87 | 0.9832 |
| **Answer correctness** | **≥0.88** | **0.9076** |
| Contradiction (n=8) | ≥0.88 | 1.0000 |
| Temporal (n=19) | ≥0.88 | 0.9474 |
| Citation verbatim | ≥0.92 | 1.0000 |
| Citation support | ≥0.82 | 0.8895 |
| OOC refusal | ≥0.95 | 1.0000 |
| Fabricated / role violations | 0 / 0 | 0 / 0 |
| Role-blocked refusal | ≥0.87 | 0.9524 |
| Input / output per question | ≤1005 / ≤743 | 987.2 / 325.6 |
| p95 latency | ≤10.8 s | 1.062 s |
| Errors / 429s / retries | — | 0 / 0 / 0 |

Unparseable **0**, ceiling hits **0**, reasoning mean 262.9 / max 1566. Cost $0.00146247/question at
the listed public Cerebras rates. Smoke gate **PASS** (p95 1562.4 ms vs 10,800 ms bar).

**Equivalence.** Context hash `58b6244f379fbb58a4fa2af9` and prompt hash `e35f0e6a4496d615` verified
before the run; production and the experiment harness build byte-identical prompts on all 146
questions; the resulting answer set is **byte-identical** to `exp019-full`
(`7383a636adac4496248fec1c`). Two correctness and three citation-support verdicts still differed —
the ±0.0084 judge floor, measured a third time.

**Limits.** Development split only. The bars are scored on held-out, whose gold is withheld;
`CALIBRATION.md` records the challenge's own reference losing 0.0448 correctness and 0.0784 temporal
dev → held-out, against this submission's +0.0276 margin. One test fails knowingly: see
`DECISIONS.md` D-02 Known weakness 2.

---

# Required Analysis

The failure taxonomy, the separately-analysed contradiction and temporal slices, and the
intervention-by-category record are in the EXP-001…007 entries above. This section completes the two
remaining items the OP-05 statement asks for.

Every claim below is marked **[measured]** or **[expected, untested]**. The update pack is held back
by the reviewers, so nothing in the first subsection has been run against the real pack.

## What breaks under the update pack, and why

The published `freshness_contract.md` says the pack contains a superseding version, an amendment and
a withdrawal; that the revised corpus is supplied through `CORPUS_DIR`; that the service is stopped,
the directory replaced, and the service restarted with the same script.

**What is genuinely covered [measured]:**

- **The restart contract itself.** `test_service_restart_serves_replaced_corpus` starts the service
  against one corpus, swaps `CORPUS_DIR`, restarts, and asserts the answer changes to the new
  document. The index is rebuilt from bytes at every start and nothing is persisted, so a stale index
  cannot survive a restart.
- **Supersession and withdrawal by date.** `test_superseded_version_is_never_current` asserts that a
  superseded document is not cited as current and that its text never enters the prompt, while a
  question dated before the supersession still resolves to the old version.
  `test_withdrawal_by_end_date` covers withdrawal.
- **Byte integrity.** `test_tampered_bytes_refuse_to_index` — a document whose contents no longer
  match its manifest `sha256` causes the service to refuse to start rather than serve altered text.

**What I expect to break [expected, untested]:**

1. **Amendments that are not modelled as document-level supersession.** This is the most likely
   failure. **[measured]** `supersedes` is empty for all 34 documents in the shipped corpus, and
   version history lives *inside passage prose* ("Regulation 8 (pre-2024): … [Substituted … w.e.f.
   16-12-2024]: …"). Our `in_force()` logic works at document granularity. If the pack expresses an
   amendment as a new document that lists the old one in `supersedes`, we handle it. If it expresses
   the amendment as revised prose inside an existing document, **we will serve both states and let
   the model choose**, which is exactly the failure EXP-003 tried and failed to fix.
2. **A withdrawal expressed only in prose.** If a withdrawal notice is a new document whose
   `supersedes` names the withdrawn circular, our date logic retires it correctly. If it is only a
   sentence inside a document, nothing in code will act on it.
3. **Answers that should change but do not.** The contract requires that "a current answer must
   change when the supplied rule changes". Where the change is document-level, this follows from
   in-force filtering. Where it is prose-level, the outcome depends on which passage BM25 ranks
   first — not on any rule we enforce.
4. **The optional end-date fields.** `withdrawn_date`, `effective_until` and similar are read if
   present (`END_DATE_FIELDS` in `corpus.py`) and tested against synthetic corpora, but the shipped
   corpus uses none of them, so the real pack is their first exercise.
5. **Re-indexing cost is not a risk.** **[measured]** index build is 0.023–0.046 s for 391 passages
   with zero API cost, so re-indexing after an update is effectively free and the client can run it
   without us.

**One measured caution that generalises.** **[measured]** RBI documents in the shipped corpus all
carry the placeholder `effective_date: 2020-01-01` while their content describes 2026 directions. If
the update pack carries similarly approximate dates, date-based filtering will be working from
metadata that does not match the text — and our system trusts the metadata.

## What the system does with a document type it has never seen

Honestly: **it will try to answer, and its failure mode is silence rather than nonsense.**

Ingestion is format-agnostic in a narrow sense — the loader reads `manifest.jsonl` plus
`passages.jsonl` and treats passage text as opaque. A genuinely new document type (a board minute, an
email ruling, a spreadsheet extract, a foreign regulator's circular) that arrives in that format will
be indexed, scored by BM25, filtered by role and date, and offered to the model like anything else.
Nothing in the pipeline hard-codes SEBI or RBI structure. **[measured]** the Harbour internal policy
is already a completely different document type from the regulatory circulars — Markdown prose with
`##` headings rather than numbered regulations — and it is handled by the same path with no special
casing.

What degrades, in order of likelihood:

1. **Retrieval quality, immediately.** **[measured]** BM25 works here because the discriminating
   tokens are identifiers like "Regulation 12(1)" and "Bucket B4". A document type without that
   vocabulary — narrative minutes, correspondence — loses the signal that makes our retrieval strong,
   and we have no dense fallback (deliberately: EXP-002/005 showed the current failure is dilution,
   not vocabulary). Expect the anchor-document heuristic to weaken first.
2. **Temporal handling, silently.** Our version logic keys on `effective_date`, `supersedes` and
   `w.e.f.`-style markers. A document type that expresses time differently ("as discussed at the
   March board meeting") is invisible to it. The system will not know it is missing anything.
3. **The refusal boundary, unpredictably.** **[measured]** the answer/refuse decision rests on a BM25
   score ratio calibrated on 21 dev examples. A new document type changes the score distribution that
   threshold was fitted to, and we already know this heuristic is fragile: on `NUM_040` it produced a
   false "not permitted" for a question the requester *was* entitled to ask.

What holds regardless of document type, because it is structural rather than learned:

- **Citations stay verbatim** — quotes are copied from the shipped passage in code, so a new document
  type cannot produce a misquote. **[measured]** verbatim rate 1.000.
- **Access control still holds** — filtering is by the `role` field in the manifest, which is
  metadata, not content. An unfamiliar document with `role: legal` is withheld from an `ops` user
  exactly as a familiar one is.
- **Grounding still holds** — an answer citing no passage is refused, so an unfamiliar document
  cannot induce an ungrounded answer.

So the honest summary: on an unseen document type, the **safety properties are structural and should
survive**, while the **quality properties are empirical and should be assumed degraded until
measured**. I would not deploy against a new document class without re-running the benchmark on
questions drawn from it — and I would expect the first symptom to be over-refusal, not fabrication.

---

## Analysis tooling (not part of the submission)

`scratch/` and the root-level `scratch_analyze.py`, `scratch_metadata_scan.py` are read-only
analysis and experiment scripts used to produce the findings above. No production code path imports
them.

Most are throwaway. The exceptions are the files that define or reproduce the EXP-010…016
experimental configuration, which are committed for reproducibility:

**Configuration under test**

| file | what it defines |
|---|---|
| `scratch/query_expansion.py` | EXP-010 corpus-derived query expansion, α = 0.35 |
| `scratch/test_query_expansion.py` | its quantity / year-disambiguation tests |
| `scratch/alpha_sweep.py` | the α sweep and ablation behind the 0.35 choice |
| `scratch/exp010_service.py` | EXP-010 arm — patches `Corpus.score_all` only |
| `scratch/exp011_service.py` | EXP-011 evidence-aware prompt (rejected arm) |
| `scratch/exp012_service.py` | **EXP-012 prompt** (`SYSTEM_ABLATED`) plus the EXP-010 retrieval patch |
| `scratch/exp013_service.py` | EXP-013 model arm; imports the EXP-012 prompt rather than retyping it |
| `scratch/exp014_service.py` | EXP-014 arm with per-attempt transport instrumentation |
| `scratch/exp015_service.py` | provider-parameterised harness used by EXP-015 and EXP-016 |
| `scratch/exp013_preflight.py` | reproduces the selected-context map; asserts hash `58b6244f379fbb58a4fa2af9` |

**Run drivers**

`scratch/exp013_bench.sh`, `exp013_full.sh`, `exp014_probe.sh`, `exp014_auth.sh`, `exp015_run.sh`,
`exp016_run.sh`.

**Analyses quoted in the entries above**

`scratch/bench_select.py` (the deterministic 20-question subset), `exp010_analysis.py`,
`exp011_analysis.py`, `exp012_analysis.py`, `exp013_bench_report.py`, `exp013_compare.py`,
`exp013_failures.py`, `exp014_probe_report.py`, `exp014_failures.py`, `exp015_probe_report.py`,
`exp016_failures.py`.

Generated `.txt` / `.json` outputs under `scratch/` are not committed — they are regenerable from
the scripts above. Pre-EXP-010 prototypes (`exp005`–`exp009`, `evidence_map`, `map_*`,
`metadata_extract`, `retrieval_experiment`, `temporal_experiment`, `failure_diagnose`) remain
uncommitted throwaway tooling.

These are experiment code, not production code. Nothing in `policybook/` imports any of them, and
none of them is part of the shipped submission.
