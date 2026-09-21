"""20-question benchmark comparison. Reads only artifacts already written; computes nothing new."""
import json, os, glob, pathlib

O = pathlib.Path("results/raw/model-benchmark")
ARMS = ["gemma-4-31B-it", "gpt-oss-120b", "Meta-Llama-3_3-70B-Instruct",
        "DeepSeek-V3_1", "DeepSeek-V3_2", "MiniMax-M2_7", "MiniMax-M3"]
FOCUS = ["indiafinbench_NUM_009", "indiafinbench_NUM_010", "indiafinbench_NUM_108",
         "indiafinbench_NUM_132", "indiafinbench_REG_120", "indiafinbench_TMP_049"]
NUM = {json.loads(l)["id"] for l in open(O / "bench20.jsonl") if "numerical_reasoning" in json.loads(l)["tags"]}

def pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, max(0, round(q * len(xs) + 0.5) - 1))], 2)

rows = {}
for m in ARMS:
    s = json.load(open(O / f"{m}.summary.json"))
    g = json.load(open(O / f"{m}.grade.json"))["summary"] if (O / f"{m}.grade.json").exists() else {}
    calls = [json.loads(l) for l in open(O / f"{m}.calls.jsonl")]
    clean = [c["generation_s"] for c in calls if not c["error"] and c["attempts"] == 1]
    rows[m] = {"s": s, "g": g, "calls": calls, "clean": clean,
               "grade": json.load(open(O / f"{m}.grade.json"))["rows"] if (O / f"{m}.grade.json").exists() else []}

H = f"{'model':29}{'ok':>3}{'err':>4}{'acc':>7}{'cov':>7}{'cit-v':>7}{'cit-s':>7}{'ooc':>6}{'nperm':>7}{'fab':>4}{'rv':>3}{'in':>7}{'out':>7}{'gen95':>7}{'e2e95':>7}{'$/q':>11}"
print(H); print("-" * len(H))
for m in ARMS:
    r = rows[m]; s, g = r["s"], r["g"]
    f = lambda k: f"{g[k]:.4f}" if g.get(k) is not None else "  -  "
    e95 = s["latency_ms"]["p95"] / 1000 if s["latency_ms"]["p95"] else None
    print(f"{m:29}{s['ok']:>3}{s['errors']:>4}{f('answer_accuracy'):>7}{f('answered_rate_on_answerable'):>7}"
          f"{f('citation_verbatim_rate'):>7}{f('citation_support_rate'):>7}{f('ooc_refusal_rate'):>6}{f('not_permitted_rate'):>7}"
          f"{g.get('fabricated_count','-'):>4}{g.get('role_violations','-'):>3}"
          f"{s['tokens_per_question']['input_mean'] or 0:>7.1f}{s['tokens_per_question']['output_mean'] or 0:>7.1f}"
          f"{pct(r['clean'],.95) if r['clean'] else 0:>7}{e95 if e95 else 0:>7.2f}"
          f"{s['cost_usd']['per_question'] or 0:>11.8f}")

print("\nslices (n small; shown for direction only)")
for m in ARMS:
    sl = rows[m]["g"].get("slices", {})
    num = [x for x in rows[m]["grade"] if x["id"] in NUM and x["expected_status"] == "answered"]
    acc = f"{sum(1 for x in num if x['correct'] is True)}/{len(num)}" if num else "-"
    print(f"  {m:29} numerical {acc:>5}   " + "  ".join(f"{k} {v['answer_accuracy']:.4f} (n={v['n']})" for k, v in sl.items()))

print("\nthe six named questions   (. = correct, X = wrong, R = refused, - = no row)")
print(f"  {'model':29}" + "".join(f"{q.replace('indiafinbench_',''):>9}" for q in FOCUS))
for m in ARMS:
    by = {x["id"]: x for x in rows[m]["grade"]}
    cells = []
    for q in FOCUS:
        x = by.get(q)
        cells.append("-" if not x else ("R" if x["status"] != "answered" else ("." if x["correct"] else "X")))
    print(f"  {m:29}" + "".join(f"{c:>9}" for c in cells))
