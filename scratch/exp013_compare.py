"""EXP-013 full-run comparison against EXP-010 and EXP-012. Reads artifacts only."""
import json, pathlib, sys

R = pathlib.Path("results/raw")
FOCUS = ["NUM_009", "NUM_010", "NUM_108", "NUM_132", "REG_120", "TMP_049"]
BARS = {"answer_accuracy": 0.88, "answered_rate_on_answerable": 0.87, "citation_verbatim_rate": 0.92,
        "citation_support_rate": 0.82, "ooc_refusal_rate": 0.95, "not_permitted_rate": 0.87}

ARMS = [("EXP-010 (gemma, prod prompt)", R / "exp010-query-expansion-e2e.summary.json", R / "exp010-query-expansion-e2e.grade.json"),
        ("EXP-012 (gemma, ablated)",     R / "exp012-ablated-evidence-generation.summary.json", R / "exp012-ablated-evidence-generation.grade.json")]
for d in sorted(R.glob("exp013-*")):
    ARMS.append((f"EXP-013 {d.name[len('exp013-'):]}", d / "run.summary.json", d / "grade.json"))

A = {}
for name, sp, gp in ARMS:
    if not (sp.exists() and gp.exists()):
        print(f"missing artifacts for {name}", file=sys.stderr); continue
    gd = json.load(open(gp))
    A[name] = (json.load(open(sp)), gd["summary"], {r["id"]: r for r in gd["rows"]})

def row(label, fn, w=13):
    print(f"  {label:26}" + "".join(f"{fn(n):>{w}}" for n in A))

print("FULL 146-QUESTION COMPARISON\n")
print(f"  {'metric':26}" + "".join(f"{n.split(' ')[0]+' '+n.split('(')[-1].rstrip(')')[:9]:>13}" for n in A))
print("  " + "-" * (26 + 13 * len(A)))
for k, bar in BARS.items():
    row(f"{k[:22]} >={bar}", lambda n, k=k: f"{A[n][1][k]:.4f}" if A[n][1].get(k) is not None else "-")
for k in ("fabricated_count", "role_violations", "judge_errors", "n"):
    row(k, lambda n, k=k: str(A[n][1].get(k, "-")))
print()
for k, lab in [("contradiction", "slice contradiction"), ("temporal", "slice temporal")]:
    row(lab, lambda n, k=k: (lambda s: f"{s['answer_accuracy']:.4f}" if s else "-")(A[n][1].get("slices", {}).get(k)))
print()
row("input tokens  <=1005", lambda n: f"{A[n][0]['tokens_per_question']['input_mean']:.1f}")
row("output tokens <=743", lambda n: f"{A[n][0]['tokens_per_question']['output_mean']:.1f}")
row("p95 latency s <=10.8", lambda n: f"{A[n][0]['latency_ms']['p95']/1000:.2f}")
row("p50 latency s", lambda n: f"{A[n][0]['latency_ms']['p50']/1000:.2f}")
row("cost / question $", lambda n: f"{A[n][0]['cost_usd']['per_question']:.8f}")
row("errors", lambda n: str(A[n][0]['errors']))
row("llm calls", lambda n: str(A[n][0]['llm_calls']))

print("\nTHE SIX NAMED QUESTIONS   (. correct | X wrong | R refused)")
print(f"  {'question':26}" + "".join(f"{n.split('(')[-1].rstrip(')')[:11]:>13}" for n in A))
for q in FOCUS:
    qid = f"indiafinbench_{q}"
    def cell(n, qid=qid):
        x = A[n][2].get(qid)
        if not x: return "-"
        return ("R:" + x["status"][:9]) if x["status"] != "answered" else (". correct" if x["correct"] else "X wrong")
    row(q, cell)

print("\nFAILURE CLASSES  (answerable questions only; correct / n)")
gold = {json.loads(l)["id"]: json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl")}
CLASS = {"numerical": lambda g: "numerical_reasoning" in g["tags"],
         "temporal": lambda g: "temporal_reasoning" in g["tags"],
         "contradiction": lambda g: "contradiction_detection" in g["tags"],
         "regulatory": lambda g: "regulatory_interpretation" in g["tags"]}
for cname, pred in CLASS.items():
    ids = [i for i, g in gold.items() if pred(g) and g["expected_status"] == "answered"]
    def cell(n, ids=ids):
        rs = [A[n][2][i] for i in ids if i in A[n][2]]
        return f"{sum(1 for r in rs if r['correct'] is True)}/{len(rs)}"
    row(cname, cell)

print("\nSTATUS DISTRIBUTION")
row("answered", lambda n: str(A[n][0]["status"].get("answered", 0)))
row("not_in_corpus", lambda n: str(A[n][0]["status"].get("not_in_corpus", 0)))
row("not_permitted", lambda n: str(A[n][0]["status"].get("not_permitted", 0)))
row("route leak_guard", lambda n: str(A[n][0]["routes"].get("leak_guard", 0)))
