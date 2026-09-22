"""EXP-005: is the k=6 cutoff losing gold passages after the right anchor document is found?

RETRIEVAL ONLY. OFFLINE. NO LLM CALLS. No production file is modified: production
select_context() already takes k as a parameter, so the three arms are measured by calling it with
k=6/12/20 while ANCHOR_K stays at its production value of 4.

Recall is the definition already used by scripts/eval_retrieval.py: a gold passage counts as
retrieved when its passage_id appears in what select_context() actually returns - i.e. what would
reach the model - not merely its raw BM25 rank.

Token estimates are calibrated against a real measured run rather than a guessed chars-per-token
constant: dev-004a measured 917.7 mean input tokens for the k=6 prompts this script reconstructs.
"""
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from policybook.corpus import ROLE_RANK, Corpus  # noqa: E402  read-only
from policybook.pipeline import ANCHOR_K, TOP_K, build_messages, select_context  # noqa: E402  read-only

DEPTHS = [6, 12, 20]
KNOWN_9 = ["indiafinbench_REG_177", "indiafinbench_REG_112", "indiafinbench_REG_086",
           "indiafinbench_REG_167", "indiafinbench_NUM_010", "indiafinbench_NUM_107",
           "indiafinbench_REG_180", "indiafinbench_REG_154", "indiafinbench_REG_172"]

corpus = Corpus("vendor/OP-05/corpus")
dev = [json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl") if l.strip()]
graded = [q for q in dev if q.get("expected_status") == "answered" and q.get("gold_citations")]

rows = []
prompt_chars = {k: [] for k in DEPTHS}
for q in graded:
    role_rank = ROLE_RANK[q["role"]]
    as_of = q.get("as_of")
    scored = corpus.score_all(q["question"])
    visible = [(s, p) for s, p in scored if p.role_rank <= role_rank and corpus.in_force(p.doc_id, as_of)]
    gold_ids = {c["section"] for c in q["gold_citations"]}
    anchor_doc = visible[0][1].doc_id if visible else None

    gold_rank = next((i for i, (_, p) in enumerate(visible) if p.pid in gold_ids), None)
    gold_in_anchor_doc = any(gid.split("#")[0] == anchor_doc for gid in gold_ids)
    in_doc = [p for _, p in visible if p.doc_id == anchor_doc]
    rank_within_anchor = next((i for i, p in enumerate(in_doc) if p.pid in gold_ids), None)

    row = {"id": q["id"], "tags": q["tags"], "role": q["role"], "as_of": as_of,
           "gold_passage_ids": sorted(gold_ids), "gold_bm25_rank": gold_rank,
           "anchor_doc": anchor_doc, "gold_in_anchor_doc": gold_in_anchor_doc,
           "rank_within_anchor_doc": rank_within_anchor}
    for k in DEPTHS:
        ctx = select_context(visible, k=k, anchor=ANCHOR_K)
        row[f"in_k{k}"] = bool(gold_ids & {p.pid for p in ctx})
        prompt_chars[k].append(sum(len(m["content"]) for m in build_messages(q["question"], ctx, corpus, as_of)))
    rows.append(row)

n = len(rows)
recall = {k: sum(r[f"in_k{k}"] for r in rows) / n for k in DEPTHS}

print(f"EXP-005 retrieval candidate depth | graded questions with gold: {n} | ANCHOR_K={ANCHOR_K} (production), TOP_K prod={TOP_K}\n")
print("== recall (gold passage present in the selected candidate set) ==")
for k in DEPTHS:
    print(f"  recall@{k:<3d} {recall[k]:.4f}   ({sum(r[f'in_k{k}'] for r in rows)}/{n})")

missed6 = [r for r in rows if not r["in_k6"]]
anchor_miss = [r for r in missed6 if not r["gold_in_anchor_doc"]]
depth_miss = [r for r in missed6 if r["gold_in_anchor_doc"]]
print(f"\n== why k=6 misses ({len(missed6)} questions) ==")
print(f"  ANCHOR_MISS (gold not in the selected anchor document): {len(anchor_miss)}")
print(f"  DEPTH_MISS  (gold IS in the anchor document, cut by depth): {len(depth_miss)}")
print(f"  of the {len(missed6)} k=6 misses, recovered at k=12: {sum(r['in_k12'] for r in missed6)}"
      f" | at k=20: {sum(r['in_k20'] for r in missed6)}")

print("\n== gold BM25 rank distribution (among role/date-visible passages) ==")
ranks = [r["gold_bm25_rank"] for r in rows if r["gold_bm25_rank"] is not None]
unranked = sum(1 for r in rows if r["gold_bm25_rank"] is None)
print(f"  n={len(ranks)} ranked, {unranked} gold passages not visible at all (filtered by role/date)")
print(f"  min={min(ranks)} p50={statistics.median(ranks):.0f} p90={sorted(ranks)[int(.9*len(ranks))]} max={max(ranks)}")
for lo, hi in [(0, 0), (1, 5), (6, 11), (12, 19), (20, 10**9)]:
    c = sum(1 for x in ranks if lo <= x <= hi)
    label = f"rank {lo}" if lo == hi else (f"rank {lo}-{hi}" if hi < 10**9 else f"rank {lo}+")
    print(f"    {label:14s} {c:3d}")

print("\n== known 9 retrieval-related correctness failures ==")
print(f"{'question':14s}{'anchor ok':>10s}{'bm25 rank':>11s}{'in anchor':>11s}{'k6':>5s}{'k12':>5s}{'k20':>5s}  classification")
classes = {}
for qid in KNOWN_9:
    r = next((x for x in rows if x["id"] == qid), None)
    if r is None:
        print(f"{qid:14s}  (not in graded subset)")
        continue
    if not r["gold_in_anchor_doc"]:
        cls = "ANCHOR_MISS"
    elif r["in_k6"]:
        cls = "ALREADY_IN_K6"
    elif r["in_k12"]:
        cls = "RECOVERED_AT_12"
    elif r["in_k20"]:
        cls = "RECOVERED_AT_20"
    else:
        cls = "STILL_MISSING_AT_20"
    classes[qid] = cls
    print(f"{qid.replace('indiafinbench_',''):14s}{str(r['gold_in_anchor_doc']):>10s}{str(r['gold_bm25_rank']):>11s}"
          f"{str(r['rank_within_anchor_doc']):>11s}{str(r['in_k6']):>5s}{str(r['in_k12']):>5s}{str(r['in_k20']):>5s}  {cls}")

print("\n== estimated input tokens per question (calibrated on a real measured run) ==")
measured_tokens_k6 = json.load(open("results/raw/dev-004a.summary.json"))["tokens_per_question"]["input_mean"]
mean_chars_k6 = statistics.mean(prompt_chars[6])
chars_per_token = mean_chars_k6 / measured_tokens_k6
print(f"  calibration: k=6 reconstructed prompts mean {mean_chars_k6:.0f} chars vs {measured_tokens_k6} measured "
      f"input tokens (dev-004a) -> {chars_per_token:.3f} chars/token")
token_stats = {}
for k in DEPTHS:
    est = [c / chars_per_token for c in prompt_chars[k]]
    token_stats[k] = {"mean": statistics.mean(est), "median": statistics.median(est),
                      "p95": sorted(est)[int(0.95 * len(est))]}
    over = sum(1 for e in est if e > 1005)
    print(f"  k={k:<3d} mean {token_stats[k]['mean']:7.1f} | median {token_stats[k]['median']:7.1f} | "
          f"p95 {token_stats[k]['p95']:7.1f} | questions over the 1005 budget: {over}/{n}")

out = {"config": {"anchor_k": ANCHOR_K, "production_k": TOP_K, "depths": DEPTHS,
                  "recall_definition": "gold passage_id present in select_context() output",
                  "graded_questions": n, "llm_calls": 0},
       "recall": recall,
       "anchor_miss": len(anchor_miss), "depth_miss": len(depth_miss),
       "k6_misses": len(missed6),
       "k6_misses_recovered_at_12": sum(r["in_k12"] for r in missed6),
       "k6_misses_recovered_at_20": sum(r["in_k20"] for r in missed6),
       "rank_distribution": {"min": min(ranks), "median": statistics.median(ranks),
                             "p90": sorted(ranks)[int(.9 * len(ranks))], "max": max(ranks),
                             "not_visible": unranked},
       "token_estimates": token_stats, "chars_per_token_calibration": chars_per_token,
       "known_9": classes, "rows": rows}
Path("results/raw/exp005_retrieval_depth.json").write_text(json.dumps(out, indent=1))
print("\nartifact -> results/raw/exp005_retrieval_depth.json")
