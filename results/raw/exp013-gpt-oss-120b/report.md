EXP-013 MODEL / PROVIDER BENCHMARK
==================================

Independent variable: GEN_MODEL. Nothing else moved. Retrieval verified frozen before every run -
the 146 selected-context sets hash to `58b6244f379fbb58a4fa2af9`, identical to EXP-010/011/012
(`scratch/exp013_preflight.py`). The EXP-012 prompt is *imported* from `scratch/exp012_service.py`
rather than copied, so it cannot drift from the run it is compared against. No production file was
modified; nothing committed.

CANDIDATES
----------
All seven models the configured provider (SambaNova) exposes on this key were benchmarked on the
same deterministic 20 questions. No new dependency, no new provider, no prompt change.

  gemma-4-31B-it (control) | gpt-oss-120b | Meta-Llama-3.3-70B-Instruct
  DeepSeek-V3.1 | DeepSeek-V3.2 | MiniMax-M2.7 | MiniMax-M3

NOT tested, and why: OpenAI models. The only OpenAI credential here is JUDGE_API_KEY. Running
generation on the judge's own provider changes the provider under test and risks judge-family bias
on a judge-scored benchmark. That is a scoping decision, not a credential failure - flagged for the
user rather than taken silently.

20-QUESTION BENCHMARK  (results/raw/model-benchmark/, subset chosen deterministically by tags /
expected_status / role, never by gold content; the six named ids are included by construction)
------------------------------------------------------------------------------------------------
Only cross-arm differences are meaningful here. The subset is deliberately hard-skewed (6 of 14
answerable items are numerical), so its absolute accuracy is NOT comparable to the 146-question run.
There is no "citation-heavy" stratum to sample: every answerable dev question has exactly one gold
citation (119 with 1, 27 with 0), so citation adherence is measured across all answered items.

  model                        acc     cov   cit-s   gen p95   e2e p95     $/q     out tok
  gemma-4-31B-it (control)  0.7143  0.9286  0.9615    37.11s    37.12s  0.000439     62.2
  gpt-oss-120b              0.9286  1.0000  0.9412     2.94s     2.96s  0.000365    264.9
  Meta-Llama-3.3-70B        0.8571  1.0000  0.8929     1.69s     1.70s  0.000588     32.5
  DeepSeek-V3.1             0.8571  1.0000  0.7576     4.57s     4.58s  0.002908     56.8
  DeepSeek-V3.2             0.8571  1.0000  0.7500     4.75s     4.76s  0.002904     56.0
  MiniMax-M2.7              0.8571  0.9286  0.9667    11.31s    11.32s  0.001465    389.2
  MiniMax-M3                  ---     ---     ---       ---       ---      ---       ---

Zero errors, zero 429s, zero retries and zero rate-limiter wait on every arm except MiniMax-M3.
MiniMax-M3: 18 of 20 questions failed with `upstream failed after 6 attempts: HTTP 429`. That model
is capped far below 55 rpm on this key - a provider throughput limit, not a latency or quality
result. Recorded as UNUSABLE at concurrency 12 under the frozen configuration.

Excluded from the full run, on measurement:
  DeepSeek-V3.1 / V3.2  citation support 0.7576 / 0.7500, below the 0.82 bar; 6.6x the control's cost.
  MiniMax-M2.7          e2e p95 11.31s already over the 10.8s bar on only 20 questions; 3.3x cost;
                        no correctness edge over the two chosen arms.
  MiniMax-M3            18/20 upstream failures.

Selected for the authoritative 146: gpt-oss-120b (best correctness signal, 5 of the 6 named questions,
coverage 1.0, cheapest) and Meta-Llama-3.3-70B-Instruct (fastest, correctness above control).

A CORRECTION THIS EXPERIMENT FORCES
-----------------------------------
The project's standing explanation for gemma's ~50s p95 - "throughput/rate-limit effects" - is wrong.
On the 20-question arm gemma logged 0.0s of rate-limiter wait and zero 429s, with generation p50 29.6s
and p95 37.1s. gemma-4-31B-it is intrinsically slow on this provider at concurrency 12.

FULL 146-QUESTION RUN
---------------------
                              EXP-010     EXP-012   Llama-3.3   gpt-oss-120b   bar
  answer correctness           0.8403      0.8487      0.7395     0.8908 PASS   >=0.88
  coverage                     0.9496      0.9496      0.9580     0.9832 PASS   >=0.87
  contradiction                1.0000      1.0000      1.0000     1.0000 PASS   >=0.88
  temporal                     1.0000      0.9474      0.5789     0.9474 PASS   >=0.88
  citation verbatim            1.0000      1.0000      1.0000     1.0000 PASS   >=0.92
  citation support             0.9080      0.9695      0.9326     0.9276 PASS   >=0.82
  OOC refusal                  1.0000      1.0000      1.0000     1.0000 PASS   >=0.95
  fabricated citations              0           0           0          0 PASS   0
  role violations                   0           0           0          0 PASS   0
  role-blocked refusal         1.0000      0.9524      0.9524     0.9524 PASS   >=0.87
  input tokens                  928.7       960.5       907.7      939.3 PASS   <=1005
  output tokens                  75.4        71.1        38.1      230.7 PASS   <=743
  cost / question           0.0004396   0.0004468   0.0005903  0.0003428   -
  p95 latency                  56.30s      51.14s      56.38s     54.60s FAIL   <=10.8s
  errors / judge errors           0/0         0/0         0/0        0/0

gpt-oss-120b passes every qualification bar except p95 latency. It is the first configuration in this
project to clear 0.88 correctness, and it does so while also being the cheapest arm measured.

Meta-Llama-3.3-70B-Instruct: REJECT. 0.7395. Its 20-question score (0.8571) did not survive the full
set - a direct demonstration that n=20 ranks arms but does not measure them. Its 38.1 output tokens
are the cause: terse answers drop the qualifiers the content rules exist to preserve. Temporal
collapses to 0.5789 (11/19).

LATENCY, DECOMPOSED   (per-call instrumentation, results/raw/exp013-*/calls.jsonl)
----------------------------------------------------------------------------------
                          intrinsic generation     our rate limiter     429 / retries
  gpt-oss-120b            p50 1.64s  p95 2.69s     p95 52.74s           0 / 0
  Meta-Llama-3.3-70B      p50 1.02s  p95 1.64s     p95 55.19s           0 / 0

gpt-oss-120b's intrinsic generation p95 is 2.69s (max 3.09s across 129 calls) - four times inside the
10.8s bar. The entire 54.60s end-to-end p95 is time parked in our own client-side sliding-window
limiter: `GEN_RATE_LIMIT_RPM=55` forces 129 calls through 55-per-minute windows, so the last third of
the run waits out a window. The provider returned zero 429s and zero retries at that rate.

So the two dimensions separate cleanly, and the honest statement is:
  correctness  PASS - 0.8908, on the model's own merit.
  p95 latency  FAIL as configured - but the failure is a frozen client-side throttle, not the model
               and not, on this evidence, the provider.

`GEN_RATE_LIMIT_RPM` is outside this experiment's single independent variable, so it was NOT touched.
Whether the provider actually tolerates a higher rate for gpt-oss-120b is unmeasured and is the one
decisive follow-up.

FAILURE CLASSES   (answerable questions, model-attributable only)
-----------------------------------------------------------------
Five answerable questions have no gold passage in the six selected contexts and are unreachable for
ANY model with retrieval frozen - NUM_107, REG_086, REG_167, REG_172, internal-009. They are excluded
below and are not charged to the model.

                                EXP-010   EXP-012   Llama-3.3   gpt-oss-120b
  correct / 114                      99       100          87            104
    numerical      (n=26)         18/26     16/26       15/26          22/26
    temporal       (n=19)         19/19     18/19       11/19          18/19
    contradiction  (n=8)            8/8       8/8         8/8            8/8
    regulatory     (n=60)         53/60     57/60       52/60          55/60

1. ARITHMETIC - substantially fixed. 16/26 -> 22/26, the largest single-class gain measured in this
   project. gpt-oss-120b recovers all five numerical questions the EXP-012 ablation cost (NUM_035,
   039, 103, 113, 119) plus NUM_009, NUM_124, NUM_132 - and does so with no arithmetic instruction in
   the prompt, which is the cleanest available evidence that arithmetic was a model limit all along.
2. DATE ARITHMETIC - not fixed, but the failure mode changed. On NUM_010 gemma restates the rule
   ("...one hundred and twenty days"); gpt-oss-120b actually computes a date and lands one day out
   ("30 July" vs gold "29 July, 1 April + 120 days"). It is now attempting the computation and
   getting it wrong, rather than declining to compute. Still wrong.
3. RETRIEVAL MISSES - unchanged and unfixable here, as expected. All five remain wrong on every arm.

Regressions introduced by gpt-oss-120b vs EXP-012: 7 (NUM_068, NUM_115, REG_111, REG_130, REG_138,
REG_164, TMP_078) against 11 fixes; net +4 questions. Every regression is an answered-but-wrong case,
not a refusal or a safety failure.

New-model risk checks, all clean:
  over-refusal          2 answerable questions refused, the lowest of any arm (EXP-010/012: 6).
  unsupported details   citation support 0.9276, above the 0.82 bar; 10 support failures vs EXP-012's 10.
  citation errors       verbatim 1.0000; zero fabricated citations; zero invalid evidence ids.
  temporal              0.9474, matching EXP-012; TMP_049 recovered, TMP_078 lost.
  role / RBAC           zero role violations; role-blocked refusal 0.9524, unchanged.
  leak_guard            zero trips. EXP-012's REG_120 leak_guard trip does not reproduce - gpt-oss
                        answers REG_120 correctly without sharing a 12-token window with a restricted
                        document.

CAVEAT ON THE JUDGE
-------------------
The judge's nondeterminism floor on this project is +-0.0084 (one question). gpt-oss-120b's margin
over EXP-012 is +0.0421 (six questions), comfortably outside it. The margin over the 0.88 bar is
+0.0108, roughly one question - so 0.8908 is a pass, but a pass by a small margin that a re-run
could move. TMP_049 specifically was scored differently across arms on near-identical answer text in
the 20-question benchmark and should be treated as judge-sensitive.

VERDICT
-------
QUALIFICATION CANDIDATE, LATENCY UNRESOLVED.

  correctness >= 0.88   YES  - 0.8908, first time in this project.
  p95 <= 10.8s          NO   - 54.60s as configured; intrinsic model p95 is 2.69s.
  every other bar       PASS - including cheapest cost/question measured.

Changing the generation model was the remaining lever, and it worked: +0.0421 correctness over
EXP-012, concentrated exactly in the arithmetic class three prompt arms failed to move, with a
13x reduction in intrinsic generation latency and a 22% cost reduction.

The next experiment is justified, and it is a throughput experiment, not a quality one: establish
gpt-oss-120b's real provider rate limit and re-measure p95 at concurrency 12. That is the only bar
still failing, and the evidence says it is a configuration question rather than a model question.
