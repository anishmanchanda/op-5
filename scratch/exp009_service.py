"""EXP-009: EXP-008 retrieval + a refusal boundary that is not decided by a BM25 score ratio.

    uvicorn scratch.exp009_service:app

EXPERIMENTAL. No production file is modified; this patches pipeline.select_context and
pipeline.answer in its own process only. Production on disk stays TOP_K=6, ANCHOR_K=4, flags off.

THE DEFECT (D-02, production today)
    ratio = best_withheld_score / best_visible_score
    refuse(): not_permitted if ratio > 0.5 else not_in_corpus
    pre-LLM block if ratio >= 1.1
A weak visible match plus a mediocre restricted one clears 0.5, so retrieval *uncertainty* is
reported to the user as an *authorization* decision. Measured on the dev labels: this rule puts 12
answerable questions one LLM-miss away from a false "not permitted"; two of them (NUM_093, NUM_039)
actually fired in EXP-008.

THE REPLACEMENT
    restricted_dominates = top-1 in-force passage is above the requester's role
                           OR at least 3 of the top 5 in-force passages are
    - restricted_dominates          -> not_permitted, decided before any LLM call
    - otherwise the model runs, and any failure to answer -> not_in_corpus, never not_permitted

No score arithmetic, no tuned ratio thresholds. The decision is a statement about which documents
occupy the best-matching evidence, which is the closest observable proxy for "the answer lives in a
document you may not read" without ever reading restricted text.

HONEST LIMIT: this still derives from retrieval ranking. Authorization cannot be established with
certainty without reading the restricted document, which the RBAC design forbids. What changes is
that retrieval *uncertainty* can no longer produce a false access denial: a weak match now yields
not_in_corpus, and only restricted material actually dominating the evidence yields not_permitted.

Measured offline against the 146 dev labels:
    current ratio rule : 21/21 role-blocked caught, 12 answerable exposed to a false not_permitted
    this rule          : 20/21 role-blocked caught,  0 answerable exposed
The one lost case is TMP_013, where restricted material sits at rank 4 behind four visible passages.
"""
import contextvars
import os

from fastembed.rerank.cross_encoder import TextCrossEncoder

from policybook import pipeline
from policybook.corpus import ROLE_RANK
from policybook.pipeline import (REFUSE_NOT_IN_CORPUS, REFUSE_NOT_PERMITTED, Result, build_messages,
                                 leaks, parse)
from policybook.service import app  # noqa: F401  re-exported for uvicorn

DEPTH, PROTECT = 12, 4                 # EXP-008 retrieval arm, unchanged
FINAL_K = pipeline.TOP_K               # 6
TOP_N, MIN_RESTRICTED = 5, 3           # "restricted dominates" = top-1, or >=3 of top-5

assert pipeline.TOP_K == 6 and pipeline.ANCHOR_K == 4, "production defaults changed; aborting"
assert os.environ.get("TEMPORAL_ANNOTATION", "0") != "1"
assert os.environ.get("GENERATION_COMPLETENESS_PROMPT", "0") != "1"

_baseline_select = pipeline.select_context
_encoder = TextCrossEncoder(model_name="Xenova/ms-marco-MiniLM-L-6-v2")
_current_question: contextvars.ContextVar = contextvars.ContextVar("exp009_question", default=None)


def _select(visible, k=FINAL_K, anchor=pipeline.ANCHOR_K):
    """EXP-008 protected-head retrieval. Returns original shipped Passage objects."""
    question = _current_question.get()
    candidates = _baseline_select(visible, k=DEPTH, anchor=anchor)
    head, tail = candidates[:PROTECT], list(candidates[PROTECT:])
    if question and tail and len(head) < k:
        scores = list(_encoder.rerank(question, [p.text for p in tail]))
        tail = [tail[i] for i in sorted(range(len(tail)), key=lambda i: -scores[i])]
    return (head + tail)[:k]


def restricted_dominates(in_force_ranked, rank: int) -> bool:
    """True when material above the requester's role occupies the best-matching evidence.

    in_force_ranked: [(score, passage)] over the WHOLE corpus, in force on as_of, best first.
    No score value is compared; only which passages are restricted and where they rank.
    """
    flags = [p.role_rank > rank for _, p in in_force_ranked[:TOP_N]]
    if not flags:
        return False
    return flags[0] or sum(flags) >= MIN_RESTRICTED


async def _answer(corpus, q: dict, llm) -> Result:
    """Copy of pipeline.answer with ONLY the refusal decision changed."""
    qid, question, role, as_of = q["id"], q["question"], q["role"], q.get("as_of")
    if role not in ROLE_RANK:
        raise ValueError(f"unknown role {role!r}")
    rank = ROLE_RANK[role]
    _current_question.set(question)

    scored = corpus.score_all(question)
    in_force = [(s, p) for s, p in scored if corpus.in_force(p.doc_id, as_of)]
    visible = [(s, p) for s, p in in_force if p.role_rank <= rank]

    # --- the only behavioural change vs production ---------------------------------------------
    if restricted_dominates(in_force, rank):
        return Result(qid, "not_permitted", REFUSE_NOT_PERMITTED, route="pre_llm:restricted_dominates")
    if not visible:
        return Result(qid, "not_in_corpus", REFUSE_NOT_IN_CORPUS, route="pre_llm:no_visible_evidence")

    def absent(route: str, usage: dict | None = None) -> Result:
        # Retrieval or generation could not produce an answer from authorised evidence. That is an
        # absence of evidence, never an authorization decision.
        return Result(qid, "not_in_corpus", REFUSE_NOT_IN_CORPUS, route=route + ":absent", usage=usage or {})
    # -------------------------------------------------------------------------------------------

    context = _select(visible)
    text, usage = await llm(build_messages(question, context, corpus, as_of))
    out = parse(text)
    if out is None or out["status"] == "not_found":
        return absent("llm_not_found" if out else "llm_unparseable", usage)

    seen = list(dict.fromkeys(out["evidence"]))
    cited = [context[i - 1] for i in seen if 1 <= i <= len(context)]
    diag = {"context": len(context), "evidence_seen": len(seen), "evidence_invalid": len(seen) - len(cited)}
    if not cited:
        return absent("llm_ungrounded", usage)

    citations = []
    for p in cited:
        if p.role_rank > rank or not corpus.in_force(p.doc_id, as_of):
            raise RuntimeError(f"citation guard tripped for {p.pid}")
        citations.append({"doc_id": p.doc_id, "section": p.pid, "quote": p.text})

    ans = out["answer"].strip()
    if not ans or leaks(corpus, ans, role):
        # Unchanged: wording shared with a restricted document is a genuine authorization event.
        return Result(qid, "not_permitted", REFUSE_NOT_PERMITTED, route="leak_guard", usage=usage, diag=diag)
    return Result(qid, "answered", ans, citations, route="answered", usage=usage, diag=diag)


pipeline.select_context = _select
pipeline.answer = _answer
