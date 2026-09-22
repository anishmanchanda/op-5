"""Experiments 2 & 3: does deterministic structural metadata actually fix the 9 retrieval misses?

READ-ONLY, OFFLINE, NO LLM CALLS. Imports (never modifies) policybook.corpus.Corpus and
policybook.pipeline.select_context so the role/date filtering and anchor+k=6 context-selection logic
under test is byte-identical to the frozen production baseline. Only the BM25 INDEX TEXT varies per
variant, via a standalone scratch BM25Index class (not touching corpus.py's own indexer). Citation
text (passage.text) is never altered - variants only add extra tokens to what gets scored, never to
what gets shown to a model or matched as a citation.
"""
import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from policybook.corpus import ROLE_RANK, Corpus, tokens  # noqa: E402  (read-only import)
from policybook.pipeline import select_context  # noqa: E402  (read-only import)

corpus = Corpus("vendor/OP-05/corpus")
meta = json.load(open("scratch/passage_metadata.json"))
dev = [json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl") if l.strip()]
gold_of = {q["id"]: q for q in dev}


class BM25Index:
    """Same math as policybook.corpus.Corpus._bm25_init/score_all, generalised to a supplied
    extra_tokens_fn so variants can be compared without touching the production indexer."""

    def __init__(self, passages, extra_tokens_fn, k1=1.2, b=0.75):
        self.passages = passages
        self.k1, self.b = k1, b
        # Base = tokens(doc.title + " " + text), matching policybook/corpus.py:92 exactly. Production's
        # baseline already includes the document title in every passage's index - confirmed by checking
        # the source rather than assuming - so "title" is not a separate variant, it's what baseline is.
        self.toks = [tokens((meta.get(p.pid, {}).get("doc_title") or "") + " " + p.text) + list(extra_tokens_fn(p))
                    for p in passages]
        self.dl = [len(t) for t in self.toks]
        self.avgdl = sum(self.dl) / max(len(self.dl), 1)
        df = Counter(t for toks in self.toks for t in set(toks))
        nn = len(passages)
        self.idf = {t: math.log(1 + (nn - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf = [Counter(t) for t in self.toks]

    def score_all(self, query):
        q = set(tokens(query))
        out = []
        for i, p in enumerate(self.passages):
            tf, s = self.tf[i], 0.0
            for t in q:
                f = tf.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.dl[i] / self.avgdl))
            out.append((s, p))
        out.sort(key=lambda x: -x[0])
        return out


def variant_tokens(name):
    def f(p):
        m = meta.get(p.pid, {})
        extra = []
        if name in ("C", "F"):
            extra += tokens(" ".join(m.get("regulation_refs", [])))
        if name in ("D", "F"):
            extra += tokens(" ".join(m.get("historical_labels", []) + m.get("amendment_notes", [])
                                     + m.get("version_keywords", [])))
        return extra
    return f


VARIANTS = {
    "baseline (production, unchanged)": None,  # uses corpus.score_all directly, not BM25Index
    "A. reproduction of baseline (sanity check, must match exactly)": variant_tokens("A"),
    "C. baseline + regulation/section refs": variant_tokens("C"),
    "D. baseline + amendment/version signals": variant_tokens("D"),
    "F. baseline + regulation refs + amendment signals": variant_tokens("F"),
}
# Note: "B. text + doc title" and "E. + title" from the original 6-variant design are dropped -
# baseline already includes doc.title (confirmed above), so they would be identical to A and C.

indexes = {name: (None if fn is None else BM25Index(corpus.passages, fn)) for name, fn in VARIANTS.items()}

RETRIEVAL_MISSES = ["indiafinbench_REG_177", "indiafinbench_REG_112", "indiafinbench_REG_086",
                    "indiafinbench_REG_167", "indiafinbench_NUM_010", "indiafinbench_NUM_107",
                    "indiafinbench_REG_180", "indiafinbench_REG_154", "indiafinbench_REG_172"]


def rank_and_context(scored, role_rank, as_of):
    visible = [(s, p) for s, p in scored if p.role_rank <= role_rank and corpus.in_force(p.doc_id, as_of)]
    ctx = [p.pid for p in select_context(visible)]
    return visible, ctx


def evaluate(index):
    ans_qs = [q for q in dev if q["expected_status"] == "answered"]
    hit1 = hit3 = hit6 = 0
    rr_sum = 0.0
    miss_rows = []
    for q in ans_qs:
        role_rank = ROLE_RANK[q["role"]]
        scored = corpus.score_all(q["question"]) if index is None else index.score_all(q["question"])
        visible, ctx = rank_and_context(scored, role_rank, q.get("as_of"))
        gold_secs = {c["section"] for c in q.get("gold_citations", [])}
        prank = next((i for i, (_, p) in enumerate(visible) if p.pid in gold_secs), None)
        if prank is not None:
            hit1 += prank < 1
            hit3 += prank < 3
            hit6 += prank < 6
            rr_sum += 1.0 / (prank + 1)
        if q["id"] in RETRIEVAL_MISSES:
            miss_rows.append((q["id"], prank, bool(gold_secs & set(ctx))))
    n = len(ans_qs)
    return {"recall@1": hit1 / n, "recall@3": hit3 / n, "recall@6": hit6 / n, "mrr": rr_sum / n, "misses": miss_rows}


print(f"{'variant':45s} {'recall@1':>9s} {'recall@3':>9s} {'recall@6':>9s} {'MRR':>7s} {'9-miss recovered':>18s}")
all_results = {}
for name, index in indexes.items():
    r = evaluate(index)
    recovered = sum(1 for _, _, in_ctx in r["misses"] if in_ctx)
    all_results[name] = r
    print(f"{name:45s} {r['recall@1']:9.3f} {r['recall@3']:9.3f} {r['recall@6']:9.3f} {r['mrr']:7.3f} {recovered:16d}/9")

print("\n" + "=" * 100)
print("Per-question detail on the 9 known retrieval misses (gold passage rank among visible passages; None = not visible at all)")
print("=" * 100)
for qid in RETRIEVAL_MISSES:
    q = gold_of[qid]
    print(f"\n{qid} | role={q['role']} as_of={q.get('as_of')}")
    print("  Q:", q["question"][:140])
    print("  gold section:", [c["section"] for c in q.get("gold_citations", [])])
    for name in indexes:
        row = next(r for r in all_results[name]["misses"] if r[0] == qid)
        _, rank, in_ctx = row
        print(f"    {name:45s} rank={str(rank):>4s}  in_top6_context={in_ctx}")

Path("scratch/retrieval_experiment_results.json").write_text(json.dumps(
    {name: {"recall@1": r["recall@1"], "recall@3": r["recall@3"], "recall@6": r["recall@6"], "mrr": r["mrr"],
            "misses": r["misses"]} for name, r in all_results.items()}, indent=1))
print("\nfull results written to scratch/retrieval_experiment_results.json")
