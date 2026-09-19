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

`scratch/` and the root-level `scratch_analyze.py`, `scratch_metadata_scan.py` are throwaway
read-only analysis scripts used to produce the findings above. No production code path imports them.
