EXP-015 FREE PROVIDER BENCHMARK FOR gpt-oss-120b
================================================

Question: can gpt-oss-120b meet p95 <= 10.8s at concurrency 12 on a FREE provider, with model,
retrieval and prompt frozen?

Answer: NO, on every free route reachable from this account. One provider (Groq) became genuinely
free and usable mid-experiment and was probed on the full 146-question workload. Its free tier
sustains 6.13 successful calls per minute against the ~480/min the bar requires. The other three
had no free route at all. Nothing was spent.

STATUS: Phase 1 complete. Phase 2 complete for Groq. Phases 3-4 stopped - no provider qualified.

WHAT WAS FROZEN AND VERIFIED
----------------------------
  EXP-010 retrieval   context hash 58b6244f379fbb58a4fa2af9, asserted before the probe
  EXP-012 prompt      imported from scratch/exp012_service.py, asserted at import, never retyped
  model               gpt-oss-120b, asserted on the model name so provider namespacing
                      ("openai/gpt-oss-120b") is accepted without allowing a different model
  request shape       identical `plain` profile for every provider - temperature 0, max_tokens 2000,
                      no response_format. No per-provider tweak, which would be a second variable.
  concurrency 12, same 146 questions, same grader, retry handling left enabled.
  OpenAI API          NOT used for generation. JUDGE_API_KEY remains grading-only.

PHASE 1 - PROVIDER DISCOVERY
----------------------------
Live API calls only; every status below is an observed HTTP response.

  provider      gpt-oss-120b    free?  backend                   outcome
  ------------- --------------- ------ ------------------------- ---------------------------
  Groq          openai/gpt-oss-120b YES first-party LPU           PROBED
  Cerebras      gpt-oss-120b    NO     first-party               SKIPPED - HTTP 402
  HuggingFace   11 routes       NO     ROUTER -> groq/cerebras/+9 SKIPPED - paid + duplicate
  OpenRouter    openai/gpt-oss-120b NO ROUTER -> unsampled        SKIPPED - paid

**Cerebras - SKIPPED, free quota unavailable.** `HTTP 402 payment_required`, `x-should-retry: false`,
on both catalog models, so account-wide. No `x-ratelimit-*` headers on a 402, so no limit observable.

**HuggingFace - SKIPPED on two grounds.** A router, not a provider. All 11 live gpt-oss-120b routes
are priced (cheapest deepinfra $0.037/$0.17, dearest cerebras $0.35/$0.75); no zero-cost route. And
two backends ARE Groq and Cerebras, so it would re-measure a provider already counted.

**OpenRouter - SKIPPED, would incur charges.** Key reports `is_free_tier: true`, but
`openai/gpt-oss-120b` is $0.15/$0.60 per M and there is NO `:free` variant in the catalog.

**Groq - initially blocked, then enabled by the owner, then probed.**
The first pass returned `HTTP 403 model_permission_blocked_project` on every model, not just
gpt-oss - a blanket project setting. After the owner enabled project models, access was confirmed
10/10 and the probe ran.

  A red herring, recorded so it is not mistaken for a quota: requests sent via python `urllib`
  return `HTTP 403` with body `error code: 1010` and no JSON error object. That is a Cloudflare
  user-agent block, not a Groq restriction. `httpx` - what the service actually uses - and `curl`
  are unaffected.

MEASURED GROQ FREE-TIER LIMITS   (response headers on a real request carrying the EXP-012 prompt)
--------------------------------------------------------------------------------------------------
  x-ratelimit-limit-requests   1000        (~17m reset window; NOT binding at 129 calls/run)
  x-ratelimit-limit-tokens     8000        (~7.5s reset -> per-minute token budget)
  measured cost per call       1078 tokens (931 prompt + 147 completion, on the frozen prompt)

  Binding constraint: TPM. 8000 / 1078 = 7.4 calls per minute.

The probe was therefore configured at a conservative GEN_RATE_LIMIT_RPM=7 (7 x 1078 = 7546 < 8000),
per the brief's instruction to derive a free-tier-safe rate from the provider's own limits and not
to probe above them.

PHASE 2 - FULL 146-QUESTION THROUGHPUT PROBE, GROQ
---------------------------------------------------
                                          value
  questions asked                         146
  questions answered                      130
  questions FAILED                        16
  LLM calls attempted / completed         129 / 129
  HTTP 429                                19   (17 of 129 calls hit at least one)
  other HTTP errors / 5xx                 0 / 0
  retries                                 17
  limiter wait                            p50 118.43s   p95 236.29s
  provider backoff (429 sleeps)           p50 0.00s     p95 1.00s
  intrinsic generation                    p50 1.42s     p95 2.50s
  end-to-end, ALL questions               p50 119.69s   p95 180.00s
  end-to-end, successes only              p50 119.58s   p95 121.20s   <- survivorship-biased
  successful throughput                   6.13 calls/min
  wall clock                              1261.9s (21.0 min)
  input / output tokens                   921.2 / 223.8
  cost                                    $0.00 (free tier)

The headline system number is **p95 180.00s over all 146 questions**. The 121.20s figure counts only
the 130 that returned and is reported solely for contrast; using it would be exactly the
survivorship bias the brief forbids.

The 16 failures are all `ReadTimeout` at exactly 180.0s - the harness's client timeout. They are not
provider errors: every one of the 129 calls that actually reached Groq returned HTTP 200. The
failure mode is queueing, not rejection - those questions sat behind the 7 RPM limiter for longer
than the client would wait.

Note that 19 429s occurred even at 7 RPM, below the computed safe rate. Reasoning-token output
varies per question, so a request-rate limiter cannot precisely honour a token-rate budget; some
minutes exceed 8000 tokens even at a compliant request rate.

WHY THIS FAILS, AND BY HOW MUCH
-------------------------------
For 95% of 129 calls to finish within 10.8s at concurrency 12, essentially the whole run must
complete in ~16s, which is roughly 480 calls/min.

  required                    ~480 calls/min
  SambaNova (EXP-014)           62 calls/min      7.7x short
  Groq free tier               6.13 calls/min    78x short

Groq's free tier is about **10x slower in throughput than SambaNova**, despite the model itself
being marginally faster there:

  intrinsic generation p95    SambaNova 2.57s   |   Groq 2.50s

An isolated unloaded Groq call reported `total_time` 0.347s, but under the probe the loaded
single-attempt p95 is 2.50s. The unloaded figure is not the operating number and is not used here.

PHASE 3 - SELECTION: NONE
-------------------------
The criterion is both (1) genuinely free and (2) measured throughput/latency plausibly capable of
p95 <= 10.8s.

  Groq         free YES, capable NO  (measured p95 180.00s, 78x short on throughput)
  Cerebras     free NO
  HuggingFace  free NO, and not an independent backend
  OpenRouter   free NO

No provider satisfies both, so per the brief the experiment stops here. **No authoritative grading
run was performed on any provider.** Grading Groq would answer a question this experiment did not
ask - quality - at the cost of another 21-minute run, while leaving the latency verdict unchanged.
The 130 answered questions from the probe are NOT graded and no correctness number is claimed for
Groq.

FINAL TABLE
-----------

  provider    model               free? backend           429s  thru/min  intr p95  e2e p95   corr   cit-s  cost   status
  ----------- ------------------- ----- ----------------- ----- --------- --------- --------- ------ ------ ------ -----------------
  SambaNova   gpt-oss-120b        n/a   first-party       6     62.4      2.57s     55.78s    0.8992 0.9276 $0.00034 CONTROL, lat FAIL
  Groq        openai/gpt-oss-120b YES   first-party LPU   19    6.13      2.50s     180.00s   -      -      $0.00   PROBED, lat FAIL
  Cerebras    gpt-oss-120b        NO    first-party       -     -         -         -         -      -      -      SKIPPED 402
  HuggingFace openai/gpt-oss-120b NO    router->groq/cb   -     -         -         -         -      -      -      SKIPPED paid+dup
  OpenRouter  openai/gpt-oss-120b NO    router->unsampled -     -         -         -         -      -      -      SKIPPED paid

  "-" means NOT MEASURED, not zero. Groq's correctness cells are blank because it was never graded.

FAILURE ANALYSIS
----------------
Not applicable: no provider reached an authoritative run, so there is no answer set to compare on
NUM_009 / NUM_010 / NUM_108 / NUM_132 / REG_120 / TMP_049, and no numerical 23/26, temporal 18/19 or
contradiction 8/8 check to verify. Claiming any of those from an ungraded, 16-question-short probe
would be unsupported. The EXP-014 baselines stand unchanged and unchallenged.

ANSWER
------
**Can gpt-oss-120b meet the 10.8s p95 requirement on a FREE provider? No - not on any free route
reachable from this account.**

Measured bottleneck: **free-tier token throughput.** Groq caps this workload at 8,000 tokens/min,
which is 7.4 calls/min against the ~480/min the bar needs.

  model latency      PASS  - intrinsic p95 2.50s on Groq, 2.57s on SambaNova. The model is not
                            the problem and never was.
  provider capacity  FAIL  - on every free route: 6.13 calls/min measured (Groq), or no free
                            route at all (Cerebras, HuggingFace, OpenRouter).

This closes the free-provider question. The bar is not reachable by moving gpt-oss-120b to a free
provider; every free tier examined is throttled far below it, and the two that would serve it
adequately are paid.

Options, for the owner to decide - all outside this experiment's scope:
  1. A paid tier on Groq or SambaNova, then re-measure. The model already generates at ~2.5s
     under load, so throughput is the only thing being bought.
  2. Accept the latency bar as an environment constraint and disclose it, reporting the measured
     intrinsic generation latency alongside the capacity limit, if the challenge permits that.
  3. Reduce tokens per call so more calls fit a fixed TPM budget - but that means changing the
     prompt or retrieval, which three experiments have now frozen deliberately.

SECURITY NOTE
-------------
The four provider credentials were supplied in plain chat and are in the transcript. They are stored
only in the gitignored `.env`, appear in no artifact, and were not rotated - rotation remains the
owner's action, alongside the still-unrotated SambaNova and OpenAI keys.
