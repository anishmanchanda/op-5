"""EXP-006 phase 1: offline test of deep BM25 candidates + local cross-encoder rerank -> top 6.

OFFLINE. No remote LLM call. The reranker is a local ONNX cross-encoder
(Xenova/ms-marco-MiniLM-L-6-v2, 0.08 GB) run through fastembed - not Gemma, not OpenAI.

Production code is imported read-only. select_context() already takes k, so the deep candidate pool
is produced by production logic at greater depth; only the final selection differs. Passage objects
are carried through untouched, so every surviving candidate keeps its original shipped passage_id.

Gate: if the reranker does not recover the buried gold passages, phase 2 (generation) does not run.
"""
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastembed.rerank.cross_encoder import TextCrossEncoder  # noqa: E402

from policybook.corpus import ROLE_RANK, Corpus  # noqa: E402  read-only
from policybook.pipeline import ANCHOR_K, TOP_K, select_context  # noqa: E402  read-only

FINAL_K = TOP_K          # what actually reaches the model: unchanged at 6
DEPTHS = [12, 20]
KNOWN_9 = ["indiafinbench_REG_177", "indiafinbench_REG_112", "indiafinbench_REG_086",
           "indiafinbench_REG_167", "indiafinbench_NUM_010", "indiafinbench_NUM_107",
           "indiafinbench_REG_180", "indiafinbench_REG_154", "indiafinbench_REG_172"]

corpus = Corpus("vendor/OP-05/corpus")
dev = [json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl") if l.strip()]
graded = [q for q in dev if q.get("expected_status") == "answered" and q.get("gold_citations")]
encoder = TextCrossEncoder(model_name="Xenova/ms-marco-MiniLM-L-6-v2")

rows = []
rerank_ms = []
for q in graded:
    role_rank = ROLE_RANK[q["role"]]
    as_of = q.get("as_of")
    visible = [(s, p) for s, p in corpus.score_all(q["question"])
               if p.role_rank <= role_rank and corpus.in_force(p.doc_id, as_of)]
    gold_ids = {c["section"] for c in q["gold_citations"]}
    baseline_ctx = [p.pid for p in select_context(visible, k=FINAL_K, anchor=ANCHOR_K)]
    row = {"id": q["id"], "tags": q["tags"], "gold": sorted(gold_ids),
           "bm25_rank": next((i for i, (_, p) in enumerate(visible) if p.pid in gold_ids), None),
           "baseline_top6": baseline_ctx, "baseline_hit": bool(gold_ids & set(baseline_ctx))}

    for depth in DEPTHS:
        cand = select_context(visible, k=depth, anchor=ANCHOR_K)
        t0 = time.perf_counter()
        scores = list(encoder.rerank(q["question"], [p.text for p in cand]))
        rerank_ms.append((time.perf_counter() - t0) * 1000)
        order = sorted(range(len(cand)), key=lambda i: -scores[i])
        reranked = [cand[i] for i in order]          # Passage objects, original ids preserved
        final = [p.pid for p in reranked[:FINAL_K]]
        row[f"d{depth}_cand_has_gold"] = any(p.pid in gold_ids for p in cand)
        row[f"d{depth}_rerank_rank"] = next((i for i, p in enumerate(reranked) if p.pid in gold_ids), None)
        row[f"d{depth}_final"] = final
        row[f"d{depth}_hit"] = bool(gold_ids & set(final))
    rows.append(row)

n = len(rows)
base = sum(r["baseline_hit"] for r in rows) / n
print(f"EXP-006 phase 1 (offline) | graded questions: {n} | final context size: {FINAL_K} (unchanged)")
print("reranker: Xenova/ms-marco-MiniLM-L-6-v2 (local ONNX cross-encoder) | 0 remote calls\n")
print("== final top-6 recall (what would actually reach the model) ==")
print(f"  A baseline BM25 top-6            {base:.4f}  ({sum(r['baseline_hit'] for r in rows)}/{n})")
for depth in DEPTHS:
    hit = sum(r[f"d{depth}_hit"] for r in rows)
    cand = sum(r[f"d{depth}_cand_has_gold"] for r in rows)
    print(f"  deep-{depth:<2d} + rerank -> top-6        {hit/n:.4f}  ({hit}/{n})"
          f"   [candidate pool contained gold in {cand}/{n} = {cand/n:.4f}]")

print("\n== movement vs baseline ==")
for depth in DEPTHS:
    rec = [r["id"] for r in rows if not r["baseline_hit"] and r[f"d{depth}_hit"]]
    reg = [r["id"] for r in rows if r["baseline_hit"] and not r[f"d{depth}_hit"]]
    print(f"  deep-{depth}: recovered {len(rec)}, RERANKER_REGRESSION {len(reg)}")
    if reg:
        print(f"    regressions: {[x.replace('indiafinbench_','') for x in reg]}")

print("\n== known 9 retrieval-related failures ==")
print(f"{'question':12s}{'bm25':>6s}" + "".join(f"{'d'+str(d)+' rr':>8s}{'d'+str(d)+' in6':>9s}" for d in DEPTHS) + "  classification")
classes = {}
for qid in KNOWN_9:
    r = next((x for x in rows if x["id"] == qid), None)
    if not r:
        continue
    cells = ""
    for d in DEPTHS:
        cells += f"{str(r[f'd{d}_rerank_rank']):>8s}{str(r[f'd{d}_hit']):>9s}"
    if r["baseline_hit"]:
        cls = "ALREADY_IN_BASELINE"
    elif any(r[f"d{d}_hit"] for d in DEPTHS):
        cls = "RECOVERED"
    elif any(r[f"d{d}_cand_has_gold"] for d in DEPTHS):
        cls = "NOT_RECOVERED (in pool, reranker ranked it out)"
    else:
        cls = "NOT_RECOVERED (never in pool)"
    classes[qid] = cls
    print(f"{qid.replace('indiafinbench_',''):12s}{str(r['bm25_rank']):>6s}{cells}  {cls}")

print(f"\n== reranker latency == mean {statistics.mean(rerank_ms):.0f}ms | median {statistics.median(rerank_ms):.0f}ms "
      f"| p95 {sorted(rerank_ms)[int(.95*len(rerank_ms))]:.0f}ms  (local, per question, per depth)")

out = {"config": {"reranker": "Xenova/ms-marco-MiniLM-L-6-v2", "runtime": "fastembed/onnxruntime (local)",
                  "final_k": FINAL_K, "depths": DEPTHS, "anchor_k": ANCHOR_K, "remote_calls": 0,
                  "graded_questions": n},
       "recall": {"baseline_top6": base,
                  **{f"deep{d}_rerank_top6": sum(r[f'd{d}_hit'] for r in rows) / n for d in DEPTHS},
                  **{f"deep{d}_candidate_pool": sum(r[f'd{d}_cand_has_gold'] for r in rows) / n for d in DEPTHS}},
       "movement": {f"deep{d}": {"recovered": [r["id"] for r in rows if not r["baseline_hit"] and r[f"d{d}_hit"]],
                                 "regressions": [r["id"] for r in rows if r["baseline_hit"] and not r[f"d{d}_hit"]]}
                    for d in DEPTHS},
       "known_9": classes,
       "rerank_latency_ms": {"mean": statistics.mean(rerank_ms), "median": statistics.median(rerank_ms),
                             "p95": sorted(rerank_ms)[int(.95 * len(rerank_ms))]},
       "rows": rows}
Path("results/raw/exp006_offline_rerank.json").write_text(json.dumps(out, indent=1))
print("artifact -> results/raw/exp006_offline_rerank.json")
