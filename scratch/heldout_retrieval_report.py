"""Side-by-side dev vs held-out retrieval report. Reads the audit artifact only."""
import json, pathlib, statistics

D = pathlib.Path("results/raw/heldout-retrieval-audit")
S = json.load(open(D / "summary.json"))
rows = [json.loads(l) for l in open(D / "per_question.jsonl")]
dev = [r for r in rows if r["set"] == "dev"]
held = [r for r in rows if r["set"] == "heldout"]

LABEL = {
 "top1": "1. top-1 BM25 score", "top6": "2. top-6 BM25 score", "rank7": "3. rank-7 score",
 "gap_6_7": "4. gap rank6-rank7 (abs)", "gap_6_7_rel": "4b. gap / top1 (normalised)",
 "distinct_docs_top6_flat": "5. distinct docs, flat top-6",
 "distinct_docs_selected": "5b. distinct docs, selected ctx",
 "distinct_docs_top20": "6. distinct docs, top-20",
 "anchor_passages_in_context": "7. anchor passages in context",
 "top1_over_sum20": "8a. top1 / sum(top-20)", "top_doc_mass_top20": "8b. top-doc mass in top-20",
 "query_tokens": "9. query length (tokens)", "query_terms_expanded": "9b. expanded query terms",
 "visible_passages": "   visible passages after filters"}

print("=" * 104)
print("RETRIEVAL DISTRIBUTION AUDIT — dev (146) vs held-out (272)")
print(f"frozen retrieval verified: context hash {S['frozen_context_hash']}   config {S['config']}")
print("=" * 104)
print("\nComposition (a confound to keep in view):")
print(f"  dev roles      {S['dev']['roles']}")
print(f"  held-out roles {S['heldout']['roles']}")
print("  dev 146 = 119 gold-bearing + 27 labelled OOC/role-blocked. Held-out composition UNKNOWN.")

hdr = f"\n{'signal':34}{'set':10}{'p25':>10}{'p50':>10}{'p75':>10}{'p90':>10}{'p95':>10}{'mean':>10}"
print(hdr); print("-" * len(hdr.strip()) )
for k, lab in LABEL.items():
    for name, key in (("dev", "dev"), ("held-out", "heldout"), ("dev-119", "dev_gold_bearing_only")):
        d = S[key]["distributions"].get(k)
        if not d: continue
        pre = lab if name == "dev" else ""
        print(f"{pre:34}{name:10}{d['p25']:>10}{d['p50']:>10}{d['p75']:>10}{d['p90']:>10}{d['p95']:>10}{d['mean']:>10}")
    print()

print("10. ANCHOR DOMINANCE — how many of the 6 context slots the top document supplies")
print(f"  {'passages from anchor doc':32}{'0':>6}{'1':>6}{'2':>6}{'3':>6}{'4':>6}{'5':>6}{'6':>6}{'  >=4 rate':>12}")
for name, key in (("dev", "dev"), ("held-out", "heldout"), ("dev-119", "dev_gold_bearing_only")):
    c = S[key]["anchor_share_counts"]; n = S[key]["questions"]
    cells = "".join(f"{round(100*c.get(str(i), c.get(i,0))/n):>5}%" for i in range(7))
    print(f"  {name:32}{cells}{S[key]['anchor_saturated_rate']*100:>11.1f}%")

print("\nCONTEXT SIZE (must be 6 for every question, or retrieval is starved)")
for name, key in (("dev", "dev"), ("held-out", "heldout")):
    print(f"  {name:10}{S[key]['context_size_counts']}")

print("\nGOLD-BASED (DEV ONLY — held-out gold is withheld; nothing is estimated for it)")
g = S["dev"]["gold"]
print(f"  questions with gold      {g['questions_with_gold']}")
print(f"  recall@6  (flat)         {g['recall_at_6_flat']}")
print(f"  recall@12 (flat)         {g['recall_at_12_flat']}")
print(f"  recall@20 (flat)         {g['recall_at_20_flat']}")
print(f"  recall in selected ctx   {g['recall_selected_context']}   <- the production-relevant one")
print(f"  gold at rank 1           {g['gold_rank_1_count']} / {g['questions_with_gold']}")
print(f"  gold rank distribution   {g['gold_rank']}")

# ---- shift ranking: normalised difference of medians, robust to scale
print("\nLARGEST DISTRIBUTION SHIFTS (held-out vs dev), ranked by |Δp50| / dev IQR")
shifts = []
for k in LABEL:
    a, b = S["dev"]["distributions"].get(k), S["heldout"]["distributions"].get(k)
    if not a or not b: continue
    iqr = (a["p75"] - a["p25"]) or 1e-9
    shifts.append((abs(b["p50"] - a["p50"]) / iqr, k, a["p50"], b["p50"], iqr))
for s, k, a, b, iqr in sorted(shifts, reverse=True):
    flag = "  <== MATERIAL" if s >= 0.5 else ("  <- mild" if s >= 0.25 else "")
    print(f"  {LABEL[k]:34} dev p50 {a:>9}  held p50 {b:>9}   shift {s:>5.2f} x IQR{flag}")

# ---- weak / ambiguous held-out retrieval
print("\nHELD-OUT QUESTIONS WITH WEAK OR AMBIGUOUS TOP-6")
dev_top1_p10 = sorted(r["top1"] for r in dev)[max(0, round(.10*len(dev))-1)]
dev_gap_p10  = sorted(r["gap_6_7_rel"] for r in dev if r["gap_6_7_rel"] is not None)[max(0, round(.10*len([r for r in dev if r["gap_6_7_rel"] is not None]))-1)]
print(f"  thresholds taken from DEV's own 10th percentile: top1 < {dev_top1_p10:.3f}, "
      f"normalised gap < {dev_gap_p10:.4f}")
weak_abs  = [r for r in held if r["top1"] < dev_top1_p10]
weak_gap  = [r for r in held if (r["gap_6_7_rel"] or 1) < dev_gap_p10]
frag      = [r for r in held if r["distinct_docs_selected"] >= 5]
both      = [r for r in held if r in weak_abs and r in weak_gap]
dw_abs = [r for r in dev if r["top1"] < dev_top1_p10]
dw_gap = [r for r in dev if (r["gap_6_7_rel"] or 1) < dev_gap_p10]
dfrag  = [r for r in dev if r["distinct_docs_selected"] >= 5]
print(f"  weak absolute top-1 signal : held-out {len(weak_abs):>3}/272 = {100*len(weak_abs)/272:>4.1f}%   "
      f"| dev {len(dw_abs):>3}/146 = {100*len(dw_abs)/146:4.1f}%")
print(f"  flat top-6/7 boundary tight: held-out {len(weak_gap):>3}/272 = {100*len(weak_gap)/272:>4.1f}%   "
      f"| dev {len(dw_gap):>3}/146 = {100*len(dw_gap)/146:4.1f}%")
print(f"  fragmented context (>=5 docs in 6): held-out {len(frag):>3}/272 = {100*len(frag)/272:>4.1f}%  "
      f"| dev {len(dfrag):>3}/146 = {100*len(dfrag)/146:4.1f}%")
print(f"  BOTH weak top-1 AND tight boundary: held-out {len(both)}")
print("\n  the 15 weakest held-out questions by top-1 score:")
for r in sorted(held, key=lambda x: x["top1"])[:15]:
    print(f"    {r['id']:14} role={r['role']:6} top1={r['top1']:7.3f} gap_rel={(r['gap_6_7_rel'] or 0):6.3f} "
          f"docs_in_ctx={r['distinct_docs_selected']} anchor={r['anchor_passages_in_context']}")
print("\n  the 10 held-out questions with the tightest 6/7 boundary (most arbitrary cut):")
for r in sorted([x for x in held if x["gap_6_7_rel"] is not None], key=lambda x: x["gap_6_7_rel"])[:10]:
    print(f"    {r['id']:14} role={r['role']:6} top1={r['top1']:7.3f} gap_rel={r['gap_6_7_rel']:6.4f} "
          f"rank6={r['top6']:7.3f} rank7={r['rank7']:7.3f}")
