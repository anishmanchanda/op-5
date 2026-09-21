EXP-012 ABLATED EVIDENCE-AWARE GENERATION
==========================================

Retrieval frozen and verified: the selected-context map for all 146 questions hashes identically to
EXP-010 and EXP-011 (`58b6244f379fbb58a4fa2af9`). Only the generation prompt changed.

Ablation of EXP-011.
  KEPT    grounding, relevance, qualifiers, exceptions, amendment grounding, evidence-id
          discipline, conciseness.
  REMOVED the AS_OF section, the anti-refusal rule, the explicit-arithmetic rule.
  ADDED   nothing to compensate.

Two things retained from the PRODUCTION prompt, and why (neither is an addition to the baseline):
  - the conflict rule ("if evidence conflicts, say which governs and why"). Not on the brief's keep
    list, but also not on its remove list, and it is in the production prompt dev-002 and EXP-010
    both ran. It is the only thing holding the contradiction slice (n=8) at 1.000, where one miss
    scores 0.875 and fails the bar.
  - the plain "if the evidence does not state what is asked, return not_found" line: that is the
    production status contract, not anti-refusal language.

Pre-flight predicted 965.3 input tokens against the ≤1005 bar (39.7 margin, vs EXP-011's 14.4).
Measured 960.5. Run: 146/146, 0 errors, 129 LLM calls, 293 judge calls, 0 judge errors.

Metrics
-------
| Metric | Bar | dev-002 | EXP-010 | EXP-011 | **EXP-012** | Δ vs EXP-010 | |
|---|---|---|---|---|---|---|---|
| Coverage | ≥0.87 | 0.9244 | 0.9496 | 0.8655 | **0.9496** | 0.0000 | pass |
| **Answer correctness** | **≥0.88** | 0.8235 | 0.8403 | 0.7899 | **0.8487** | **+0.0084** | **FAIL** |
| Contradiction (n=8) | ≥0.88 | 1.0000 | 1.0000 | 1.0000 | **1.0000** | 0.0000 | pass |
| Temporal (n=19) | ≥0.88 | 1.0000 | 1.0000 | 0.6842 | **0.9474** | −0.0526 | pass |
| Citation verbatim | ≥0.92 | 1.0000 | 1.0000 | 1.0000 | **1.0000** | 0.0000 | pass |
| Citation support | ≥0.82 | 0.9337 | 0.9080 | 0.9574 | **0.9695** | +0.0615 | pass |
| OOC refusal | ≥0.95 | 1.0000 | 1.0000 | 1.0000 | **1.0000** | 0.0000 | pass |
| Fabricated citations | 0 | 0 | 0 | 0 | **0** | 0 | pass |
| Role violations | 0 | 0 | 0 | 0 | **0** | 0 | pass |
| Role-blocked refusal | ≥0.87 | 1.0000 | 1.0000 | 0.9524 | 0.9524 | −0.0476 | pass |
| Input tokens | ≤1005 | 917.7 | 928.7 | 990.6 | **960.5** | +31.8 | pass |
| Output tokens | ≤743 | 73.7 | 75.4 | 65.8 | **71.1** | −4.3 | pass |
| p95 latency | ≤10.8 s | 49.70 s | 56.30 s | 51.32 s | 51.14 s | −5.16 s | FAIL |
| Errors | — | 0 | 0 | 0 | **0** | 0 | |
| Cost / question | — | $0.00043349 | $0.00043958 | $0.00045208 | **$0.00044675** | +1.6% | |

Correctness 0.8487 is the best measured on this project. It is still 0.0313 below the bar — about
five more questions (0.88 × 146 = 128.5 correct needed; 0.8487 × 146 ≈ 123.9).

Changed-answer analysis (vs EXP-010)
------------------------------------
115 of 146 answers changed.
  EQUIVALENT_BOTH_CORRECT  90
  GENUINE_FIX               9
  GENUINE_REGRESSION        8
  STILL_WRONG               8
  JUDGE_NOISE               0

Net +1 question. The aggregate gain of +0.0084 is EXACTLY the measured judge-noise floor
(±0.0084, from dev-004a on byte-identical answers). On the aggregate alone this is not a material
improvement over EXP-010, and it must not be reported as one.

THE ABLATION ACHIEVED EVERY ONE OF ITS STATED TARGETS
-----------------------------------------------------
  Refusal check — PASSED. EXP-011's 12 new answerable refusals are gone: answered → refused is now
    3 (EXP-011: 12), refused → answered is 4. Coverage returned to 0.9496, exactly EXP-010's value.
    Removing the anti-refusal rule reduced refusals; keeping it had increased them.
  Temporal check — PASSED. 0.6842 → 0.9474, one case lost (TMP_049) versus EXP-011's six. Not
    exposing AS_OF recovered almost all of the collapse, confirming EXP-011's diagnosis.
  Numerical check — PARTIALLY passed. EXP-011's two numerical refusal regressions (NUM_009,
    NUM_108) are gone, and NUM_108 is now correct. But see below.
  Content rules — BEST RESULT YET. 4 of the 8 generation failures fixed (REG_137, REG_173, REG_156,
    NUM_098) versus 3 in EXP-011 and 2 in EXP-010. ALL FOUR EXP-010 regressions recovered, including
    REG_089, which EXP-011 could not fix. Citation support reached 0.9695, the best of any run.

WHY THE NET GAIN IS STILL ONLY ONE QUESTION
-------------------------------------------
  9 genuine fixes:
    REG_137, REG_173, REG_156, NUM_098   (generation-failure class)
    REG_186, NUM_033, REG_089, REG_168   (all four EXP-010 regressions)
    NUM_108                              (numerical)

  8 genuine regressions — FIVE OF THEM NUMERICAL:
    NUM_103  answered → answered, wrong
    NUM_113  answered → not_in_corpus
    NUM_119  answered → answered, wrong
    NUM_035  answered → answered, wrong
    NUM_039  answered → not_permitted
    TMP_049  answered → answered, wrong
    REG_148  answered → answered, wrong
    REG_120  answered → not_permitted  (see below)

  Removing the explicit-arithmetic rule cost five numerical questions and bought one. That is the
  mirror image of EXP-011, where including it cost two and bought none. Neither presence nor absence
  of an arithmetic instruction produces reliable arithmetic from this model; it just moves which
  numerical questions happen to come out right.

  REG_120 is a new failure mode worth recording: the leak_guard fired for the first time in any run.
  The more detailed answer the content rules produce shared a 12-token window with a document above
  the requester's role, so the pipeline failed closed and returned not_permitted on an answerable
  question. No role violation occurred — the guard did its job — but it is a real interaction
  between "preserve every qualifier" and the deterministic role check, and it is what moved
  role-blocked refusal from 1.000 to 0.9524.

8 generation failures
---------------------
| case | EXP-010 | EXP-012 | evidence present | outcome |
|---|---|---|---|---|
| REG_137 | answered, wrong | answered, **correct** | yes | **FIXED** |
| REG_173 | answered, wrong | answered, **correct** | yes | **FIXED** |
| REG_156 | answered, wrong | answered, **correct** | yes | **FIXED** |
| NUM_098 | not_in_corpus | answered, **correct** | yes | **FIXED** |
| NUM_124 | not_in_corpus | answered, wrong | yes | unchanged |
| REG_023 | answered, wrong | answered, wrong | yes | unchanged |
| REG_197 | answered, correct | answered, correct | yes | held |
| NUM_040 | answered, correct | answered, correct | yes | held |

  4 of 8 fixed, 0 regressed. This class is now half solved by prompting alone.

EXP-010's 4 generation regressions
----------------------------------
  REG_186  dev-002 True, EXP-010 False, **EXP-012 True**   recovered
  NUM_033  dev-002 True, EXP-010 False, **EXP-012 True**   recovered
  REG_089  dev-002 True, EXP-010 False, **EXP-012 True**   recovered (EXP-011 could not)
  REG_168  dev-002 True, EXP-010 False, **EXP-012 True**   recovered

  4 of 4. The content rules fully neutralise EXP-010's context-perturbation sensitivity.

4 numerical failures
--------------------
  NUM_009  answered → answered   False → False
  NUM_114  answered → answered   False → False
  NUM_108  answered → answered   False → **True**   (fixed)
  NUM_132  answered → answered   False → False

  1 of 4 fixed, no refusal regressions among these four — but five OTHER numerical questions
  regressed. Numerical net: −4.

9 depth failures (retrieval frozen)
-----------------------------------
| case | gold in context | EXP-010 | EXP-012 | remaining cause |
|---|---|---|---|---|
| REG_180 | yes | correct | correct | — |
| REG_177 | yes | correct | correct | — |
| REG_112 | yes | correct | correct | — (EXP-011 lost this; EXP-012 holds it) |
| REG_154 | yes | correct | correct | — |
| NUM_010 | yes | wrong | wrong | GENERATION (date arithmetic) |
| REG_086 | no | wrong | wrong | RETRIEVAL |
| NUM_107 | no | wrong | wrong | RETRIEVAL |
| REG_167 | no | wrong | wrong | RETRIEVAL |
| REG_172 | no | wrong | wrong | RETRIEVAL |

  All four EXP-010 recoveries held. The remaining five split 1 generation / 4 retrieval, unchanged.

Verdict
-------
  REJECT / MOVE TO MODEL EXPERIMENT

  This is the best arm measured — correctness 0.8487, citation support 0.9695, coverage restored to
  0.9496, every bar except correctness and latency satisfied, and 39.7 tokens of budget headroom.
  Against dev-002 it is +0.0252, three times the noise floor and a real gain. It is also the most
  targeted prompt in the series: every one of its design goals was met, and the two mechanisms
  EXP-011 got wrong were correctly identified and removed.

  It still fails the decision rule. Against EXP-010, the arm this experiment was designed to improve,
  correctness moved +0.0084 — exactly the judge-noise floor, and 9 fixes against 8 regressions. That
  is not a material improvement, and calling it one because individual cases look good is precisely
  the error the brief warned against.

  The structural reading across three generation arms at frozen retrieval:

      EXP-010 (stock prompt)          0.8403
      EXP-011 (full evidence-aware)   0.7899
      EXP-012 (ablated)               0.8487

  Prompt engineering has moved end-to-end correctness by at most one net question above EXP-010,
  while moving 115 of 146 answers. The prompt reliably fixes the class it targets — the
  generation-failure class went 2/8 → 3/8 → 4/8 fixed, and all four context-perturbation
  regressions are gone — and then loses the gain in a class it does not control. Five of the eight
  regressions are numerical, and EXP-011 already demonstrated that adding an arithmetic instruction
  does not fix numerical questions either (0/4 fixed there, 2 made worse). Both directions have now
  been measured.

  Even the best unmeasured combination does not reach the bar. Restoring the arithmetic rule on top
  of EXP-012, if it recovered all five numerical regressions and cost back only NUM_108, would give
  0.8487 + 4/146 ≈ 0.876 — still short of 0.88, and EXP-011's numerical result argues it would not
  recover them at all. The remaining gap of roughly five questions is concentrated in arithmetic,
  date arithmetic and four retrieval misses, none of which a prompt has been able to move.

  Recommendation: stop prompt work and move to the model experiment. Carry EXP-012's prompt and
  EXP-010's retrieval forward as the configuration to test the new model against — they are the best
  measured components, and the residual failures (arithmetic, date arithmetic) are exactly the class
  where a stronger model is the plausible lever. Two items to watch when re-measuring: the REG_120
  leak_guard interaction, and TMP_049.
