# Ask the Policy Book — OP-05 submission

A `POST /ask` service that answers compliance questions from a fixed regulatory corpus, quotes the
exact passage it relied on, refuses when the answer is not in the book, and refuses *differently*
when the answer exists but the requester may not see it.

**Status: does not meet two of its qualification bars.** Answer correctness is **0.8235** against a
**≥0.88** bar, and p95 latency is **49.7 s** against a **≤10.8 s** bar. Everything else measured
passes. Details in [Measured results](#measured-results); nothing in this repository claims a bar it
does not clear.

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

Create a `.env` in the repository root (it is gitignored; **never commit it**). Names only — no
values are published anywhere in this repository:

| Variable | Purpose |
|---|---|
| `LLM_BASE_URL` | OpenAI-compatible endpoint for generation |
| `LLM_API_KEY` | Credential for that endpoint |
| `GEN_MODEL` | Generation model identifier |
| `GEN_PRICE_IN_PER_M`, `GEN_PRICE_OUT_PER_M` | List prices used for cost accounting |
| `GEN_RATE_LIMIT_RPM` | Client-side request cap (see [Limitations](#limitations)) |
| `JUDGE_BASE_URL`, `JUDGE_API_KEY`, `JUDGE_MODEL` | The grader's rubric judge — a **separate** provider and credential from generation |
| `CORPUS_DIR` | Corpus directory. Default `vendor/OP-05/corpus` |
| `PORT` | Service port. Default 8080 |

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

**Known issue:** `dev` currently halts at its own smoke gate, which fails on **latency** (p95 ≈33 s
against the 10.8 s bar) while passing every content check 10/10. That gate is working as designed;
the cause is the provider rate cap below. To reproduce the authoritative numbers, invoke
`scripts/run_questions.py` and `vendor/OP-05/grader.py` directly — the exact commands are recorded in
the EXP-004 entry of `EXPERIMENT_LOG.md`.

## Configuration of record

| | |
|---|---|
| Generation | `gemma-4-31B-it` on SambaNova, temperature 0 |
| Budget class | 31B open-weight, within the ~35B limit |
| Price | $0.38 / $1.15 per M input/output tokens ([source](https://cloud.sambanova.ai/plans/pricing), retrieved 2026-09-17) |
| Grading judge | `gpt-4.1-mini-2025-04-14` (OpenAI) — the pinned OP-05 judge role |
| Scorer | `vendor/OP-05/grader.py`, unmodified, grader_version 2.0 |
| Corpus | 34 documents / 391 passages, IndiaFinBench (CC BY 4.0), unmodified |

**Snapshot caveat:** SambaNova exposes no dated snapshot identifier for this model. `gemma-4-31B-it`
is the exact string its API accepts and returns, but `MODELS.md` warns that aliases alone are not
reproducible pins, so this may not satisfy the exact-snapshot requirement. Reported rather than
papered over.

## Production baseline

`TOP_K=6`, `ANCHOR_K=4`, BM25 + anchor-document selection, **no embeddings, no reranker**, one LLM
call per question, both experiment flags off.

Of seven experiments, **only EXP-001 (anchor-document selection) was adopted.** Everything since was
measured and rejected, or measured and left pending. See `DECISIONS.md` for why, and
`EXPERIMENT_LOG.md` for the runs.

## Measured results

Authoritative run **`dev-002`** — 146/146 questions, 0 errors, 282 judge calls, 0 judge errors.

| Metric | Bar | Measured | |
|---|---|---|---|
| Coverage | ≥0.87 | 0.9244 | pass |
| **Answer correctness** | **≥0.88** | **0.8235** | **FAIL** |
| Contradiction slice (n=8) | ≥0.88 | 1.000 | pass |
| Temporal slice (n=19) | ≥0.88 | 1.000 | pass |
| Citation verbatim | ≥0.92 | 1.000 | pass |
| Citation support | ≥0.82 | 0.9337 | pass |
| Out-of-corpus refusal | ≥0.95 | 1.000 | pass |
| Fabricated citations | 0 | 0 | pass |
| Role violations | 0 | 0 | pass |
| Role-blocked refusal | ≥0.87 | 1.000 | pass |
| Input tokens | ≤1005 | 917.7 | pass |
| Output tokens | ≤743 | 73.7 | pass |
| **p95 latency** | **≤10.8 s** | **49.7 s** | **FAIL** |
| Freshness | — | not tested | update pack held back by reviewers |

Cost: **$0.00043349 per question**.

**Judge noise floor: ±0.0084.** Measured, not assumed — `dev-004a` scored 0.8151 on answers
byte-identical to dev-002's 0.8235. Any correctness delta smaller than this is not interpretable.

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

### EXP-007 is not part of this baseline

EXP-007 (protected-head fusion) raises **retrieval recall** from 0.9160 to 0.9580 offline. It has
**not been run through the generation model**, so its effect on correctness is unknown and no
correctness claim is made for it. It is not enabled and not part of the production path. EXP-004
demonstrated that evidence reaching the context does not guarantee a correct answer.

## Limitations

1. **Correctness is below bar** (0.8235 vs 0.88). Largest single cause: 9 of 21 studied failures are
   retrieval misses where the right document was found but the right passage was not.
2. **Latency is far below bar** (49.7 s vs 10.8 s). Not an application bottleneck — SambaNova caps
   this model at 60 requests/minute on the Developer Tier, so requests queue under concurrency. Fixing
   it needs a higher tier or a different model, which is a commercial decision.
3. **The generation model is vendor-documented as preview-only**, "for evaluation and developer
   experimentation only, not for production environments". A deployment blocker independent of
   accuracy.
4. **Freshness is untested.** The update pack is held back. `supersedes` is empty for all 34 shipped
   documents, so document-level lifecycle logic is largely unexercised. See Required Analysis in
   `EXPERIMENT_LOG.md`.
5. **The refusal-reason heuristic can be wrong.** It picks between "not in the book" and "not
   permitted" from a BM25 score ratio, without knowing whether the model actually saw sufficient
   evidence. On `NUM_040` it produced a false "not permitted" for a permitted question.
6. **Role isolation is verified deterministically only.** 0 violations under the grader's own
   12-token overlap check; semantic leakage without lexical overlap cannot be detected this way.
7. **Numerical reasoning is a known weak spot** — a 31B model made a 10× arithmetic error on one dev
   question, and there is no calculator tool.

## Unresolved specification ambiguity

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
