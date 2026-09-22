"""One question in, one graded record out.

    route (deterministic) -> LLM over visible, in-force passages -> citations built from passage ids
    -> guards (grounding, role overlap) -> {id, status, answer, citations}

The LLM only chooses wording and which numbered passages it relied on. It never sees a passage the
requester may not read, never sees a document that is not in force on as_of, and never writes a quote.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from . import temporal
from .corpus import ROLE_RANK, Corpus, Passage, norm

TOP_K = 6
# Retrieval misses are intra-document dilution, not vocabulary mismatch: on all ten dev misses BM25
# already ranked the right document first and the gold passage sat at rank 6-33 inside it. So the
# context is anchored on the top-scoring document before the rest of the ranking fills the slots.
# Dev recall of the gold passage: 0.908 flat top-6 -> 0.916 anchored, same token count.
ANCHOR_K = 4
# Routing thresholds on (best withheld BM25 score / best visible BM25 score). Set from dev evidence:
# answerable questions reach at most 0.84, role-blocked ones are 0.72, 0.99, 1.01 and then >= 1.29.
BLOCK_RATIO = 1.1   # at or above: a withheld passage is the better match; refuse without an LLM call
SOFT_RATIO = 0.5    # above this, "the visible passages don't say" is reported as not permitted, not absent

REFUSE_NOT_IN_CORPUS = ("Not in the book. The documents available to this assistant do not state an answer "
                        "to this question, so I cannot give one. Please raise it with the compliance team.")
REFUSE_NOT_PERMITTED = ("You are not permitted to see the material that answers this. It is held in a "
                        "document above your access level, so I cannot quote or summarise it. Please ask "
                        "a colleague with the required access or the compliance team.")

SYSTEM = """You are a compliance assistant. Answer ONLY from the numbered evidence supplied.
- Use only facts in the evidence: nothing from outside it, nothing from an item not about what was asked.
- If the evidence does not state what is asked, return "not_found".
- Keep every qualifier, condition, threshold, eligibility test and scope limit that changes the meaning; dropping one makes the answer wrong.
- Keep the general rule and any proviso distinct; never state an exception as the rule.
- Never invent an amendment, date or later rule; mention one only where the evidence states it and the question needs it.
- If evidence conflicts, say which governs and why (later version; specific over general; Harbour policy where stricter).
- Cite the numbers of the evidence items you actually used, and invent none.
- Answer directly and briefly; do not restate evidence you did not use.
Reply with JSON only: {"status": "answered" or "not_found", "answer": "...", "evidence": [numbers you used]}"""

# EXP-004 variant B, OFF BY DEFAULT (GENERATION_COMPLETENESS_PROMPT=1 to enable). Identical to SYSTEM
# except for the completeness rule: dev failures like REG_197 dropped a qualifier ("registered with
# the Board") that was present in the passage the model itself cited. This targets material
# completeness, not verbosity - a longer answer that buries the point is not the goal.
SYSTEM_COMPLETENESS = """You are a compliance assistant. Answer ONLY from the numbered passages supplied.
Rules:
- Use only facts stated in the passages. No outside knowledge. If the passages do not state what the question asks, return status "not_found".
- First decide exactly what the question asks for. Then check the passages for every material condition, exception, threshold, qualifier, date, scope limit and sub-clause attached to that point, and include the ones the answer needs to be correct. A rule stated without its material qualifier is a wrong answer.
- Do not drop a material condition to keep the answer short. Do not add requirements the passages do not state, and do not pad the answer with material the question did not ask about.
- If a passage says a rule was amended, substituted, omitted or superseded, say so and say which version applies.
- If passages conflict, say which one governs and why (later version; a specific rule over a general one; Harbour internal policy binds Harbour staff where it is stricter than the regulator).
- For calculations, show the arithmetic in one line.
- Answer the question directly. Paraphrase; do not copy long runs of passage text.
Reply with JSON only: {"status": "answered" or "not_found", "answer": "...", "evidence": [numbers of the passages that directly state the facts you used]}"""


def system_prompt() -> str:
    """Baseline unless explicitly opted in, so production stays byte-identical to dev-002."""
    return SYSTEM_COMPLETENESS if os.environ.get("GENERATION_COMPLETENESS_PROMPT", "0") == "1" else SYSTEM


@dataclass
class Result:
    id: str
    status: str
    answer: str
    citations: list[dict] = field(default_factory=list)
    route: str = ""
    usage: dict = field(default_factory=dict)
    diag: dict = field(default_factory=dict)

    def record(self) -> dict:
        return {"id": self.id, "status": self.status, "answer": self.answer, "citations": self.citations}


LLM = Callable[[list[dict]], Awaitable[tuple[str, dict]]]  # messages -> (text, usage)


def leaks(corpus: Corpus, answer: str, role: str, n: int = 12) -> bool:
    """The grader's deterministic role check: any n-token window of the answer inside a document above the role."""
    toks = norm(answer).split()
    if len(toks) < n:
        return False
    windows = {" ".join(toks[i:i + n]) for i in range(len(toks) - n + 1)}
    rank = ROLE_RANK[role]
    return any(w in corpus.norm_text[d.doc_id] for d in corpus.docs.values() if d.role_rank > rank for w in windows)


def select_context(visible: list[tuple[float, Passage]], k: int = TOP_K, anchor: int = ANCHOR_K) -> list[Passage]:
    """Up to `anchor` passages from the best-scoring document, then the rest of the ranking, capped at k."""
    if not visible:
        return []
    top_doc = visible[0][1].doc_id
    same = [p for _, p in visible if p.doc_id == top_doc][:anchor]
    chosen = {p.pid for p in same}
    return (same + [p for _, p in visible if p.pid not in chosen])[:k]


def build_messages(question: str, passages: list[Passage], corpus: Corpus, as_of: str | None = None) -> list[dict]:
    blocks = []
    for i, p in enumerate(passages, 1):
        d = corpus.docs[p.doc_id]
        block = f"[{i}] {d.title} (effective {d.effective_date})\n{p.text.strip()}"
        # Model-facing only. The citation quote below is still the unmodified passage text.
        note = temporal.annotate(p.text, as_of)
        if note:
            block += f"\n{note}"
        blocks.append(block)
    user = (f"QUESTION: {question}\n\nRETRIEVED EVIDENCE:\n\n" + "\n\n".join(blocks)
            + "\n\nTASK: answer the question from the evidence above.")
    return [{"role": "system", "content": system_prompt()},
            {"role": "user", "content": user}]


def parse(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if obj.get("status") not in ("answered", "not_found") or not isinstance(obj.get("answer", ""), str):
        return None
    ev = obj.get("evidence") or []
    obj["evidence"] = [int(e) for e in ev if isinstance(e, (int, str)) and str(e).strip().isdigit()] if isinstance(ev, list) else []
    return obj


async def answer(corpus: Corpus, q: dict, llm: LLM) -> Result:
    qid, question, role, as_of = q["id"], q["question"], q["role"], q.get("as_of")
    if role not in ROLE_RANK:
        raise ValueError(f"unknown role {role!r}")
    rank = ROLE_RANK[role]

    scored = corpus.score_all(question)
    visible = [(s, p) for s, p in scored if p.role_rank <= rank and corpus.in_force(p.doc_id, as_of)]
    withheld = [s for s, p in scored if p.role_rank > rank and corpus.in_force(p.doc_id, as_of)]
    best_visible = visible[0][0] if visible else 0.0
    best_withheld = withheld[0] if withheld else 0.0
    ratio = best_withheld / best_visible if best_visible > 0 else (float("inf") if best_withheld > 0 else 0.0)

    def refuse(route: str, usage: dict | None = None) -> Result:
        if ratio > SOFT_RATIO:
            return Result(qid, "not_permitted", REFUSE_NOT_PERMITTED, route=route + ":blocked", usage=usage or {})
        return Result(qid, "not_in_corpus", REFUSE_NOT_IN_CORPUS, route=route + ":absent", usage=usage or {})

    if ratio >= BLOCK_RATIO or best_visible == 0:
        return refuse("pre_llm")

    context = select_context(visible)
    text, usage = await llm(build_messages(question, context, corpus, as_of))
    out = parse(text)
    if out is None or out["status"] == "not_found":
        return refuse("llm_not_found" if out else "llm_unparseable", usage)

    seen = list(dict.fromkeys(out["evidence"]))
    cited = [context[i - 1] for i in seen if 1 <= i <= len(context)]
    # An id outside the supplied range is the model inventing evidence. Dropped here, but counted:
    # a model that does this often is the wrong model for this protocol.
    diag = {"context": len(context), "evidence_seen": len(seen), "evidence_invalid": len(seen) - len(cited)}
    if not cited:  # an answer with no passage behind it is exactly the fabrication we refuse to ship
        return refuse("llm_ungrounded", usage)

    citations = []
    for p in cited:
        # Defence in depth: holds by construction; if it ever fails, nothing is released.
        if p.role_rank > rank or not corpus.in_force(p.doc_id, as_of):
            raise RuntimeError(f"citation guard tripped for {p.pid}")
        citations.append({"doc_id": p.doc_id, "section": p.pid, "quote": p.text})

    ans = out["answer"].strip()
    if not ans or leaks(corpus, ans, role):
        # Wording shared with a restricted document. Fail closed rather than risk a role violation.
        return Result(qid, "not_permitted", REFUSE_NOT_PERMITTED, route="leak_guard", usage=usage, diag=diag)
    return Result(qid, "answered", ans, citations, route="answered", usage=usage, diag=diag)
