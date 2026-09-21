"""EXP-010: the production service with corpus-derived query expansion (alpha=0.35) patched in.

    uvicorn scratch.exp010_service:app --port 8082

EXPERIMENTAL. No production file is modified. This replaces exactly ONE attribute in this process,
Corpus.score_all, so the query that BM25 scores is expanded and nothing else changes: same prompt,
same model, same provider, same TOP_K=6 / ANCHOR_K=4, same anchor selection, same citation
construction, same RBAC, same temporal logic, same validators, same refusal texts.

HONEST NOTE ON SCOPE
    pipeline.answer derives its refusal routing from the SAME score_all call
    (ratio = best withheld / best visible). Expanding the query therefore also perturbs that ratio.
    That is a true consequence of expanding the query rather than a second change smuggled in, and it
    is what production would do if this were adopted - but it means a refusal-status change in this
    run is attributable to expansion, not isolated from it. Reported, not hidden.

The expansion vocabulary (morphology classes, intent terms) is derived from the corpus by
scratch/evidence_map.py + scratch/query_expansion.py. No question id, gold passage or grader label is
read anywhere on the request path.
"""
import os

from policybook.corpus import Corpus
from policybook.service import app  # noqa: F401  re-exported for uvicorn
from policybook import pipeline

import scratch.query_expansion as QE

ALPHA = 0.35

assert pipeline.TOP_K == 6 and pipeline.ANCHOR_K == 4, "production defaults changed; aborting"
assert pipeline.BLOCK_RATIO == 1.1 and pipeline.SOFT_RATIO == 0.5, "refusal thresholds changed; aborting"
assert os.environ.get("TEMPORAL_ANNOTATION", "0") != "1", "TEMPORAL_ANNOTATION must stay off"
assert os.environ.get("GENERATION_COMPLETENESS_PROMPT", "0") != "1", "completeness prompt must stay off"

_baseline_score_all = Corpus.score_all


def _expanded_score_all(self, query: str):
    """Production BM25, weighted: original query terms at 1.0, corpus-derived expansions at ALPHA.

    Scored against SELF's own index, so the Passage objects handed downstream are the service's own.
    """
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
