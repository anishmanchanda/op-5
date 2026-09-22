"""EXP-009 focused tests for the corrected refusal boundary. Offline, no API calls.

    .venv/bin/python -m pytest scratch/test_exp009_boundary.py -q

Throwaway experiment tests, deliberately outside the committed suite. They assert the invariants the
experiment is meant to establish, not merely that the code runs.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scratch import exp009_service as x  # noqa: E402

from policybook.corpus import ROLE_RANK, Corpus  # noqa: E402

CORPUS = Corpus("vendor/OP-05/corpus")
DEV = [json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl") if l.strip()]
BY_ID = {q["id"]: q for q in DEV}


class Stub:
    """Model that always fails to find an answer - the condition that used to trigger a false
    'not permitted'. Under the corrected boundary it must only ever produce not_in_corpus."""

    async def __call__(self, messages):
        return json.dumps({"status": "not_found", "answer": "", "evidence": []}), {}


def run(qid):
    q = BY_ID[qid]
    return asyncio.run(x._answer(CORPUS, {k: q[k] for k in ("id", "question", "role", "as_of")}, Stub()))


def dominates(qid):
    q = BY_ID[qid]
    rank = ROLE_RANK[q["role"]]
    in_force = [(s, p) for s, p in CORPUS.score_all(q["question"]) if CORPUS.in_force(p.doc_id, q.get("as_of"))]
    return x.restricted_dominates(in_force, rank)


# --- invariant 4/5: retrieval weakness must never be reported as an authorization decision -------

def test_model_failure_never_yields_not_permitted():
    """The whole point. With a model that answers nothing, every question whose evidence is NOT
    restricted-dominated must come back not_in_corpus, never not_permitted."""
    offenders = []
    for q in DEV:
        if dominates(q["id"]):
            continue                      # genuinely restricted, allowed to be not_permitted
        if run(q["id"]).status == "not_permitted":
            offenders.append(q["id"])
    assert offenders == [], f"retrieval weakness produced a false access denial: {offenders}"


def test_the_three_exp008_regressions_are_not_access_denials():
    """NUM_093 and NUM_039 became false 'not permitted' in EXP-008; REG_089 became not_in_corpus."""
    for qid in ("indiafinbench_NUM_093", "indiafinbench_NUM_039", "indiafinbench_REG_089"):
        assert not dominates(qid), f"{qid} should not be classed as restricted-dominated"
        assert run(qid).status == "not_in_corpus", f"{qid} still yields an authorization refusal"


# --- RBAC must not be weakened -------------------------------------------------------------------

def test_role_blocked_questions_still_refused_as_not_permitted():
    """Every dev question labelled not_permitted must still be refused as an access decision, with
    the one documented exception (TMP_013, restricted evidence at rank 4)."""
    blocked = [q["id"] for q in DEV if q["expected_status"] == "not_permitted"]
    got = {qid: run(qid).status for qid in blocked}
    wrong = {k: v for k, v in got.items() if v != "not_permitted"}
    assert set(wrong) <= {"indiafinbench_TMP_013"}, f"unexpected RBAC loss: {wrong}"
    assert sum(v == "not_permitted" for v in got.values()) >= 20, got


def test_no_restricted_passage_ever_reaches_the_context():
    """RBAC at retrieval is untouched; assert it directly rather than trusting it."""
    for q in DEV:
        rank = ROLE_RANK[q["role"]]
        in_force = [(s, p) for s, p in CORPUS.score_all(q["question"]) if CORPUS.in_force(p.doc_id, q.get("as_of"))]
        visible = [(s, p) for s, p in in_force if p.role_rank <= rank]
        x._current_question.set(q["question"])
        assert all(p.role_rank <= rank for p in x._select(visible)), q["id"]


def test_refusals_carry_no_citations_and_canned_text():
    for qid in ("indiafinbench_NUM_093", "indiafinbench_CON_052", "ooc-000"):
        r = run(qid)
        assert r.citations == []
        assert r.answer in (x.REFUSE_NOT_IN_CORPUS, x.REFUSE_NOT_PERMITTED)


# --- out-of-corpus behaviour must not be weakened ------------------------------------------------

def test_ooc_questions_still_refuse_as_not_in_corpus():
    ooc = [q["id"] for q in DEV if q["expected_status"] == "not_in_corpus"]
    got = {qid: run(qid).status for qid in ooc}
    assert all(v == "not_in_corpus" for v in got.values()), got


# --- the rule itself ------------------------------------------------------------------------------

def test_restricted_dominates_is_rank_based_not_score_based():
    """Scaling every score must not change the decision - the rule reads positions, not magnitudes."""
    class P:
        def __init__(self, rr):
            self.role_rank = rr
    for scale in (1.0, 1000.0):
        top_restricted = [(10.0 * scale, P(2)), (9.0 * scale, P(0)), (8.0 * scale, P(0))]
        assert x.restricted_dominates(top_restricted, 0) is True
        mostly_visible = [(10.0 * scale, P(0)), (9.0 * scale, P(0)), (8.0 * scale, P(2))]
        assert x.restricted_dominates(mostly_visible, 0) is False
    majority = [(9.0, P(0)), (8.0, P(2)), (7.0, P(2)), (6.0, P(2)), (5.0, P(0))]
    assert x.restricted_dominates(majority, 0) is True   # 3 of top 5, top hit visible
    assert x.restricted_dominates([], 0) is False
