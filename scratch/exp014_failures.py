"""EXP-014 authoritative vs EXP-013 / EXP-012. Latency experiment: correctness is a replicate check."""
import json, pathlib
from scratch.exp013_preflight import context_map

R = pathlib.Path("results/raw")
GOLD = {json.loads(l)["id"]: json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl")}
_, CTX = context_map()
UNREACH = {q for q, g in GOLD.items() if g["expected_status"] == "answered" and (g.get("gold_citations") or [])
           and not any(c["section"] in CTX[q] for c in g["gold_citations"])}

ARMS = {"EXP-012 gemma": R / "exp012-ablated-evidence-generation.grade.json",
        "EXP-013 rpm55": R / "exp013-gpt-oss-120b/grade.json",
        "EXP-014 rpm55": R / "exp014-throughput/auth.grade.json"}
A = {k: {r["id"]: r for r in json.load(open(v))["rows"]} for k, v in ARMS.items()}
ROUTE = {"EXP-013 rpm55": R / "exp013-gpt-oss-120b/run.responses.jsonl",
         "EXP-014 rpm55": R / "exp014-throughput/auth.responses.jsonl",
         "EXP-012 gemma": R / "exp012-ablated-evidence-generation.responses.jsonl"}
RT = {k: {json.loads(l)["id"]: (json.loads(l).get("meta") or {}).get("route", "") for l in open(v)}
      for k, v in ROUTE.items()}

def line(lab, fn):
    print(f"  {lab:34}" + "".join(f"{fn(n):>16}" for n in A))

print(f"{'':36}" + "".join(f"{n:>16}" for n in A))
answerable = [q for q, g in GOLD.items() if g["expected_status"] == "answered"]
reach = [q for q in answerable if q not in UNREACH]
print(f"\nCORRECTNESS (model-attributable; {len(UNREACH)} retrieval-unreachable questions excluded)")
line(f"correct / {len(reach)}", lambda n: str(sum(1 for q in reach if A[n].get(q, {}).get("correct") is True)))
for cls in ("numerical_reasoning", "temporal_reasoning", "contradiction_detection", "regulatory_interpretation"):
    ids = [q for q in reach if cls in GOLD[q]["tags"]]
    line(f"  {cls[:26]} (n={len(ids)})",
         lambda n, ids=ids: f"{sum(1 for q in ids if A[n].get(q,{}).get('correct') is True)}/{len(ids)}")

print("\nSAFETY / CITATION (unchanged config; any drift here would be a bug, not a result)")
line("over-refusal (answerable refused)",
     lambda n: str(sum(1 for q in answerable if A[n].get(q, {}).get("status", "answered") != "answered")))
line("role violations", lambda n: str(sum(1 for r in A[n].values() if r.get("role_violation"))))
line("leak_guard trips", lambda n: str(sum(1 for v in RT[n].values() if v == "leak_guard")))
line("citation verbatim failures", lambda n: str(sum(1 for r in A[n].values() if r.get("verbatim_ok") is False)))
line("citation support failures", lambda n: str(sum(1 for r in A[n].values() if r.get("support_ok") is False)))
line("fabricated citations", lambda n: str(sum(1 for r in A[n].values() if r.get("fabricated"))))
line("schema invalid", lambda n: str(sum(1 for r in A[n].values() if r.get("schema_valid") is False)))
line("upstream errors (no answer)",
     lambda n: str(sum(1 for r in A[n].values() if r.get("status") is None)))

b, t = "EXP-013 rpm55", "EXP-014 rpm55"
fixed = [q for q in reach if A[b].get(q, {}).get("correct") is not True and A[t].get(q, {}).get("correct") is True]
broke = [q for q in reach if A[b].get(q, {}).get("correct") is True and A[t].get(q, {}).get("correct") is not True]
print(f"\nREPLICATE DRIFT {t} vs {b}: +{len(fixed)} / -{len(broke)}, net {len(fixed)-len(broke):+d}")
print("  (same model, same prompt, same retrieval, same rate. This is run-to-run + judge noise.)")
for lab, ids in (("FLIPPED TO CORRECT", fixed), ("FLIPPED TO WRONG", broke)):
    for q in sorted(ids):
        print(f"   {lab:19} {q:32} {','.join(GOLD[q]['tags'])}")
