"""EXP-012: EXP-010 retrieval, unchanged, plus the ABLATED evidence-aware prompt.

    uvicorn scratch.exp012_service:app --port 8084

EXPERIMENTAL. No production file modified. Patched in this process only:
    Corpus.score_all        <- identical to EXP-010 / EXP-011 (query expansion, alpha=0.35)
    pipeline.build_messages <- content-grounding rules only

Ablation of EXP-011. KEPT: grounding, relevance, qualifiers, exceptions, amendment grounding,
evidence-id discipline, conciseness. REMOVED: the AS_OF section, the anti-refusal rule, the
explicit-arithmetic rule. Nothing was added to compensate for the removals.

ONE JUDGEMENT CALL, STATED: the conflict rule ("if evidence conflicts, say which governs and why")
is kept. It is not on the brief's keep list, but it is also not on its remove list, and it is part
of the PRODUCTION prompt that dev-002 and EXP-010 both ran. Keeping it is therefore not an addition
to the baseline - dropping it would be a second, unrequested ablation. It is the only thing holding
the contradiction slice (n=8) at 1.000, where a single miss scores 0.875 and fails the 0.88 bar.
Likewise the plain "if the evidence does not state what is asked, return not_found" line is retained:
that is the production status contract, not anti-refusal language.

Everything else is untouched: same model/provider/temperature, TOP_K=6, ANCHOR_K=4, anchor selection,
citation construction, RBAC, temporal filtering, validators, refusal texts, same JSON contract.
No passage is labelled gold/primary/authoritative; the six items are numbered exactly as production.
"""
import os

from policybook.corpus import Corpus
from policybook.service import app  # noqa: F401  re-exported for uvicorn
from policybook import pipeline, temporal

import scratch.query_expansion as QE

ALPHA = 0.35

assert pipeline.TOP_K == 6 and pipeline.ANCHOR_K == 4, "production defaults changed; aborting"
assert pipeline.BLOCK_RATIO == 1.1 and pipeline.SOFT_RATIO == 0.5, "refusal thresholds changed; aborting"
assert os.environ.get("TEMPORAL_ANNOTATION", "0") != "1"
assert os.environ.get("GENERATION_COMPLETENESS_PROMPT", "0") != "1"


def _expanded_score_all(self, query: str):
    weights, _ = QE.expand(query, morph=True, quant=True, intent=True, alpha=ALPHA)
    k1, b, avgdl = self.k1, self.b, self.avgdl
    out = []
    for i, p in enumerate(self.passages):
        tf, s = self.tf[i], 0.0
        for t, w in weights.items():
            f = tf.get(t)
            if f:
                idf = self.idf.get(t)
                if idf:
                    s += w * idf * f * (k1 + 1) / (f + k1 * (1 - b + b * self.dl[i] / avgdl))
        out.append((s, p))
    out.sort(key=lambda x: -x[0])
    return out


Corpus.score_all = _expanded_score_all

SYSTEM_ABLATED = """You are a compliance assistant. Answer ONLY from the numbered evidence supplied.
- Use only facts in the evidence: nothing from outside it, nothing from an item not about what was asked.
- If the evidence does not state what is asked, return "not_found".
- Keep every qualifier, condition, threshold, eligibility test and scope limit that changes the meaning; dropping one makes the answer wrong.
- Keep the general rule and any proviso distinct; never state an exception as the rule.
- Never invent an amendment, date or later rule; mention one only where the evidence states it and the question needs it.
- If evidence conflicts, say which governs and why (later version; specific over general; Harbour policy where stricter).
- Cite the numbers of the evidence items you actually used, and invent none.
- Answer directly and briefly; do not restate evidence you did not use.
Reply with JSON only: {"status": "answered" or "not_found", "answer": "...", "evidence": [numbers you used]}"""


def _build_messages(question, passages, corpus, as_of=None):
    """Same six passages, same numbering, same original text. No AS_OF is shown to the model."""
    blocks = []
    for i, p in enumerate(passages, 1):
        d = corpus.docs[p.doc_id]
        block = f"[{i}] {d.title} (effective {d.effective_date})\n{p.text.strip()}"
        note = temporal.annotate(p.text, as_of)   # off by default, kept for parity
        if note:
            block += f"\n{note}"
        blocks.append(block)
    user = (f"QUESTION: {question}\n\nRETRIEVED EVIDENCE:\n\n" + "\n\n".join(blocks)
            + "\n\nTASK: answer the question from the evidence above.")
    return [{"role": "system", "content": SYSTEM_ABLATED},
            {"role": "user", "content": user}]


pipeline.build_messages = _build_messages
