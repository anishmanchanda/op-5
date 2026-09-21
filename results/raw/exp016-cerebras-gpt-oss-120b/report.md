EXP-016 — Cerebras gpt-oss-120b
===============================

    Correctness:    0.8908   (bar >= 0.88)    PASS
    p95:            1.61s    (bar <= 10.8s)   PASS
    Qualification:  PASS — QUALIFICATION CANDIDATE

Every required bar passes. This is the first configuration in the project to clear both.

1. CEREBRAS CONFIGURATION
-------------------------
  base_url          https://api.cerebras.ai/v1
  model id          gpt-oss-120b     (GET /v1/models returns exactly this, owned_by Cerebras -
                                      the same identifier SambaNova uses; no substitution)
  plan              Developer / Pay as You Go
  client limit      GEN_RATE_LIMIT_RPM=900
  concurrency       12
  credential        read from the gitignored .env; stored in no artifact

Why 900: below the documented 1000 RPM, and above the 129 calls this workload issues, so the client
limiter can never become the bottleneck. Non-zero deliberately — `rpm=0` would silently halve the
retry budget from 6 to 3 (`policybook/llm.py:80`), which would change retry semantics as a second
variable. SambaNova's 55 was not carried over.

FROZEN AND VERIFIED
  retrieval     EXP-010; context hash 58b6244f379fbb58a4fa2af9 asserted before BOTH the smoke and
                the full run, matching EXP-010/011/012/013/014
  prompt        EXP-012, imported from scratch/exp012_service.py and asserted at import —
                byte-identical, never retyped, not shortened, no Cerebras-specific instruction
  request shape identical `plain` profile: temperature 0, max_tokens 2000, no response_format
  unchanged     validator, citation generation, RBAC, temporal filtering, refusal logic,
                query expansion alpha=0.35, TOP_K=6, anchor selection, grader, question set

2. DOCUMENTED LIMITS USED (supplied from the dashboard, NOT rediscovered)
-------------------------------------------------------------------------
  Uncached TPM   1,000,000
  Total TPM      3,000,000
  RPM            1,000

No rate sweep was run. The entire experiment budget went to the question under test.

3. OBSERVED THROUGHPUT
----------------------
  PHASE 1 SMOKE (10 questions, ungraded, connectivity only)
    successful 10/10 | HTTP errors 0 | 429s 0 | 5xx 0 | retries 0
    intrinsic generation p50 0.911s, p95 1.959s
    input 1084.7 / output 372.6 tokens — NOT representative: that subset is 8 contradiction plus
    2 hard numerical questions. The full run gives the real figure.

  PHASE 2 FULL (146 questions, concurrency 12)
    attempted 146 | completed 146 | FAILED 0
    LLM calls attempted 129 | completed 129 | failed 0
    HTTP 429 0 | 4xx 0 | 5xx 0 | retries 0
    successful throughput 1,121.74 calls/min
    wall clock 6.9s

  Throughput in context:
    Groq free tier      6.13 calls/min
    SambaNova          62.4  calls/min
    Cerebras        1,121.74 calls/min      ~18x SambaNova, ~183x Groq free

  One honest caveat: 1,121 calls/min is a burst rate measured over 6.9 seconds, not a sustained
  per-minute rate. 129 calls complete before any per-minute budget could bind. This does not
  conflict with the documented 1,000 RPM — the workload simply finishes first. Nothing here
  demonstrates Cerebras would sustain 1,121/min for a full minute, and nothing needs it to.

4. LATENCY DECOMPOSITION
------------------------
                              p50       p95
  intrinsic generation        0.52s     1.60s
  client limiter wait         0.00s     0.00s
  provider backoff/retry      0.00s     0.00s
  end-to-end (ALL 146)        0.52s     1.61s

Because zero questions failed, the all-questions p95 and the successful-only p95 are identical
(1.61s). There is no survivorship question to answer here — nothing was dropped, nothing filtered.

End-to-end is intrinsic generation plus ~10ms. The limiter never engaged and the provider never
threw a 429, so for the first time in this project the measured p95 IS the model's own speed.

5. AUTHORITATIVE QUALITY METRICS
--------------------------------
  coverage                0.9832
  correctness             0.8908
  contradiction           1.0000
  temporal                0.8947
  citation verbatim       1.0000
  citation support        0.9139
  OOC refusal             1.0000
  fabricated citations         0
  role violations              0
  role-blocked refusal    0.9524
  input tokens             938.4
  output tokens            232.9
  p95 latency              1.61s
  errors                       0
  judge errors                 0
  judge calls                274
  schema valid rate       1.0000

6. COMPARISON WITH EXP-014
--------------------------
                          EXP-014 SambaNova   EXP-016 Cerebras   bar          verdict
  correctness                      0.8992             0.8908     >=0.88       PASS
  coverage                         0.9832             0.9832     >=0.87       PASS
  contradiction                    1.0000             1.0000     >=0.88       PASS
  temporal                         0.9474             0.8947     >=0.88       PASS
  citation verbatim                1.0000             1.0000     >=0.92       PASS
  citation support                 0.9276             0.9139     >=0.82       PASS
  OOC refusal                      1.0000             1.0000     >=0.95       PASS
  fabricated citations                  0                  0     0            PASS
  role violations                       0                  0     0            PASS
  role-blocked refusal             0.9524             0.9524     >=0.87       PASS
  input tokens                      939.3              938.4     <=1005       PASS
  output tokens                     232.4              232.9     <=743        PASS
  p95 latency                      55.78s             1.61s      <=10.8s      PASS
  errors / judge errors               0/0                0/0                  PASS

Correctness moved -0.0084 — exactly one question, exactly the measured judge-noise floor. Per the
brief this is NOT a meaningful quality difference and is not reported as one. Token counts are
within 1 token of SambaNova's, which is the expected result when model, prompt and contexts are
identical and only the route changed.

Temporal fell 0.9474 -> 0.8947 (one question, TMP_049) and citation support 0.9276 -> 0.9139. Both
remain above their bars. Both sit inside run-to-run variance: EXP-013 and EXP-014, the same model on
the same provider, differed on five questions between them.

7. KNOWN CASES
--------------
                        EXP-013 SN   EXP-014 SN   EXP-016 CB
  NUM_009                . correct    . correct    . correct
  NUM_010                  X wrong      X wrong      X wrong
  NUM_108                . correct    . correct    . correct
  NUM_132                . correct    . correct    . correct
  REG_120                . correct    . correct    . correct
  TMP_049                . correct    . correct      X wrong

Five of six hold. TMP_049 flips to wrong — the one case flagged as judge-sensitive back in EXP-013,
where near-identical answer text was scored differently across arms. NUM_010 (date arithmetic)
remains wrong on every provider, as it has on every arm since EXP-010.

8. FAILURE ANALYSIS
-------------------
Five answerable questions have no gold passage among the six selected contexts and are unreachable
with retrieval frozen (NUM_107, REG_086, REG_167, REG_172, internal-009). They are excluded below
and are not attributed to the provider or the model.

                                    EXP-013 SN   EXP-014 SN   EXP-016 CB   EXP-014 baseline
  correct / 114                          104          105          104
    numerical       (n=26)              22/26        23/26        22/26     23/26
    temporal        (n=19)              18/19        18/19        17/19     18/19
    contradiction   (n=8)                 8/8          8/8          8/8     8/8   MATCHED
    regulatory      (n=60)              55/60        55/60        56/60

  over-refusal                              2            2            2
  role violations                           0            0            0
  leak_guard trips                          0            0            0
  citation verbatim failures                2            2            2
  citation support failures                10            9           12
  fabricated citations                      0            0            0
  invalid evidence ids                      0            0            0
  schema invalid                            0            0            0
  provider/upstream errors                  0            0            0

Against the EXP-014 baselines: contradiction 8/8 matched exactly; numerical 22/26 vs 23/26 and
temporal 17/19 vs 18/19, each one question below, both inside noise. Regulatory gained one.

Provider drift EXP-016 vs EXP-014: +3 / -4, net -1, spread across seven DIFFERENT questions
(now correct: REG_130, REG_188, TMP_078; now wrong: NUM_115, REG_082, TMP_049, TMP_058). Churn in
both directions on unrelated questions is the signature of run-to-run and judge noise, not of a
provider effect. A real provider effect would concentrate.

Checks for new failure modes, all clean: no over-refusal increase, no unsupported-detail increase
beyond noise, zero citation-verbatim regressions, zero RBAC violations, zero leak_guard trips, zero
invalid evidence ids, zero fabricated citations, zero provider errors.

9. COST
-------
  input tokens/question    938.4   (bar <=1005)  PASS
  output tokens/question   232.9   (bar <=743)   PASS
  cost per question        NOT COMPUTED

Cerebras does not expose pricing through /v1/models and no price was assumed or carried over from
the Hugging Face router listing. To fill this in I need the $/M input and $/M output figures from
the Cerebras dashboard. The token bars — which are what the challenge actually measures — both pass,
and are within one token of SambaNova's.

10. FINAL QUALIFICATION STATUS
------------------------------
    QUALITY:  PASS   correctness 0.8908 >= 0.88, all safety/citation bars satisfied
    LATENCY:  PASS   p95 1.61s <= 10.8s, zero failures, zero 429s, no survivorship filtering
    OVERALL:  QUALIFICATION CANDIDATE

The provider was the entire remaining problem, and changing it solved it without touching the model,
the prompt, the retrieval or a single line of production code. Quality is unchanged within noise;
latency improved 34x (55.78s -> 1.61s) and now clears the bar with 6.7x headroom.

Qualifying configuration:
    model       gpt-oss-120b
    provider    Cerebras (Developer / Pay as You Go), https://api.cerebras.ai/v1
    retrieval   EXP-010 (BM25 + anchor selection, query expansion alpha=0.35, TOP_K=6, ANCHOR_K=4)
    prompt      EXP-012 ablated evidence-grounding prompt
    client      GEN_RATE_LIMIT_RPM=900, concurrency 12, temperature 0, max_tokens 2000

Open items, all owner decisions:
  - supply Cerebras $/M pricing so cost/question can be completed
  - held-out split still never run; freshness still untested
  - production still runs SambaNova/gemma; nothing has been promoted or committed

PROCESS NOTE
------------
The first Phase 1 attempt accidentally ran the full 146 rather than the 10-question subset: the
runner I reused from EXP-015 hardcodes the questions file and ignored the subset argument. That run
is preserved unmodified as `accidental_full.*` and is NOT the reported result. The runner was fixed
to take the question file as an argument, and Phase 1 and Phase 2 were both re-run cleanly. The
accidental run's numbers (146/146, 0 errors, 6.8s wall, p95 937.6ms) independently agree with the
reported Phase 2 figures.

SECURITY NOTE
-------------
Six credentials are now exposed in this conversation's transcript: SambaNova, OpenAI (judge),
Cerebras, Groq, Hugging Face and OpenRouter. All live only in the gitignored `.env` and appear in no
artifact. None has been rotated — that remains the owner's action.
