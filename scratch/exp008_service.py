"""EXP-008: the real service with EXP-007 protected-head retrieval patched in. EXPERIMENTAL.

    uvicorn scratch.exp008_service:app

Zero production files are modified. policybook/pipeline.py calls `select_context(visible)` and
policybook/service.py calls `pipeline.answer(...)` as module-global lookups, so replacing those two
attributes in this process swaps retrieval selection and nothing else. Production defaults on disk
stay TOP_K=6 / ANCHOR_K=4 with both experiment flags off.

Arm under test (EXP-007 best variant, d12_p4):
    BM25 -> anchor doc -> top 12 candidates
      -> protect BM25 ranks 0-3 unchanged, never reordered
      -> locally rerank candidates 4-11 (Xenova/ms-marco-MiniLM-L-6-v2, ONNX, no remote call)
      -> final 6

Everything downstream is untouched: same model, prompt, temperature, citation construction, RBAC,
temporal behaviour, refusal logic. The list returned holds the original shipped Passage objects, so
citation ids and quote text still come from passages.jsonl.

The reranker needs the question text, which select_context does not receive. Rather than change any
production signature, the question is published on a contextvar by a thin wrapper around
pipeline.answer and read by the patched selector.
"""
import contextvars
import os

from fastembed.rerank.cross_encoder import TextCrossEncoder

from policybook import pipeline
from policybook.service import app  # noqa: F401  re-exported for uvicorn

DEPTH = 12                    # candidate pool depth
PROTECT = 4                   # BM25 ranks 0..3 kept in place
FINAL_K = pipeline.TOP_K      # 6, unchanged

assert pipeline.TOP_K == 6 and pipeline.ANCHOR_K == 4, "production defaults changed; aborting"
assert os.environ.get("TEMPORAL_ANNOTATION", "0") != "1", "TEMPORAL_ANNOTATION must stay off"
assert os.environ.get("GENERATION_COMPLETENESS_PROMPT", "0") != "1", "completeness prompt must stay off"

_baseline_select = pipeline.select_context     # captured before patching, avoids recursion
_baseline_answer = pipeline.answer
_encoder = TextCrossEncoder(model_name="Xenova/ms-marco-MiniLM-L-6-v2")
_current_question: contextvars.ContextVar = contextvars.ContextVar("exp008_question", default=None)


def _select(visible, k=FINAL_K, anchor=pipeline.ANCHOR_K):
    question = _current_question.get()
    candidates = _baseline_select(visible, k=DEPTH, anchor=anchor)
    head, tail = candidates[:PROTECT], list(candidates[PROTECT:])
    if question and tail and len(head) < k:
        scores = list(_encoder.rerank(question, [p.text for p in tail]))
        tail = [tail[i] for i in sorted(range(len(tail)), key=lambda i: -scores[i])]
    final = (head + tail)[:k]
    assert len(final) <= k, "context larger than the baseline budget"
    return final


async def _answer(corpus, q, llm):
    _current_question.set(q["question"])
    return await _baseline_answer(corpus, q, llm)


pipeline.select_context = _select
pipeline.answer = _answer
