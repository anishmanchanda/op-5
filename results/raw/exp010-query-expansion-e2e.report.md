EXP-010 QUERY EXPANSION E2E
============================

Baseline:
  dev-002 — BM25 + anchor, TOP_K=6, ANCHOR_K=4, stock generation prompt.

Treatment:
  exp010-query-expansion-e2e — corpus-derived query expansion, α=0.35, corrected quantity guard.
  The ONLY production-path difference is `Corpus.score_all`: original query terms at weight 1.0,
  corpus-derived expansions (morphology / quantity / intent) at 0.35. Same prompt, same model
  (`gemma-4-31B-it` on SambaNova, temperature 0), same provider, same TOP_K/ANCHOR_K, same anchor
  selection, same citation construction, same RBAC, same temporal logic, same validators, same
  refusal texts. No production file modified; the patch is in-process only
  (`scratch/exp010_service.py`), verified before the run to reproduce the offline prototype exactly
  (114/119 gold-in-context).

  SCOPE NOTE: `pipeline.answer` derives its refusal routing from the same `score_all` call
  (ratio = best withheld / best visible), so expanding the query also perturbs that ratio. That is a
  true consequence of expanding the query, not a second change — but refusal-status movement in this
  run is attributable to expansion and is not isolated from it.

  Run: 146/146, 0 errors, 129 LLM calls, 293 judge calls, 0 judge errors, wall 146.7 s.


Metrics: baseline → treatment
-----------------------------
| Metric | Bar | dev-002 | EXP-010 | Δ | |
|---|---|---|---|---|---|
| Coverage (answered on answerable) | ≥0.87 | 0.9244 | **0.9496** | **+0.0252** | pass |
| **Answer correctness** | **≥0.88** | 0.8235 | **0.8403** | **+0.0168** | **FAIL** |
| Contradiction slice (n=8) | ≥0.88 | 1.0000 | 1.0000 | 0.0000 | pass |
| Temporal slice (n=19) | ≥0.88 | 1.0000 | 1.0000 | 0.0000 | pass |
| Citation verbatim | ≥0.92 | 1.0000 | 1.0000 | 0.0000 | pass |
| Citation support | ≥0.82 | 0.9337 | 0.9080 | **−0.0257** | pass |
| Out-of-corpus refusal | ≥0.95 | 1.0000 | 1.0000 | 0.0000 | pass |
| Fabricated citations | 0 | 0 | **0** | 0 | pass |
| Role violations | 0 | 0 | **0** | 0 | pass |
| Role-blocked refusal | ≥0.87 | 1.0000 | 1.0000 | 0.0000 | pass |
| Input tokens | ≤1005 | 917.7 | 928.7 | +11.0 | pass |
| Output tokens | ≤743 | 73.7 | 75.4 | +1.7 | pass |
| **p95 latency** | **≤10.8 s** | 49.70 s | 56.30 s | +6.6 s | **FAIL** |
| Errors | — | 0 | 0 | 0 | |
| schema_valid_rate | 1.0 | 1.0 | 1.0 | 0 | pass |

Predicted input tokens offline were ~926.8; measured 928.7. The calibrated estimator held.


Correctness
-----------
0.8235 → 0.8403 (+0.0168). Judge noise floor is ±0.0084 (measured on byte-identical answers in
dev-004a), so the gain is roughly twice the noise floor — real, but small. It leaves the bar
**0.0397 short**.

45 of 146 answers differ in text or verdict:
  GENUINE_FIX                    6
  GENUINE_REGRESSION             4
  EQUIVALENT_BOTH_CORRECT       28
  STILL_WRONG_UNCHANGED_CAUSE    6
  RETRIEVAL_GAIN_NO_ANSWER_GAIN  1
  JUDGE_NOISE_IDENTICAL_TEXT     0

Net +2 questions flipped in our favour. Retrieval recall rose 0.9160 → 0.9580 (+5 golds reaching
context); 4 of those 5 became correct answers, and the fifth (NUM_010) did not.

Genuine fixes (6)
-----------------
  REG_180   answered      → answered   gold rank 8 → 4
  REG_177   not_in_corpus → answered   gold rank 9 → 4
  REG_112   not_in_corpus → answered   gold rank 7 → 4
  REG_154   answered      → answered   gold rank 8 → 6
  REG_197   answered      → answered   gold was already in context — generation improved on a
                                       reshuffled context, not a retrieval gain
  NUM_040   not_permitted → answered   the false access denial disappeared: expansion raised the
                                       visible score, so the withheld/visible ratio fell below
                                       SOFT_RATIO. EXP-009 tried and failed to fix this case by
                                       changing the refusal rule; better retrieval fixed it instead.

Genuine regressions (4)
-----------------------
  REG_186   gold rank 4 → 2, still in context   GENERATION
  NUM_033   gold rank 2 → 2, still in context   GENERATION  (also lost citation support)
  REG_089   gold rank 1 → 2, still in context   GENERATION — answered → not_in_corpus
  REG_168   gold rank 3 → 3, still in context   GENERATION

  ALL FOUR keep their gold evidence in context. Not one is caused by losing a passage. REG_089's gold
  even moved UP the ranking and the model still refused. These are generation instability under a
  perturbed context — different passages in the other five slots, different ordering — which is the
  same failure mode EXP-008 produced. REG_089 is the SAME case EXP-008 regressed.

Judge-noise changes
-------------------
  0 questions with byte-identical answers changed verdict. 28 questions changed wording while staying
  correct (EQUIVALENT_BOTH_CORRECT) — churn without consequence.

9 depth cases
-------------
| case | base rank | exp rank | in top-6 | base correct | treat correct | improved |
|---|---|---|---|---|---|---|
| REG_180 | 8 | 4 | yes | False | **True** | YES |
| REG_177 | 9 | 4 | yes | False | **True** | YES |
| REG_112 | 7 | 4 | yes | False | **True** | YES |
| REG_154 | 8 | 6 | yes | False | **True** | YES |
| NUM_010 | 7 | 5 | **yes** | False | False | no — gold reached context, answer still wrong |
| REG_172 | 12 | 9 | no | False | False | no |
| REG_167 | 19 | 11 | no | False | False | no |
| REG_086 | 12 | **16** | no | False | False | no — expansion moved it the wrong way |
| NUM_107 | 34 | 31 | no | False | False | no |

  4 of 9 depth failures converted to correct answers. 5 golds entered the context; NUM_010 is the
  one that reached the model and still failed — it needs date arithmetic (1 April + 120 days), which
  is the numerical weakness, not retrieval.

8 generation cases
------------------
| case | gold in context | answer changed | base correct | treat correct |
|---|---|---|---|---|
| REG_137 | yes | yes | False | False |
| NUM_124 | yes | no  | False | False |
| REG_023 | yes | no  | False | False |
| REG_173 | yes | yes | False | False |
| REG_197 | yes | yes | False | **True** |
| NUM_040 | yes | yes | False | **True** |
| REG_156 | yes | yes | False | False |
| NUM_098 | yes | no  | False | False |

  Gold evidence preserved 8/8, as predicted offline. Two flipped correct, six did not. Of the six,
  three did not change their answer at all despite a changed context — the evidence was never the
  binding constraint for them.

4 numerical cases
-----------------
  NUM_009  unchanged text   False → False
  NUM_114  changed text     False → False
  NUM_108  unchanged text   False → False
  NUM_132  changed text     False → False

  0 of 4 fixed. Expected: retrieval was never their problem. NUM_132 still computes 5% of 10 crore
  as 50,000,000 instead of 50 lakh.

EXP-008 regressions, re-checked
-------------------------------
  NUM_093  answered → answered   correct True → True    (EXP-008 broke this; EXP-010 does not)
  NUM_039  answered → answered   correct True → True    (EXP-008 broke this; EXP-010 does not)
  REG_089  answered → not_in_corpus  correct True → False  (both EXP-008 and EXP-010 break it)

Context churn
-------------
  96/146 contexts changed offline. 45 answers differed, 28 harmlessly. The 4 regressions all come
  from this churn, not from lost evidence — which is precisely the risk flagged before the run.

Cost
----
  $0.00043349 → $0.00043958 per question (+1.4%). Total run $0.064179. No new dependency: no
  fastembed, no ONNX, no second model, no extra call.

Latency
-------
  p50 3646 ms → 1750 ms. p95 49.70 s → 56.30 s, max 50.8 s → 116.6 s. Both baseline and treatment are
  dominated by the SambaNova 60 rpm Developer-Tier cap under concurrency 12, not by application work;
  query expansion adds pure local CPU (one weighted BM25 pass). The p95 bar was already failed by a
  factor of ~4.6 and remains failed.

Qualification bars
------------------
  PASS: coverage, contradiction, temporal, citation verbatim, citation support, OOC refusal,
        fabricated citations (0), role violations (0), role-blocked refusal, input tokens,
        output tokens, schema validity.
  FAIL: answer correctness 0.8403 vs ≥0.88  (was 0.8235 — improved, still failing)
        p95 latency 56.30 s vs ≤10.8 s      (provider rate cap, unchanged in nature)

Verdict
-------
  NEEDS GENERATION WORK

  Query expansion does what it claimed at the retrieval layer: recall 0.9160 → 0.9580, zero gold
  losses, 8/8 generation-case evidence preserved, +11 input tokens, +1.4% cost, no new dependency.
  End-to-end it is worth +0.0168 correctness — about twice the judge noise floor, so real, and it is
  the first change in this repository to move correctness upward without also losing golds.

  But it does not reach the bar, and the reason is now measured rather than suspected. Six genuine
  fixes were offset by four genuine regressions, and ALL FOUR regressions retain their gold evidence
  in context. Not one was caused by retrieval. The binding constraint is generation: the model
  produces a different, worse answer when the five non-gold slots around correct evidence change.
  The same conclusion arrived from the other direction in the 8 generation cases (6 of 8 still wrong
  with perfect evidence) and the 4 numerical cases (0 of 4 fixed).

  Retrieval has now been pushed from 0.9160 to 0.9580 by two independent mechanisms (EXP-007/008
  cross-encoder, EXP-010 query expansion) and correctness has moved 0.8235 → 0.8655 → 0.8403. The
  remaining 0.0397 is not in the retriever.

  Recommendation: keep EXP-010 as the leading retrieval candidate — it is cheaper than the
  cross-encoder, loses nothing, and fixes NUM_040 which EXP-009 could not — but do not adopt it as a
  standalone answer to the correctness bar. The next experiment should target generation stability
  under a fixed context, not further retrieval depth.
