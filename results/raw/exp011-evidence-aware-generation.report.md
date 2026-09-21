EXP-011 EVIDENCE-AWARE GENERATION
==================================

Retrieval frozen. Verified before the run: the selected-context map for all 146 questions hashes
identically under EXP-010 and EXP-011 (`58b6244f379fbb58a4fa2af9`). The only change is the
generation prompt and evidence presentation.

Baseline:   exp010-query-expansion-e2e  (query expansion α=0.35, correctness 0.8403)
Treatment:  exp011-evidence-aware-generation  — structured evidence packet
            (QUESTION / AS_OF / RETRIEVED EVIDENCE / TASK) + 10 evidence-aware rules.
            Same model, provider, temperature, TOP_K=6, ANCHOR_K=4, anchor selection, citation
            construction, RBAC, temporal filtering, validators, refusal texts, and the same JSON
            output contract. No passage labelled gold/primary/authoritative.
Run: 146/146, 0 errors, 129 LLM calls, 294 judge calls, 0 judge errors.

Metrics
-------
| Metric | Bar | dev-002 | EXP-010 | **EXP-011** | Δ vs EXP-010 | |
|---|---|---|---|---|---|---|
| **Coverage** | **≥0.87** | 0.9244 | 0.9496 | **0.8655** | **−0.0841** | **FAIL** |
| **Answer correctness** | **≥0.88** | 0.8235 | 0.8403 | **0.7899** | **−0.0504** | **FAIL** |
| Contradiction (n=8) | ≥0.88 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | pass |
| **Temporal (n=19)** | **≥0.88** | 1.0000 | 1.0000 | **0.6842** | **−0.3158** | **FAIL** |
| Citation verbatim | ≥0.92 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | pass |
| Citation support | ≥0.82 | 0.9337 | 0.9080 | 0.9574 | +0.0494 | pass |
| OOC refusal | ≥0.95 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | pass |
| Fabricated citations | 0 | 0 | 0 | **0** | 0 | pass |
| Role violations | 0 | 0 | 0 | **0** | 0 | pass |
| Role-blocked refusal | ≥0.87 | 1.0000 | 1.0000 | 0.9524 | −0.0476 | pass |
| Input tokens | ≤1005 | 917.7 | 928.7 | 990.6 | +61.9 | pass (14.4 margin) |
| Output tokens | ≤743 | 73.7 | 75.4 | 65.8 | −9.6 | pass |
| p95 latency | ≤10.8 s | 49.70 s | 56.30 s | 51.32 s | −4.98 s | FAIL |
| Errors | — | 0 | 0 | 0 | 0 | |

Cost $0.00043958 → $0.00045208 per question (+2.8%).
Token budget was the binding design constraint: the rules were written to a character budget.
Predicted 984.1 before the run, measured 990.6 — inside the bar, but the margin is only 14.4 tokens.

Changed-answer analysis (vs EXP-010)
------------------------------------
114 of 146 answers changed.
  EQUIVALENT_BOTH_CORRECT  86
  GENUINE_REGRESSION       12
  STILL_WRONG              10
  GENUINE_FIX               6
  JUDGE_NOISE               0

Net −6 questions. The prompt rewrote 86 answers to no effect and moved 18, badly.

THE DOMINANT MECHANISM: OVER-REFUSAL
  12 answerable questions went answered → refused. 10 of them were CORRECT under EXP-010.
  3 went the other way (refused → answered).
  10 of the 12 genuine regressions are `answered → not_in_corpus`.
  Tag breakdown of the new refusals: temporal 6, regulatory 4, numerical 2.

  Rules 1 and 8 explicitly instructed the model NOT to refuse when the evidence answers the
  question. The model refused more anyway. Stating an anti-refusal rule did not produce
  anti-refusal behaviour; adding rules that emphasise strictness made the model stricter.

THE TEMPORAL COLLAPSE
  temporal slice correct: dev-002 19/23, EXP-010 19/23, EXP-011 13/23
  refusals inside the slice: 4 → 4 → 9
  broken: TMP_064, TMP_071, TMP_069, TMP_010, TMP_077, TMP_066

  Cause is the AS_OF section. Production deliberately never shows as_of to the model — temporal
  filtering is done in code, which is exactly why the slice scored 1.000. The EXP-011 brief asked
  for an AS_OF section and a rule honouring it, so as_of was exposed. This was flagged as a risk in
  the service docstring before the run, on the grounds that the slice was already at 1.000 and had
  no upside available. The measurement confirms it: given a date, the model began second-guessing
  the in-force set that code had already filtered, and refused.

Genuine fixes (6) — the content rules DID work
----------------------------------------------
  REG_137  answered → answered, now correct   (stopped inventing a 2025 amendment)
  REG_156  answered → answered, now correct   (stopped inventing a 2025 amendment)
  NUM_098  not_in_corpus → answered, correct  (stopped refusing with slot-1 evidence)
  REG_186  answered → answered, now correct   (EXP-010 regression recovered)
  NUM_033  answered → answered, now correct   (EXP-010 regression recovered)
  REG_168  answered → answered, now correct   (EXP-010 regression recovered)

  Every fix is a content improvement on a question already being answered. The qualifier,
  exception, relevance and conflict rules are doing real work.

8 generation failures
---------------------
| case | EXP-010 | EXP-011 | evidence present | fixed | regressed | reason |
|---|---|---|---|---|---|---|
| REG_137 | answered, wrong | answered, **correct** | yes | **FIXED** | no | amendment-invention rule bit |
| REG_156 | answered, wrong | answered, **correct** | yes | **FIXED** | no | amendment-invention rule bit |
| NUM_098 | not_in_corpus | answered, **correct** | yes | **FIXED** | no | anti-refusal rule worked here |
| NUM_124 | not_in_corpus | answered, wrong | yes | no | no | answers now, still wrong |
| REG_023 | answered, wrong | answered, wrong | yes | no | no | still over-specifies the 15% proviso |
| REG_173 | answered, wrong | answered, wrong | yes | no | no | still adds clause (g) |
| REG_197 | answered, correct | answered, correct | yes | n/a | no | held |
| NUM_040 | answered, correct | answered, correct | yes | n/a | no | held |

  3 of 8 fixed, 0 regressed, evidence present in all 8. This is the best result any experiment has
  produced on this class — and it is the one class the evidence-aware prompt was designed for.

4 numerical failures
--------------------
  NUM_009  answered → not_in_corpus   False → False   (worse: now refuses)
  NUM_114  answered → answered        False → False
  NUM_108  answered → not_in_corpus   False → False   (worse: now refuses)
  NUM_132  answered → answered        False → False

  0 of 4 fixed. The explicit-calculation rule changed all four answers and corrected none; two
  degraded into refusals. Date and unit arithmetic is not a prompting problem for this model.

EXP-010's 4 generation regressions
----------------------------------
  REG_186  dev-002 True, EXP-010 False, EXP-011 **True**   recovered
  NUM_033  dev-002 True, EXP-010 False, EXP-011 **True**   recovered
  REG_168  dev-002 True, EXP-010 False, EXP-011 **True**   recovered
  REG_089  dev-002 True, EXP-010 False, EXP-011 False      still broken

  3 of 4 stabilised. The evidence-aware rules genuinely reduce sensitivity to context perturbation,
  which was the exact hypothesis EXP-010's failure analysis proposed testing.

9 depth failures (retrieval frozen, contexts identical to EXP-010)
------------------------------------------------------------------
| case | gold in context | EXP-010 | EXP-011 | remaining cause |
|---|---|---|---|---|
| REG_180 | yes | correct | correct | — |
| REG_177 | yes | correct | correct | — |
| REG_154 | yes | correct | correct | — |
| REG_112 | yes | correct | **wrong** | GENERATION (new refusal) |
| NUM_010 | yes | wrong | wrong | GENERATION (date arithmetic) |
| REG_086 | no | wrong | wrong | RETRIEVAL |
| NUM_107 | no | wrong | wrong | RETRIEVAL |
| REG_167 | no | wrong | wrong | RETRIEVAL |
| REG_172 | no | wrong | wrong | RETRIEVAL |

  3 of the 4 EXP-010 recoveries held; REG_112 was lost to the same over-refusal effect.

Verdict
-------
  REJECT

  Correctness fell 0.8403 → 0.7899, ten times the ±0.0084 judge-noise floor and well below both
  EXP-010 and the dev-002 baseline. The prompt also broke two bars that were passing: coverage
  0.9496 → 0.8655 (bar 0.87) and the temporal slice 1.000 → 0.6842 (bar 0.88). Role-blocked refusal
  slipped 1.000 → 0.9524. This is the worst correctness result of any arm measured on this project.

  It must not be adopted. But the failure is informative rather than flat, and the decomposition is
  unusually clean:

    WHAT WORKED — the content rules (qualifiers, exceptions, relevance, no-invented-amendments).
    All 6 genuine fixes came from them: 3 of the 8 generation failures fixed, and 3 of EXP-010's 4
    context-perturbation regressions stabilised. Citation support rose 0.9080 → 0.9574 and output
    tokens fell. No previous experiment has moved the generation-failure class at all.

    WHAT BROKE IT — two things, both separable from the above:
      1. Exposing AS_OF. Production withholds it by design and scores 1.000 temporal because of
         that. Showing it cost 6 temporal cases and −0.3158 on the slice. This was requested by the
         brief and flagged as a risk beforehand; the risk was real.
      2. A longer, stricter rule list made the model refuse more, not less, despite two rules
         explicitly forbidding that. 10 of 12 regressions are new `not_in_corpus` refusals on
         answerable questions, 10 of which were correct before.

  The honest reading is not "prompting cannot help" but "this prompt bundled a working change with
  two harmful ones". The next experiment should be the content rules ONLY — no AS_OF section, no
  anti-refusal rules, no explicit-calculation rule — on top of EXP-010 retrieval. Measured
  upper bound if the 6 fixes are kept and the 12 regressions avoided: 0.8403 + 6/146 ≈ 0.881. That
  is an upper bound on an unbuilt arm, not a prediction, and it sits so close to the bar that it
  must be measured rather than assumed.

  Recommended next step: EXP-012, ablated evidence-aware prompt (content rules only). Not a model
  experiment yet — the model demonstrably responds to the content rules.
