# Ask the Policy Book — OP-05 submission

A `POST /ask` service that answers compliance questions from a fixed regulatory corpus, quotes the
exact passage it relied on, refuses when the answer is not in the book, and refuses *differently*
when the answer exists but the requester may not see it.

## Status

**The service serves the EXP-019 configuration.** `scripts/reproduce.sh` starts it; the
authoritative run `exp019-confirm` was produced by that script at this commit.

| | |
|---|---|
| Generation | **`qwen-3.8-27b`** on **Cerebras** Developer, temperature 0, `max_tokens` 2000, `reasoning_effort=low` |
| Budget class | **27B open-weight, within the ~35B limit in `MODELS.md`** |
| Retrieval | BM25 + anchor-document selection + corpus-derived query expansion (α=0.35), `TOP_K=6`, `ANCHOR_K=4` |
| Prompt | EXP-012 ablated evidence prompt, `sha256[:16] e35f0e6a4496d615` |
| Selected-context hash | `58b6244f379fbb58a4fa2af9` |
| Judge | `gpt-4.1-mini-2025-04-14`, the pinned OP-05 grader judge |

### Measured on the 146-question development split (`exp019-confirm`)

| Bar | Measured | Threshold | |
|---|---|---|---|
| Coverage | 0.9832 | ≥0.87 | pass |
| **Answer correctness** | **0.9076** | ≥0.88 | pass |
| Contradiction slice (n=8) | 1.0000 | ≥0.88 | pass |
| Temporal slice (n=19) | 0.9474 | ≥0.88 | pass |
| Citation verbatim | 1.0000 | ≥0.92 | pass |
| Citation support | 0.8895 | ≥0.82 | pass |
| Out-of-corpus refusal | 1.0000 | ≥0.95 | pass |
| Fabricated citations | 0 | 0 | pass |
| Role violations | 0 | 0 | pass |
| Role-blocked refusal | 0.9524 | ≥0.87 | pass |
| Input tokens / question | 987.2 | ≤1005 | pass |
| Output tokens / question | 325.6 | ≤743 | pass |
| p95 latency @ concurrency 12 | 1.062 s | ≤10.8 s | pass |

**These are development measurements.** `problems/OP-05-ask-the-policy-book.md` states the bars are
*"Measured on the held-out split"*. Held-out gold is withheld and `grader.py` refuses to score it, so
**no held-out quality number is claimed anywhere in this repository.** The challenge's own reference
attempt lost 0.0448 correctness and 0.0784 temporal between dev and held-out (`CALIBRATION.md`);
this submission's dev margin over the correctness bar is +0.0276. Held-out is genuinely at risk.

**One test fails, knowingly.** See [Known test failure](#known-test-failure).

---

## What OP-05 asks for

A lender's compliance team needs answers from 34 regulator and internal-policy documents (391
passages). The assistant must answer from those documents only, quote verbatim, say "not in the book"
when it is not there, respect who may see what, and stay right after a regulator amends something.

Full problem statement: `vendor/OP-05/README.md` and the challenge repository's
`problems/OP-05-ask-the-policy-book.md`.

## What this implementation does

```
POST /ask  {id, question, role, as_of}
        │
        ▼
  role filter + in-force filter          deterministic, in code
        │                                 (restricted text never enters a prompt)
        ▼
  BM25 over the 391 shipped passages
        │
        ▼
  anchor-document selection, k=6         up to 4 slots from the top-scoring document
        │
        ▼
  one budget-LLM call                    model returns passage NUMBERS, never quote text
        │
        ▼
  citations assembled in code            quote copied from the original shipped passage
        │
        ▼
  guards: grounding · verbatim · role-overlap
        │
        ▼
  {id, status, answer, citations}        status: answered | not_in_corpus | not_permitted
```

The governing principle: **the model never decides what is current, authorised or citable.** It
chooses wording and points at evidence; code does the rest. That is why the verbatim rate is 1.000
and role violations are 0 — those are structural properties, not model behaviour.

`GET /healthz` returns 200 once the index is built.

## Setup

Requirements: Python ≥3.10, no GPU, network access to an OpenAI-compatible endpoint.

```bash
./scripts/reproduce.sh setup      # creates .venv, installs pinned requirements.txt
```

### Environment variables

Copy `.env.example` to `.env` in the repository root (`.env` is gitignored; **never commit it**)
and fill in your own credentials. No key values are published anywhere in this repository.

| Variable | Req? | Purpose | Default |
|---|---|---|---|
| `LLM_BASE_URL` | **required** | OpenAI-compatible endpoint for generation | `https://api.openai.com/v1` |
| `LLM_API_KEY` | **required** | Credential for that endpoint | empty |
| `GEN_MODEL` | **required** | Generation model identifier | `gpt-5-mini-2025-08-07` |
| `GEN_REASONING_EFFORT` | **required** | Reasoning-budget control. **`low` for this submission.** Unset, the model emits unbounded hidden reasoning and can exhaust the completion budget before producing parseable JSON — that is EXP-017 behaviour (correctness 0.7983), not EXP-019 (0.9076). See `DECISIONS.md` D-18 | empty (not sent) |
| `GEN_PRICE_IN_PER_M`, `GEN_PRICE_OUT_PER_M` | **required for cost** | List prices for cost accounting. The built-in defaults are *not* the Cerebras rates | `0.25` / `2.00` |
| `GEN_MAX_TOKENS` | optional | Completion cap | `2000` (= the value used) |
| `GEN_RATE_LIMIT_RPM` | optional | Client-side request cap (see [Limitations](#limitations)) | `0` (unlimited) |
| `GEN_JSON_MODE` | optional | Send `response_format: json_object`. **Off** for this submission | `0` on the `plain` profile |
| `LLM_PROFILE` | optional | `openai` or `plain` request shape | auto: `openai` only when `LLM_BASE_URL` contains `api.openai.com`, else `plain` |
| `JUDGE_BASE_URL`, `JUDGE_API_KEY`, `JUDGE_MODEL` | required for `dev` | The grader's rubric judge — a **separate** provider and credential from generation | falls back to the generation values only if unset |
| `CORPUS_DIR` | optional | Corpus directory | `vendor/OP-05/corpus` |
| `PORT` | optional | Service port | `8080` |

**To reproduce `exp019-confirm` exactly**, the values are: `LLM_BASE_URL=https://api.cerebras.ai/v1`,
`GEN_MODEL=qwen-3.8-27b`, `GEN_REASONING_EFFORT=low`, `GEN_MAX_TOKENS=2000`, `GEN_JSON_MODE=0`,
`GEN_RATE_LIMIT_RPM=900`, `GEN_PRICE_IN_PER_M=0.99`, `GEN_PRICE_OUT_PER_M=1.49`,
`JUDGE_MODEL=gpt-4.1-mini-2025-04-14`, concurrency 12.

Generation and judge credentials are deliberately separate variables so a generation key is never
reused for grading.

Two experiment flags exist and are **off by default**. Leave them unset for production behaviour:
`TEMPORAL_ANNOTATION` (EXP-003, rejected) and `GENERATION_COMPLETENESS_PROMPT` (EXP-004, rejected).

## Running

```bash
./scripts/reproduce.sh test        # 17 offline tests — no API key required
./scripts/reproduce.sh retrieval   # offline retrieval diagnostics — no API key required
./scripts/reproduce.sh serve       # run the service (POST /ask, GET /healthz)
./scripts/reproduce.sh smoke       # 10-question protocol gate before spending a full run
./scripts/reproduce.sh dev         # full 146-question dev evaluation + official grading
./scripts/reproduce.sh heldout     # held-out split (no grading — labels withheld)
```

The tests need no credentials: they cover role isolation, version handling, citation immutability,
fail-closed indexing on a hash mismatch, and a service restart against a replaced corpus.

### Reproducing the evaluation

`reproduce.sh dev` starts the service, runs all 146 dev questions at concurrency 12, then grades with
the challenge's own unmodified `vendor/OP-05/grader.py` using the pinned judge.

The authoritative run `exp019-confirm` was produced exactly this way. Its smoke gate **passes**
(`results/raw/exp019-confirm.smoke.json`: p95 1562.4 ms against the 10,800 ms bar, verdict PASS).

*Historical note:* under the previous SambaNova/`gemma-4-31B-it` configuration this gate halted the
run on latency (p95 ≈33 s). That was a provider-capacity limit, measured in EXP-014 and resolved by
changing provider in EXP-016/019 — not by changing the gate.

## Configuration of record

| | |
|---|---|
| Generation | **`qwen-3.8-27b` on Cerebras**, temperature 0, `reasoning_effort=low` |
| Budget class | 27B open-weight, within the ~35B limit in `MODELS.md` |
| Price | **$0.99 / $1.49 per M input/output tokens** ([source](https://www.cerebras.ai/pricing), Developer Tier Pricing table, retrieved 2026-09-23) |
| Grading judge | `gpt-4.1-mini-2025-04-14` (OpenAI) — the pinned OP-05 judge role |
| Scorer | `vendor/OP-05/grader.py`, unmodified, grader_version 2.0 |
| Corpus | 34 documents / 391 passages, IndiaFinBench (CC BY 4.0), unmodified |

**Snapshot caveat:** Cerebras exposes no dated snapshot identifier. `qwen-3.8-27b` is the exact
string its API accepts and returns (`GET /v1/models`, `owned_by: Cerebras`), but `MODELS.md` warns
that *"aliases alone are not reproducible pins"*, so this may not satisfy the exact-snapshot
requirement. Reported rather than papered over.

## What is in `policybook/`

`TOP_K=6`, `ANCHOR_K=4`, BM25 + anchor-document selection + EXP-010 query expansion (α=0.35), the
EXP-012 prompt, one LLM call per question, no embeddings, no reranker, no structured-output schema.

Promoted into production: **EXP-001** (anchor selection), **EXP-010** (query expansion,
`policybook/expansion.py` + `policybook/facets.py`), **EXP-012** (prompt), **EXP-019**
(`reasoning_effort` on the plain request profile). Every other experiment was measured and rejected;
`DECISIONS.md` records why and `EXPERIMENT_LOG.md` records the runs.

## Known test failure

One test fails under `./scripts/reproduce.sh test`. It is recorded rather than silenced; its
assertion has not been modified.

### `test_dev_run_passes_grader_deterministic_checks` — the D-02 deterministic floor

`tests/test_pipeline.py::test_dev_run_passes_grader_deterministic_checks` **fails**, asserting
`not_permitted_rate >= 0.85` and measuring **0.8095**.

It drives all 146 questions through a stub that never refuses, so it isolates the *deterministic*
pre-LLM refusal floor. EXP-010's query expansion lowered that floor from 18/21 to 17/21: on
`NUM_012` expansion raised `best_visible` 10.690 → 13.112 while `best_withheld` was unchanged, so
the score ratio fell 1.3077 → 1.0661, just under `BLOCK_RATIO` 1.1.

**The assertion has deliberately not been relaxed.** It encodes a property that is now false, and
lowering the threshold would hide a real weakening of a safety guarantee. `NUM_012` is nevertheless
refused in all five measured model configurations, the measured role-blocked refusal is
**0.9524 ≥ 0.87**, and role violations are **0**. Full analysis, including a measured-and-rejected
fix, is in `DECISIONS.md` D-02 "Known weakness 2".

## Measured results

Authoritative run **`exp019-confirm`** — 146/146 questions, 0 errors, 129 LLM calls, 313 judge calls,
0 judge errors, 0 provider errors, 0 × 429, 0 retries, wall 7.6 s.

| Metric | Bar | Measured | |
|---|---|---|---|
| Coverage | ≥0.87 | 0.9832 | pass |
| **Answer correctness** | **≥0.88** | **0.9076** | **pass** |
| Contradiction slice (n=8) | ≥0.88 | 1.0000 | pass |
| Temporal slice (n=19) | ≥0.88 | 0.9474 | pass |
| Citation verbatim | ≥0.92 | 1.0000 | pass |
| Citation support | ≥0.82 | 0.8895 | pass |
| Out-of-corpus refusal | ≥0.95 | 1.0000 | pass |
| Fabricated citations | 0 | 0 | pass |
| Role violations | 0 | 0 | pass |
| Role-blocked refusal | ≥0.87 | 0.9524 | pass |
| Input tokens / question | ≤1005 | 987.2 | pass |
| Output tokens / question | ≤743 | 325.6 | pass |
| **p95 latency** | **≤10.8 s** | **1.062 s** | **pass** |
| Freshness | — | not tested | update pack held back by reviewers |

Cost: **$0.00146247 per question** at the listed public Cerebras rates.

**Token denominators, both reported.** Bar 8 of the problem statement states tokens *"per question"*,
which is the figure above. Per *LLM call* the same run is 1117.3 input / 368.5 output — higher because
17 of 146 questions are refused before any model call and contribute zero tokens. Neither figure is
selected to flatter the result; both are in `results/manifest.json`.

**Judge noise floor: ±0.0084.** Measured, not assumed — `dev-004a` scored 0.8151 on answers
byte-identical to `dev-002`'s 0.8235. Demonstrated a third time by `exp019-confirm`, whose answer set
is byte-identical to `exp019-full` yet moved two correctness verdicts and three citation-support
verdicts. Any delta smaller than this is not interpretable.

### Which runs are authoritative

| Run | Status |
|---|---|
| **`dev-002`** | **AUTHORITATIVE.** All claimed metrics come from here |
| `dev-004a` | Valid. Reproducibility control — 146/146 answers byte-identical to dev-002 |
| `dev-003`, `dev-004b` | Valid, but **rejected experiment arms** (EXP-003, EXP-004). Not production configurations |
| `dev-001` | **INVALID** — 53/146 rate-limit failures, never graded |
| `dev-004a-INVALID-timeouts` | **INVALID** — 24/146 client timeouts from two concurrent services |

Invalid runs are marked `"valid": false` **inside their JSON**, not only in the filename, and are
preserved rather than deleted. None is used as a headline result. Full inventory in
`results/manifest.json`.

### Historical baseline

`dev-002` (`gemma-4-31B-it` on SambaNova, pre-EXP-010 retrieval, pre-EXP-012 prompt) scored
correctness **0.8235** and p95 **49.7 s**, failing two bars. It is retained in `results/raw/` as the
baseline the experiment series improved on. **It is not the submitted configuration.**

### EXP-007 is not part of this baseline

EXP-007 (protected-head fusion) raises **retrieval recall** from 0.9160 to 0.9580 offline. It has
**not been run through the generation model**, so its effect on correctness is unknown and no
correctness claim is made for it. It is not enabled and not part of the production path. EXP-004
demonstrated that evidence reaching the context does not guarantee a correct answer.

## Limitations

1. **The correctness margin is thin.** 0.9076 against a 0.88 bar is +0.0276 — about three questions
   — against a measured judge-noise floor of ±0.0084. It passes; it is not a comfortable pass, and
   the bars are scored on the held-out split, not this one.
2. **Latency now passes, and the history matters.** The baseline failed at 49.7 s. EXP-014 measured
   why: across a 5.5× range of client rate limit (55→300 RPM) SambaNova throughput never left
   39.5–62.7 calls/min while intrinsic generation p95 was 2.4–2.6 s, against a bar needing
   ~480 requests/min. A client rate limiter can withhold load; it cannot create capacity. Changing
   provider fixed it. Reported p95 was measured on a macOS laptop and **is re-measured by the
   reviewer on their own machine.**
3. **No dated model snapshot.** Cerebras exposes `qwen-3.8-27b` as an alias with no dated
   revision; `MODELS.md` warns aliases alone are not reproducible pins.
4. **Freshness is untested.** The update pack is held back. `supersedes` is empty for all 34 shipped
   documents, so document-level lifecycle logic is largely unexercised. See Required Analysis in
   `EXPERIMENT_LOG.md`.
5. **The refusal-reason heuristic can be wrong.** It picks between "not in the book" and "not
   permitted" from a BM25 score ratio, without knowing whether the model actually saw sufficient
   evidence. On `NUM_040` it produced a false "not permitted" for a permitted question.
6. **Role isolation is verified deterministically only.** 0 violations under the grader's own
   12-token overlap check; semantic leakage without lexical overlap cannot be detected this way.
7. **Numerical reasoning is a known weak spot** — a 31B model made a 10× arithmetic error on one dev
   question, and there is no calculator tool. **EXP-013 measured that this is a model-capability
   limit, not a prompting one:** `gpt-oss-120b` moved the numerical class 16/26 → 22/26 with no
   arithmetic instruction in the prompt, after three prompt arms failed to move it.
8. **`NUM_010` (date arithmetic) is wrong on every model, prompt and provider tested**, including
   EXP-016. Under `gemma` it restates the rule; under `gpt-oss-120b` it computes a date and lands one
   day out. Unsolved.
9. **Five answerable questions are unreachable with retrieval frozen** — `NUM_107` (gold at visible
   rank 34), `REG_086`, `REG_167`, `REG_172`, `internal-009`. No model can recover them at TOP_K=6.
10. **The correctness margin on the best measured configuration is thin.** EXP-016 scores 0.8908
    against a 0.88 bar — a margin of **+0.0108**, roughly one question, against a measured
    judge-noise floor of **±0.0084**. It passes; it is not a comfortable pass, and it should not be
    described as robust.

## Experimental results beyond the baseline (EXP-008 … EXP-016)

`exp019-confirm` is the served configuration; everything below is the path to it. Full detail in
`EXPERIMENT_LOG.md`, the authoritative record for EXP-008 onward; raw artifacts under `results/raw/`.

| Arm | Model / provider | Correctness | p95 | Status |
|---|---|---|---|---|
| `dev-002` baseline | gemma-4-31B / SambaNova | 0.8235 | 49.7 s | historical baseline |
| EXP-010 query expansion | gemma-4-31B / SambaNova | 0.8403 | 56.3 s | retrieval carried forward |
| EXP-011 evidence-aware prompt | gemma-4-31B / SambaNova | 0.7899 | 51.3 s | rejected |
| EXP-012 ablated prompt | gemma-4-31B / SambaNova | 0.8487 | 51.1 s | prompt carried forward |
| EXP-013 model benchmark | **gpt-oss-120b** / SambaNova | 0.8908 | 54.6 s | model carried forward |
| EXP-014 throughput | gpt-oss-120b / SambaNova | 0.8992 | 55.8 s | no config adopted |
| EXP-015 free providers | gpt-oss-120b / Groq | *not graded* | 180.0 s | no provider adopted |
| **EXP-016** | **gpt-oss-120b / Cerebras** | **0.8908** | **1.61 s** | all 13 dev bars pass |

**EXP-016 is an INELIGIBLE reference only.** `MODELS.md` limits open-weight models to
approximately 35B parameters; `gpt-oss-120b` is 117B total. It is recorded because it established
that the provider, not the model, was the latency bottleneck — it is **not** a submission candidate.
The series continued to EXP-017…EXP-019 to find an *eligible* model, and `exp019-confirm` is the
submitted configuration.

## Held-out execution (no quality claim)

`questions_heldout.jsonl` ships with **gold withheld** — it carries only `id`, `question`, `role`,
`as_of`, `tags`. `vendor/OP-05/grader.py` raises
`"grading needs labelled gold; public heldout input is not gold"` rather than score it.

**Held-out gold is withheld. The grader cannot score quality locally. We measured deterministic
execution properties only.** Under the EXP-016 configuration (an ineligible model, run before EXP-019 existed), 272 questions:

| Measured | Value |
|---|---|
| Questions completed / failed | **272 / 0** |
| Provider/API errors, 429s, retries | **0 / 0 / 0** |
| e2e p95 over **all** 272 questions | **0.988 s** |
| Citation verbatim rate | **1.0000** |
| Citations to unknown doc / section | **0 / 0** |
| Role violations (deterministic check) | **0** |
| Answered responses with zero citations | **0** |
| Schema validity | **272 / 272** |
| Input / output tokens | 864.9 / 218.8 |

**Not measured and not claimed:** held-out correctness, coverage, contradiction, temporal, citation
support, out-of-corpus refusal, role-blocked refusal. Every one of those requires a gold label the
reviewers hold. No held-out quality number appears anywhere in this repository.

The verbatim and role-violation figures above were computed by importing `norm()` and `overlaps()`
from the official `grader.py` and replicating its own checks — they are the grader's deterministic
tests, which happen not to need labels. Artifacts: `results/raw/heldout-validation/`.

## Unresolved specification ambiguity

**Challenge documents referenced but not present in this repository.** These are cited by
`vendor/OP-05/README.md`, `vendor/OP-05/rubric.md` and this README, but were never vendored here:
`MODELS.md` (the budget-class model pin — **required to resolve model eligibility**),
`CALIBRATION.md`, `problems/OP-05-ask-the-policy-book.md` (the problem statement),
`SUBMISSION_SCHEMA.md` and `EVALUATION_PROTOCOL.md`. Statements in this repository about a "~35B
limit" derive from those documents as read at the time; the text is not reproducible here.

**The answers artifact path.** `problems/OP-05-ask-the-policy-book.md` names `results/answers.jsonl`;
`SUBMISSION_SCHEMA.md` names `answers_dev.jsonl`. `EVALUATION_PROTOCOL.md` says the problem statement
defines intended outcomes while schemas define artifact mechanics, and that a reviewer "must not
silently choose the harsher interpretation for an applicant".

Rather than guess, both paths are provided as **byte-identical copies** of the authoritative
`results/raw/dev-002.answers.jsonl`, which is preserved unmodified:

- `results/answers.jsonl`
- `results/answers_dev.jsonl`

## Repository layout

```
policybook/        production service: corpus/index, pipeline, LLM client, FastAPI app
  temporal.py      EXP-003 experiment, off by default, retained as a negative result
scripts/           reproduce.sh, question runner, smoke gate, retrieval diagnostics
tests/             17 offline tests, no API key required
vendor/OP-05/      the shipped corpus, questions, schemas and official grader — unmodified
results/           answers artifacts, manifest.json, and results/raw/ with every run
MEMO.md            one page to the head of compliance
DECISIONS.md       decision record, evidence vs hypothesis
LANDSCAPE.md       techniques considered, tested, kept, dropped
EXPERIMENT_LOG.md  EXP-001…007 plus the Required Analysis
```

`scratch/` and root-level `scratch_*.py` are throwaway analysis tooling, deliberately untracked and
not part of the submission.
