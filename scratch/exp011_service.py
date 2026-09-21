"""EXP-011: EXP-010 retrieval, unchanged, plus an evidence-aware generation prompt.

    uvicorn scratch.exp011_service:app --port 8083

EXPERIMENTAL. No production file is modified. Patched in this process only:
    Corpus.score_all      <- identical to EXP-010 (query expansion, alpha=0.35)
    pipeline.build_messages <- structured evidence packet + evidence-aware rules

Everything else is untouched: same model/provider/temperature, TOP_K=6, ANCHOR_K=4, anchor selection,
citation construction, RBAC, temporal filtering, validators, refusal texts, and the SAME JSON output
contract {"status", "answer", "evidence":[numbers]} that pipeline.parse already enforces.

NO PASSAGE IS LABELLED. The packet numbers the six items [1]..[6] exactly as production does and says
nothing about rank, authority or which one is "the" answer - the model decides.

DELIBERATE DEVIATION FROM THE PRODUCTION DESIGN, flagged rather than buried:
    Production never shows as_of to the model; temporal filtering is done in code and the temporal
    slice scores 1.000 because of that. The EXP-011 brief asks for an AS_OF section and a rule that
    respects it, so as_of IS shown here. That is a real risk to a currently-passing bar with no
    upside available on it, and the temporal slice is reported accordingly.

TOKEN BUDGET is the binding constraint: EXP-010 measured 928.7 input tokens against a <=1005 bar, so
the rules below were written to a character budget, not to taste.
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

# --- retrieval: byte-for-byte the EXP-010 arm -------------------------------------------------------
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

# --- generation: the only other change --------------------------------------------------------------
SYSTEM_EVIDENCE_AWARE = """You are a compliance assistant. Answer ONLY from the numbered evidence supplied.
- If the evidence states what is asked, answer it. Return "not_found" only when it does not; never refuse because the subject is regulated.
- Use only facts in the evidence: nothing from outside it, nothing from an item not about what was asked.
- Keep every qualifier, condition, threshold, eligibility test and scope limit that changes the meaning; dropping one makes the answer wrong.
- Keep the general rule and any proviso distinct; never state an exception as the rule.
- Answer as at AS_OF; apply a later amendment only if asked about it.
- If evidence conflicts, say which governs and why (later version; specific over general; Harbour policy where stricter).
- For arithmetic or dates, compute in one line, keep units consistent, and give the quantity asked for, not an intermediate.
- Answer directly and briefly; do not restate evidence you did not use.
Reply with JSON only: {"status": "answered" or "not_found", "answer": "...", "evidence": [numbers you used]}"""


def _build_messages(question, passages, corpus, as_of=None):
    """Structured evidence packet. Same numbering and same original passage text as production."""
    blocks = []
    for i, p in enumerate(passages, 1):
        d = corpus.docs[p.doc_id]
        block = f"[{i}] {d.title} (effective {d.effective_date})\n{p.text.strip()}"
        note = temporal.annotate(p.text, as_of)   # off by default, kept for parity
        if note:
            block += f"\n{note}"
        blocks.append(block)
    user = (f"QUESTION: {question}\n"
            + (f"AS_OF: {as_of}\n" if as_of else "")
            + "\nRETRIEVED EVIDENCE:\n\n" + "\n\n".join(blocks)
            + "\n\nTASK: answer the question from the evidence above.")
    return [{"role": "system", "content": SYSTEM_EVIDENCE_AWARE},
            {"role": "user", "content": user}]


pipeline.build_messages = _build_messages
