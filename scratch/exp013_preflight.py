"""Verify the frozen retrieval: selected six passages per question must hash to EXP-010/012's value."""
import hashlib, json, pathlib
from policybook.corpus import Corpus, ROLE_RANK
from policybook import pipeline
import scratch.query_expansion as QE

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALPHA = 0.35

def expanded_score_all(self, query):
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

Corpus.score_all = expanded_score_all

def context_map():
    c = Corpus(str(ROOT / "vendor/OP-05/corpus"))
    out = {}
    for r in map(json.loads, open(ROOT / "vendor/OP-05/questions_dev.jsonl")):
        rank = ROLE_RANK[r["role"]]
        scored = c.score_all(r["question"])
        visible = [(s, p) for s, p in scored if p.role_rank <= rank and c.in_force(p.doc_id, r.get("as_of"))]
        out[r["id"]] = [p.pid for p in pipeline.select_context(visible)]
    return c, out

if __name__ == "__main__":
    EXPECTED = "58b6244f379fbb58a4fa2af9"
    c, m = context_map()
    h = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()[:24]
    assert h == EXPECTED, f"retrieval drifted: {h} != {EXPECTED}"
    print(f"context hash {h} OK  ({len(m)} questions, {sum(len(v) for v in m.values())} selected passages)")
