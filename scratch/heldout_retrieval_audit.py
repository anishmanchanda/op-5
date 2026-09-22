"""Retrieval distribution-shift audit: 146 dev vs 272 held-out questions.

Offline only. No LLM/API calls, no production file touched. Uses the frozen EXP-010 retrieval
(BM25 + query expansion alpha=0.35 + anchor selection, TOP_K=6, ANCHOR_K=4) exactly as
scratch/exp013_preflight.py installs it, and asserts the dev context hash before measuring.

Signals are computed on the VISIBLE, IN-FORCE ranking - i.e. after the per-question role and
temporal filters - because that is the ranking select_context() actually sees.

Gold-based figures are computed for DEV ONLY. The held-out set ships with gold withheld; no gold is
invented and no correctness is estimated.
"""
from __future__ import annotations

import hashlib, json, pathlib, statistics
from collections import Counter

from scratch.exp013_preflight import context_map          # installs the frozen retrieval patch
import scratch.query_expansion as QE
from policybook.corpus import Corpus, ROLE_RANK, tokens as corpus_tokens
from policybook import pipeline

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "results/raw/heldout-retrieval-audit"
TOP_K, ANCHOR_K = pipeline.TOP_K, pipeline.ANCHOR_K
assert (TOP_K, ANCHOR_K) == (6, 4), "frozen retrieval changed; aborting"


def pctl(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, max(0, round(q * len(xs) + 0.5) - 1))], 4)


def dist(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    return {"n": len(xs), "mean": round(statistics.mean(xs), 4),
            "p25": pctl(xs, .25), "p50": pctl(xs, .50), "p75": pctl(xs, .75),
            "p90": pctl(xs, .90), "p95": pctl(xs, .95),
            "min": round(min(xs), 4), "max": round(max(xs), 4)}


def measure(corpus: Corpus, rows: list[dict], label: str):
    per = []
    for r in rows:
        rank = ROLE_RANK[r["role"]]
        as_of = r.get("as_of")
        scored = corpus.score_all(r["question"])
        visible = [(s, p) for s, p in scored if p.role_rank <= rank and corpus.in_force(p.doc_id, as_of)]
        sel = pipeline.select_context(visible, TOP_K, ANCHOR_K)
        sc = [s for s, _ in visible]

        top1 = sc[0] if sc else 0.0
        top6 = sc[5] if len(sc) > 5 else None
        r7 = sc[6] if len(sc) > 6 else None
        gap67 = (top6 - r7) if (top6 is not None and r7 is not None) else None
        # Absolute BM25 scores are not comparable across questions of different length, so the
        # ratio is the figure to compare across sets.
        gap67_rel = (gap67 / top1) if (gap67 is not None and top1 > 0) else None

        flat6 = [p for _, p in visible[:6]]
        flat20 = [p for _, p in visible[:20]]
        top_doc = visible[0][1].doc_id if visible else None
        anchor_share = sum(1 for p in sel if p.doc_id == top_doc)

        sum20 = sum(sc[:20]) or 1.0
        top_doc_mass = sum(s for s, p in visible[:20] if p.doc_id == top_doc) / sum20

        weights, _ = QE.expand(r["question"], morph=True, quant=True, intent=True, alpha=0.35)

        rec = {
            "id": r["id"], "role": r["role"], "as_of": as_of,
            "top1": top1, "top6": top6, "rank7": r7, "gap_6_7": gap67, "gap_6_7_rel": gap67_rel,
            "distinct_docs_top6_flat": len({p.doc_id for p in flat6}),
            "distinct_docs_selected": len({p.doc_id for p in sel}),
            "distinct_docs_top20": len({p.doc_id for p in flat20}),
            "anchor_passages_in_context": anchor_share,
            "anchor_saturated": anchor_share >= ANCHOR_K,
            "top1_over_sum20": round(top1 / sum20, 4),
            "top_doc_mass_top20": round(top_doc_mass, 4),
            "query_tokens": len(corpus_tokens(r["question"])),
            "query_terms_expanded": len(weights),
            "visible_passages": len(visible), "context_size": len(sel),
        }

        gold = [c["section"] for c in (r.get("gold_citations") or [])]
        if gold:
            order = [p.pid for _, p in visible]
            ranks = [order.index(g) + 1 for g in gold if g in order]
            rec["gold_rank"] = min(ranks) if ranks else None
            rec["gold_in_selected"] = any(p.pid in gold for p in sel)
            for k in (6, 12, 20):
                rec[f"gold_in_top{k}_flat"] = any(p.pid in gold for _, p in visible[:k])
        per.append(rec)

    keys = ["top1", "top6", "rank7", "gap_6_7", "gap_6_7_rel", "distinct_docs_top6_flat",
            "distinct_docs_selected", "distinct_docs_top20", "anchor_passages_in_context",
            "top1_over_sum20", "top_doc_mass_top20", "query_tokens", "query_terms_expanded",
            "visible_passages"]
    summary = {"label": label, "questions": len(rows),
               "distributions": {k: dist([p.get(k) for p in per]) for k in keys},
               "anchor_share_counts": dict(sorted(Counter(p["anchor_passages_in_context"] for p in per).items())),
               "anchor_saturated_rate": round(sum(p["anchor_saturated"] for p in per) / len(per), 4),
               "context_size_counts": dict(sorted(Counter(p["context_size"] for p in per).items())),
               "roles": dict(Counter(p["role"] for p in per))}

    withgold = [p for p in per if "gold_in_selected" in p]
    if withgold:
        n = len(withgold)
        summary["gold"] = {
            "questions_with_gold": n,
            "recall_at_6_flat": round(sum(p["gold_in_top6_flat"] for p in withgold) / n, 4),
            "recall_at_12_flat": round(sum(p["gold_in_top12_flat"] for p in withgold) / n, 4),
            "recall_at_20_flat": round(sum(p["gold_in_top20_flat"] for p in withgold) / n, 4),
            "recall_selected_context": round(sum(p["gold_in_selected"] for p in withgold) / n, 4),
            "gold_rank": dist([p["gold_rank"] for p in withgold if p["gold_rank"]]),
            "gold_rank_1_count": sum(1 for p in withgold if p.get("gold_rank") == 1),
        }
    return summary, per


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    c, m = context_map()
    h = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()[:24]
    assert h == "58b6244f379fbb58a4fa2af9", f"retrieval drifted: {h}"
    print(f"frozen retrieval verified: context hash {h}\n")

    dev = [json.loads(l) for l in open(ROOT / "vendor/OP-05/questions_dev.jsonl")]
    held = [json.loads(l) for l in open(ROOT / "vendor/OP-05/questions_heldout.jsonl")]

    s_dev, p_dev = measure(c, dev, "dev-146")
    s_held, p_held = measure(c, held, "heldout-272")
    # Sensitivity arm: dev's 146 contains 27 labelled OOC/role-blocked questions; held-out's
    # composition is unknown, so the gold-bearing 119 are measured separately as a control.
    s_devg, _ = measure(c, [r for r in dev if r.get("gold_citations")], "dev-119-gold-bearing")

    json.dump({"frozen_context_hash": h,
               "config": {"TOP_K": TOP_K, "ANCHOR_K": ANCHOR_K, "alpha": 0.35,
                          "retriever": "BM25 + corpus-derived query expansion + anchor selection"},
               "dev": s_dev, "heldout": s_held, "dev_gold_bearing_only": s_devg},
              open(OUT / "summary.json", "w"), indent=2)
    with open(OUT / "per_question.jsonl", "w") as f:
        for p in p_dev:  f.write(json.dumps({"set": "dev", **p}) + "\n")
        for p in p_held: f.write(json.dumps({"set": "heldout", **p}) + "\n")
    print(f"wrote {OUT/'summary.json'} and per_question.jsonl")
