"""EXP-007 phase 1: protected-head fusion. Keep BM25's confident head, rerank only the deep tail.

OFFLINE, retrieval only. No remote call of any kind. Local ONNX cross-encoder from EXP-006
(Xenova/ms-marco-MiniLM-L-6-v2) reused; no new model, no embeddings, no hybrid retrieval.
requirements.txt untouched. Production imported read-only; TOP_K/ANCHOR_K unchanged.

Variant: final = BM25 head[:P] (original order, untouched) + rerank(tail)[:6-P].
P=0 reproduces EXP-006 (full rerank). P=6 would be exactly the baseline (no reranking at all).
Passage objects flow through untouched, so shipped passage_ids and citation text are preserved.
"""
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastembed.rerank.cross_encoder import TextCrossEncoder  # noqa: E402

from policybook.corpus import ROLE_RANK, Corpus  # noqa: E402  read-only
from policybook.pipeline import ANCHOR_K, TOP_K, build_messages, select_context  # noqa: E402  read-only

FINAL_K = TOP_K
DEPTHS = [12, 20]
PROTECT = [0, 1, 2, 3, 4, 5]
CHARS_PER_TOKEN = 4.593  # calibrated in EXP-005 against dev-004a's measured 917.7 input tokens
KNOWN_9 = ["indiafinbench_REG_177", "indiafinbench_REG_112", "indiafinbench_REG_086",
           "indiafinbench_REG_167", "indiafinbench_NUM_010", "indiafinbench_NUM_107",
           "indiafinbench_REG_180", "indiafinbench_REG_154", "indiafinbench_REG_172"]

corpus = Corpus("vendor/OP-05/corpus")
dev = [json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl") if l.strip()]
graded = [q for q in dev if q.get("expected_status") == "answered" and q.get("gold_citations")]
encoder = TextCrossEncoder(model_name="Xenova/ms-marco-MiniLM-L-6-v2")

variants = {}
baseline = {}
anchor_of = {}
rerank_ms = []
cross_doc = {}

for q in graded:
    role_rank = ROLE_RANK[q["role"]]
    as_of = q.get("as_of")
    visible = [(s, p) for s, p in corpus.score_all(q["question"])
               if p.role_rank <= role_rank and corpus.in_force(p.doc_id, as_of)]
    anchor_doc = visible[0][1].doc_id if visible else None
    anchor_of[q["id"]] = anchor_doc
    baseline[q["id"]] = select_context(visible, k=FINAL_K, anchor=ANCHOR_K)

    for depth in DEPTHS:
        cand = select_context(visible, k=depth, anchor=ANCHOR_K)
        for P in PROTECT:
            head, tail = cand[:P], list(cand[P:])
            need = FINAL_K - len(head)
            if tail and need > 0:
                t0 = time.perf_counter()
                scores = list(encoder.rerank(q["question"], [p.text for p in tail]))
                rerank_ms.append((time.perf_counter() - t0) * 1000)
                tail = [tail[i] for i in sorted(range(len(tail)), key=lambda i: -scores[i])]
            final = (head + tail)[:FINAL_K]
            variants.setdefault((depth, P), {})[q["id"]] = final
            cross_doc[(depth, P)] = cross_doc.get((depth, P), 0) + sum(1 for p in final if p.doc_id != anchor_doc)

gold_of = {q["id"]: {c["section"] for c in q["gold_citations"]} for q in graded}
n = len(graded)
base_hits = {qid for qid, ps in baseline.items() if gold_of[qid] & {p.pid for p in ps}}
base_recall = len(base_hits) / n
base_cross = sum(1 for qid, ps in baseline.items() for p in ps if p.doc_id != anchor_of[qid])

print(f"EXP-007 protected-head fusion | {n} graded questions | final context {FINAL_K} (unchanged)")
print("reranker: Xenova/ms-marco-MiniLM-L-6-v2 (local ONNX) | remote calls: 0\n")
print(f"BASELINE  BM25 anchor top-6          recall@6 {base_recall:.4f}  ({len(base_hits)}/{n})   "
      f"cross-anchor-doc passages selected: {base_cross}\n")
print(f"{'depth':>6s}{'protect':>9s}{'recall@6':>10s}{'hits':>7s}{'recovered':>11s}{'regressions':>13s}{'cross-doc':>11s}")
results = {}
for depth in DEPTHS:
    for P in PROTECT:
        sel = variants[(depth, P)]
        hits = {qid for qid, ps in sel.items() if gold_of[qid] & {p.pid for p in ps}}
        rec = sorted(hits - base_hits)
        reg = sorted(base_hits - hits)
        results[f"d{depth}_p{P}"] = {"depth": depth, "protect": P, "recall": len(hits) / n,
                                     "hits": len(hits), "recovered": rec, "regressions": reg,
                                     "cross_doc_passages": cross_doc[(depth, P)]}
        flag = "  <-- EXP-006 full rerank" if P == 0 else ""
        print(f"{depth:>6d}{P:>9d}{len(hits)/n:>10.4f}{len(hits):>7d}{len(rec):>11d}{len(reg):>13d}"
              f"{cross_doc[(depth,P)]:>11d}{flag}")

best_key = max(results, key=lambda k: (results[k]["recall"], -results[k]["protect"]))
best = results[best_key]
print(f"\nbest variant: {best_key}  recall {best['recall']:.4f} vs baseline {base_recall:.4f}  "
      f"(delta {best['recall']-base_recall:+.4f})")
print(f"  recovered: {[x.replace('indiafinbench_','') for x in best['recovered']]}")
print(f"  regressions: {[x.replace('indiafinbench_','') for x in best['regressions']]}")

print("\n== known 9 retrieval failures, per variant (True = gold in final 6) ==")
print(f"{'question':12s}" + "".join(f"{f'd{d}p{P}':>8s}" for d in DEPTHS for P in PROTECT))
known_tab = {}
for qid in KNOWN_9:
    if qid not in gold_of:
        continue
    cells, row = "", {}
    for d in DEPTHS:
        for P in PROTECT:
            hit = bool(gold_of[qid] & {p.pid for p in variants[(d, P)][qid]})
            row[f"d{d}p{P}"] = hit
            cells += f"{str(hit):>8s}"
    known_tab[qid] = row
    print(f"{qid.replace('indiafinbench_',''):12s}{cells}")

print("\n== identity-boundary check ==")
print(f"  baseline selects {base_cross} passages from outside the anchor document")
for depth in DEPTHS:
    for P in (0, 3, 5):
        print(f"  d{depth} protect={P}: {cross_doc[(depth,P)]} cross-anchor-doc passages selected")

print("\n== token impact of the best variant (final context is always 6 passages) ==")
chars = [sum(len(m["content"]) for m in build_messages(q["question"], variants[(best["depth"], best["protect"])][q["id"]],
                                                       corpus, q.get("as_of"))) for q in graded]
est = [c / CHARS_PER_TOKEN for c in chars]
base_est = [sum(len(m["content"]) for m in build_messages(q["question"], baseline[q["id"]], corpus, q.get("as_of")))
            / CHARS_PER_TOKEN for q in graded]
print(f"  baseline      mean {statistics.mean(base_est):7.1f} | median {statistics.median(base_est):7.1f} | "
      f"p95 {sorted(base_est)[int(.95*len(base_est))]:7.1f} | max {max(base_est):7.1f} | over 1005: {sum(1 for e in base_est if e>1005)}/{n}")
print(f"  {best_key:13s} mean {statistics.mean(est):7.1f} | median {statistics.median(est):7.1f} | "
      f"p95 {sorted(est)[int(.95*len(est))]:7.1f} | max {max(est):7.1f} | over 1005: {sum(1 for e in est if e>1005)}/{n}")

print(f"\n== local rerank latency (tail only) == mean {statistics.mean(rerank_ms):.0f}ms | "
      f"median {statistics.median(rerank_ms):.0f}ms | p95 {sorted(rerank_ms)[int(.95*len(rerank_ms))]:.0f}ms")

out = {"config": {"reranker": "Xenova/ms-marco-MiniLM-L-6-v2", "final_k": FINAL_K, "anchor_k": ANCHOR_K,
                  "depths": DEPTHS, "protect_sizes": PROTECT, "graded_questions": n, "remote_calls": 0,
                  "chars_per_token": CHARS_PER_TOKEN},
       "baseline": {"recall": base_recall, "hits": len(base_hits), "cross_doc_passages": base_cross},
       "variants": results, "best": best_key, "known_9": known_tab,
       "token_estimate": {"baseline_mean": statistics.mean(base_est), "best_mean": statistics.mean(est),
                          "best_p95": sorted(est)[int(.95 * len(est))], "best_max": max(est),
                          "best_over_1005": sum(1 for e in est if e > 1005)},
       "rerank_latency_ms": {"mean": statistics.mean(rerank_ms), "median": statistics.median(rerank_ms),
                             "p95": sorted(rerank_ms)[int(.95 * len(rerank_ms))]},
       "per_question_final": {f"d{d}_p{P}": {qid: [p.pid for p in ps] for qid, ps in variants[(d, P)].items()}
                              for d in DEPTHS for P in PROTECT}}
Path("results/raw/exp007_protected_head.json").write_text(json.dumps(out, indent=1))
print("\nartifact -> results/raw/exp007_protected_head.json")
