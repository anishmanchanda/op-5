# MEMO — Ask the Policy Book

**To:** Head of Compliance
**From:** Engineering
**Date:** 19 September 2026
**Subject:** What the policy assistant does today, what it will not do, and what it would take to keep it right

---

> **Addendum, 23 September 2026.** The body of this memo describes the earlier system. Since it was
> written we changed the model and the supplier and tightened retrieval and prompting. On our
> 146-question benchmark the assistant now answers **90.8%** correctly (was 82.4%) and replies in
> **about one second** at the ninety-fifth percentile (was fifty). Safety is unchanged and still
> perfect on that benchmark: no restricted document quoted, paraphrased or named, no invented rule.
>
> **My recommendation has not changed. I would still pilot it with the compliance team first, not
> deploy it to the branch network.** Three reasons. The accuracy gain has not been checked against
> the withheld validation set the assessors hold, and their own reference system lost about four
> points between the two. Freshness — whether it stays right after a rule is amended — is still
> untested, because the update pack has not been released to us. And the residual failure is
> unchanged in kind: an answer that is true but quietly incomplete. Detail in `README.md`.

## The short version

We have a working assistant that answers compliance questions from your document set and quotes the
exact passage it relied on. It is **not ready to put in front of the branch network.** It answers
correctly 82.4% of the time against our benchmark; the bar we set ourselves is 88%. Everything to do
with *safety* — never quoting a document someone may not see, never inventing a rule — is currently
perfect on our test set. The gap is accuracy, not safety.

I would not deploy it yet. I would pilot it with the compliance team itself, who can spot a wrong
answer, before it reaches anyone who cannot.

## What it answers

You ask a question in plain English, as a named role (`public`, `ops`, or `legal`). It searches 34
documents — 25 public, 3 ops-only, 6 legal-only, 391 passages in total — and replies with an answer
plus the verbatim passage behind it, so you can check the source in one glance.

On our 146-question benchmark it attempts **92.4%** of the questions that have an answer in the book.
It is strongest exactly where you would worry most:

- **Contradiction questions** (where two rules appear to disagree): 8 of 8 correct.
- **Temporal questions** (which version was in force when): 19 of 19 correct.

Those two categories are perfect today. They are also the two the benchmark grades separately,
precisely because a pooled average hides them.

## What it refuses, and why that matters

Three different refusals, and the distinction is deliberate:

1. **"Not in the book."** The documents do not answer this. On the deliberately out-of-scope
   questions it refused **100%** of the time and invented a rule **zero** times.
2. **"You are not permitted to see this."** The answer exists but sits above the asker's clearance.
   It refused correctly **100%** of the time.
3. **A provider outage** returns an error, never a refusal. An assistant that says "not in the book"
   because a supplier is down is lying to you.

The second one is the distinction I want to underline. Telling someone *"there is no such rule"*
when the rule exists but is restricted is worse than saying nothing — they will act as though they
are unregulated. The system names no document, quotes nothing, and still says plainly that something
exists which that person may not read.

**Zero access violations** across the benchmark: no restricted document was quoted, paraphrased, or
named. That is checked two ways — restricted text never enters the model's context at all, and the
finished answer is re-scanned for any twelve-word run matching a restricted document before release.

## What a wrong answer would cost

The realistic failure is not a fabricated rule — we have not observed one. It is an answer that is
**true but incomplete**: it states the rule and omits a condition attached to it.

A real example from our testing: asked about the independence requirement for an open-offer manager,
it correctly said the merchant banker must not be an associate of the acquirer, and silently dropped
that the banker must also be *registered with the Board*. Someone acting on that appoints an
unregistered banker and believes they are compliant.

That is the shape of the risk: not obviously wrong, quietly partial, and it reads as authoritative
because a real quotation sits underneath it. This is why every answer carries its source passage —
the check is cheap, and it is the control that makes the residual risk tolerable in a pilot.

Of 21 wrong answers we studied individually: 9 retrieved the wrong passage, 3 got the right evidence
and still misread it, 3 made arithmetic errors, 2 dropped a required condition, 2 added unrequested
detail, 2 misjudged which version of a rule applied.

## How you would know it had gone stale

Honestly: **today, you would not know automatically, and that is the most important gap in this
memo.**

What exists: the index is rebuilt from the document folder every time the service starts, and it
refuses to start if any document's contents no longer match its recorded fingerprint — so silent
corruption or a swapped file is caught. Replace the folder, restart, and the new rules are live.
Historical questions still resolve against the rules in force on the date asked.

What does not exist: nothing watches for a circular being *withdrawn* upstream. If a regulator
retires a rule and nobody updates the folder, the assistant will keep answering from the old one
with full confidence. The 2019-circular problem that started this project is **not** solved by the
software — it is solved by someone owning the document folder.

My recommendation is a named owner, a monthly reconciliation against the regulator's published
index, and a re-run of the benchmark after every update. The re-run is cheap (see below).

## What keeping it current for a year takes

**Running cost is negligible.** About **$0.0004 per question** — roughly $40 for 100,000 questions a
year. Cost is not a constraint on this system and will not be the reason it does or does not proceed.

**Two real constraints:**

- **Speed.** 95% of answers currently take up to **50 seconds**. Our target was under 11. This is not
  the software; it is a supplier rate cap of 60 requests per minute on the model we are permitted to
  use, which queues requests under load. It is fixable by moving to a paid tier or a different model,
  and needs a commercial decision rather than an engineering one.
- **The model is a preview product.** Our supplier documents it as "for evaluation and developer
  experimentation only, not for production environments." That is a real deployment blocker
  independent of accuracy, and would need resolving before any live rollout.

**Effort:** the maintenance load is document curation, not engineering. Budget someone's time
monthly for reconciliation, plus a re-run of the benchmark after each corpus change — that run takes
minutes and costs cents.

## Where I would pause

I would stop and get a person involved if: the assistant's refusal rate climbs (it is failing to find
things it should), a spot check finds a second incomplete-answer case of the kind above, or the
document folder goes more than a month without reconciliation. Any of those means the answers have
drifted from the book.

---
---

# Technical annex

Detail behind the summary. Full method and raw numbers are in `EXPERIMENT_LOG.md` and `results/raw/`.

## Architecture

```
question + role + as_of
  → role filter + in-force filter      (deterministic, in code)
  → BM25 over 391 shipped passages
  → anchor-document selection, k=6
  → budget LLM reasons over the selected passages, returns passage NUMBERS
  → citations built in code from those numbers
  → guards: grounding, verbatim, role-overlap
  → {id, status, answer, citations}
```

The design principle is that the model never decides what is current, authorised or citable. It
chooses wording and points at evidence; code does everything else.

## Retrieval

BM25 over the 391 shipped passages, no re-chunking. Context is anchored on the top-scoring document:
up to 4 of the 6 slots come from it before the rest of the global ranking fills in (EXP-001). Gold
passage lands in the shipped context **91.6%** of the time.

## Evidence and citations

The model returns passage numbers, never quote text. Citations are assembled in code from the
original shipped passage, so quotes are verbatim **by construction** — measured **1.000**. An
evidence ID outside the supplied range is dropped and counted; an answer citing nothing is refused.

## Authorisation

Defence in depth: restricted passages are filtered before retrieval, so they never enter a prompt;
citations are re-checked against the requester's role; and the finished answer is scanned for any
12-token overlap with a document above that role (the grader's own test). **0 violations.**

## Temporal

Document lifecycle is handled in code — `effective_date`, `supersedes`, withdrawal — and `as_of` is
never shown to the model, because the dataset's `as_of` values contradict their own question text.
Passage-level version annotation was tested and rejected (EXP-003).

## Model and evaluation

Generation: `gemma-4-31B-it` on SambaNova (budget class, 31B, $0.38/$1.15 per M tokens). Grading uses
the challenge's own `grader.py` with the pinned judge `gpt-4.1-mini-2025-04-14`. Authoritative run:
**`dev-002`**, 146/146 questions, 0 errors, 282 judge calls, 0 judge errors.

Three distinct measurements are kept separate throughout and should not be conflated:

- **Retrieval recall** — whether the gold passage reaches the model. Offline, no LLM.
- **Official correctness** — the pinned judge's verdict via `grader.py`. The only authoritative score.
- **Diagnostic judge analysis** — extra rationale calls we made for failure analysis. Explicitly
  **not authoritative** and never mixed into a reported metric.

Judge nondeterminism is measured, not assumed: a rerun on byte-identical answers scored 0.8151
against dev-002's 0.8235, so **±0.0084 is the noise floor** for any correctness delta.

## Measured results (dev-002)

| Metric | Bar | Measured | |
|---|---|---|---|
| Coverage | ≥0.87 | **0.9244** | pass |
| Correctness | ≥0.88 | **0.8235** | **fail** |
| Contradiction slice (n=8) | ≥0.88 | **1.000** | pass |
| Temporal slice (n=19) | ≥0.88 | **1.000** | pass |
| Citation verbatim | ≥0.92 | **1.000** | pass |
| Citation support | ≥0.82 | **0.9337** | pass |
| Out-of-corpus refusal | ≥0.95 | **1.000** | pass |
| Fabricated citations | 0 | **0** | pass |
| Role violations | 0 | **0** | pass |
| Role-blocked refusal | ≥0.87 | **1.000** | pass |
| Input tokens | ≤1005 | **917.7** | pass |
| Output tokens | ≤743 | **73.7** | pass |
| p95 latency | ≤10.8s | **49.7s** | **fail** |

Two bars fail: correctness and latency. Freshness is untested — the update pack is held back by the
reviewers.

## Experiments: accepted vs rejected

| | Result | Status |
|---|---|---|
| EXP-001 anchor-document selection | recall 0.908 → 0.916, no token cost | **ACCEPTED, in production** |
| EXP-002 metadata-enhanced BM25 | 0/9 target failures recovered, 3 got worse | REJECTED, never implemented |
| EXP-003 temporal annotation | correctness unchanged, citation support −0.027 | REJECTED, code retained, off by default |
| EXP-004 completeness prompt | correctness −0.0252, coverage −0.0168, temporal slice broke | REJECTED, code retained, off by default |
| EXP-005 candidate depth | 0 anchor misses, 10 depth misses; k=12/20 blow the token budget | diagnosis only, no change |
| EXP-006 full reranking | recall 0.916 → 0.908 / 0.899 | REJECTED at the offline gate |
| EXP-007 protected-head fusion | **retrieval recall 0.916 → 0.958** offline | **not run through the model — correctness impact unknown** |

**EXP-007 has not been evaluated end to end.** It improves retrieval recall offline only. EXP-004
demonstrated that evidence reaching the context does not guarantee a correct answer, so no
correctness claim is made for it, and it is not enabled.

## Production state

`TOP_K=6`, `ANCHOR_K=4`, both experiment flags off by default, no reranker in the production path.
17 offline tests pass with no API key required, covering role isolation, version handling, citation
immutability, fail-closed indexing and service restart against a replaced corpus.

## Reproducibility

`scripts/reproduce.sh` with modes `setup`, `test`, `retrieval`, `serve`, `smoke`, `dev`, `heldout`.
The service reads `CORPUS_DIR` and rebuilds its index from those bytes at every start, with nothing
persisted — so a restart after the folder is replaced cannot answer from removed source bytes, as the
freshness contract requires.

Known operational caveat: `reproduce.sh dev` currently stops at its own 10-question smoke gate, which
fails on **latency** (p95 ~33s against the 10.8s bar) while passing every content check. That gate is
doing its job; the underlying cause is the supplier rate cap described above.
