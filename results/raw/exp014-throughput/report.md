EXP-014 THROUGHPUT / RATE-LIMIT EXPERIMENT
==========================================

Independent variable: `GEN_RATE_LIMIT_RPM`. Nothing else moved. Model gpt-oss-120b, EXP-010
retrieval (context hash `58b6244f379fbb58a4fa2af9`, asserted before the run), EXP-012 prompt
imported from `scratch/exp012_service.py` rather than copied, concurrency 12, same 146 questions,
same authoritative grader. No production file modified; nothing committed.

HOW THE LIMIT IS ENFORCED
-------------------------
`policybook/llm.py`. One `RateLimiter` per `ChatClient`, i.e. one per service process, shared by all
12 concurrent requests. Sliding window: at most `rpm` call *starts* in any trailing 60s; when the
window is full it sleeps until the oldest start ages out. `acquire()` runs **per attempt inside the
retry loop**, so retries also consume budget.

A confound found while reading it, and avoided: `rpm=0` means unlimited, but it *also* drops
`max_attempts` from 6 to 3 (`llm.py:80`). An `rpm=0` arm would therefore change two things at once.
The unthrottled arms use rpm=150 and rpm=300 instead: both are above the 129-call workload, so the
limiter never binds, while the retry budget stays at 6.

WORKLOAD CHOICE
---------------
The full 146 questions for every arm. A 30-question probe cannot discriminate: it issues ~26 LLM
calls, so any rpm >= 26 produces zero limiter wait and every arm would look identical. The limiter
only binds when the call count exceeds the rate inside a 60s window. Probe arms are ungraded - they
measure transport, not correctness. Each costs ~$0.05.

PROBE RESULTS   (146 questions, 129 LLM calls, concurrency 12, every arm)
--------------------------------------------------------------------------
"http" is the pure transport time of attempts that reached the provider, excluding BOTH our limiter
wait and 429 backoff sleeps. It is the only clean intrinsic-latency measure here.

     RPM | 429s | retries | err | limiter wait p95 | http p95 | e2e p95 | throughput | wall
  -------|------|---------|-----|------------------|----------|---------|------------|-------
      55 |    0 |       0 |   0 |           53.20s |    2.39s |  55.35s |   62.4/min | 124.0s
  55 rep |   10 |      10 |   0 |           52.52s |    3.56s |  55.89s |   61.6/min | 125.6s
      58 |    2 |       2 |   0 |           53.19s |    2.42s |  55.55s |   62.4/min | 124.1s
      60 |   46 |      12 |   0 |           48.66s |    2.43s |  59.97s |   58.7/min | 131.8s
      65 |   70 |      21 |   0 |           46.58s |    2.59s |  61.29s |   42.5/min | 182.2s
      70 |   39 |      22 |   0 |           50.65s |    2.21s |  56.14s |   62.1/min | 124.7s
      85 |   79 |      24 |   0 |           47.70s |    2.37s |  58.46s |   59.7/min | 129.7s
     120 |  120 |      24 |   0 |           18.15s |   10.16s |  36.09s |   62.7/min | 123.5s
     150 |  132 |      24 |  12 |            0.00s |    2.31s |  35.63s |   53.2/min | 131.9s
     300 |  144 |      24 |  24 |            0.00s |   12.86s |  12.73s |   39.5/min | 159.3s

  err = questions that returned no answer at all, having exhausted the 6-attempt budget against 429s.
  throughput = SUCCESSFUL calls per minute of wall clock.

WHAT THE TABLE SAYS
-------------------
1. **55 RPM was not the provider's limit, but it is close to it.** 58 -> 2 429s, 60 -> 46. The cliff
   sits between 55 and 60. Not claimed from a single 429: every arm from 58 up returned dozens.

2. **The cliff is soft, so there is no "safe" rate.** The 55 replicate returned 10 429s where the
   first 55 run returned 0, on an identical configuration. The provider's effective cap fluctuates
   run to run. 55 is the lowest-429 rate measured, not a guaranteed-clean one.

3. **Successful throughput is pinned near 60/min no matter what the client asks for.** Across a
   5.5x range of configured rate (55 -> 300) throughput moves between 39.5 and 62.7 per minute and
   wall time stays near 124s. Raising the client limit does not buy throughput; it only converts our
   limiter's wait into the provider's 429 backoff, and then into dropped questions.

4. **Above the binding point the system starts failing, not accelerating.** At 150 the limiter stops
   binding entirely (wait p95 0.00s) and 12 questions return no answer; at 300, 24 do. rpm=300's
   headline e2e p95 of 12.73s is survivorship bias - it is computed over the 122 questions that
   survived, having discarded 24. It is not a latency result and must not be read as one.

5. **The model itself was never the problem.** http p95 stays at 2.2-2.6s in every arm where the
   provider is not actively shedding load. gpt-oss-120b generates well inside the bar.

WHY THE BAR IS UNREACHABLE, ARITHMETICALLY
------------------------------------------
`scripts/run_questions.py` starts its per-question timer *after* acquiring its own semaphore, so the
measured e2e latency excludes harness queueing. Everything inflating it is inside the service.

For 95% of 129 calls to finish within 10.8s at concurrency 12 with ~1.5s service time, essentially
the whole run must complete in roughly 16s:

    129 calls / 16s  =~ 480 requests per minute

Measured provider ceiling: ~62 per minute. The requirement is about **7.7x** what this
provider/key delivers. No setting of a client-side limiter can close that: the limiter can only
withhold load, never create capacity.

AUTHORITATIVE RUN   (highest verified safe rate = 55; zero errors, lowest 429 count)
-------------------------------------------------------------------------------------
                            EXP-013        EXP-014        bar
  correctness                0.8908         0.8992 PASS   >=0.88
  coverage                   0.9832         0.9832 PASS   >=0.87
  contradiction              1.0000         1.0000 PASS   >=0.88
  temporal                   0.9474         0.9474 PASS   >=0.88
  citation verbatim          1.0000         1.0000 PASS   >=0.92
  citation support           0.9276         0.9276 PASS   >=0.82
  OOC refusal                1.0000         1.0000 PASS   >=0.95
  fabricated citations            0              0 PASS   0
  role violations                 0              0 PASS   0
  role-blocked refusal       0.9524         0.9524 PASS   >=0.87
  input tokens                939.3          939.3 PASS   <=1005
  output tokens               230.7          232.4 PASS   <=743
  cost / question         0.0003428      0.0003438  -
  upstream errors                 0              0
  p95 latency                54.60s         55.78s FAIL   <=10.8s

Correctness moved +0.0084, exactly one question, exactly the judge-noise floor. This is a LATENCY
experiment and that difference is a replicate, not an improvement - but it is a useful one: two
independent full runs of this configuration now sit above the 0.88 bar (0.8908, 0.8992), which
answers the thin-margin caveat raised in EXP-013. Per-class drift between the two runs is +3/-2 on
five different questions, i.e. churn around a stable mean, with every safety and citation counter
byte-identical.

Intrinsic breakdown of the authoritative run: http p95 2.57s, limiter wait p95 53.02s, 6 provider
429s absorbed by retry, 0 errors.

FAILURE ANALYSIS
----------------
Nothing in this experiment could change the failure classes, and nothing did. Five answerable
questions remain unreachable with retrieval frozen (NUM_107, REG_086, REG_167, REG_172,
internal-009) and are excluded below.

                                  EXP-012   EXP-013   EXP-014
  correct / 114                       100       104       105
    numerical      (n=26)           16/26     22/26     23/26
    temporal       (n=19)           18/19     18/19     18/19
    contradiction  (n=8)              8/8       8/8       8/8
    regulatory     (n=60)           57/60     55/60     55/60
  over-refusal                          6         2         2
  role violations                       0         0         0
  leak_guard trips                      1         0         0
  citation verbatim failures            6         2         2
  citation support failures            10        10         9
  fabricated citations                  0         0         0
  upstream errors                       0         0         0

No new failure mode was introduced at any probe rate other than the dropped questions at 150/300,
which are transport failures, not answer failures.

VERDICT
-------
NOT QUALIFIED. Correctness passes; latency fails and cannot be fixed from the client.

    EXP-013 correctness: 0.8908      EXP-014 correctness: 0.8992   -> bar >=0.88   PASS
    EXP-013 p95: 54.60s              EXP-014 p95: 55.78s           -> bar <=10.8s  FAIL

  Highest verified safe rate:   55 RPM (0 429s on one run, 10 on an identical replicate - soft cliff)
  Provider throughput ceiling:  ~60-62 successful requests/min, stable across a 5.5x range of
                                configured rate
  Best p95 at any rate with no dropped questions:  36.09s (RPM 120)
  Required throughput for the bar:  ~480 requests/min, about 7.7x the measured ceiling
  Intrinsic model latency:      http p95 2.4-2.6s, comfortably inside the bar

The rate limiter was not the cause of the p95 failure; it was the symptom. `GEN_RATE_LIMIT_RPM=55`
is a reasonable fit to what this provider/key actually serves, and removing it makes the system
worse, not faster. The p95 bar is a provider-capacity constraint on this account, not a client
configuration defect and not a model defect.

This closes the configuration lever. Remaining options are all outside this experiment's scope and
are decisions for the owner, not measurements:
  - a higher provider tier / raised quota on the same key, then re-measure (cheapest test of the
    hypothesis; the model already generates at 2.4-2.6s)
  - the same model on a provider with more throughput
  - reporting p95 against the measured intrinsic generation latency with the capacity constraint
    disclosed, if the challenge permits a documented environment limit

No further client-side rate experiment is justified: the ceiling has been measured from both sides.
