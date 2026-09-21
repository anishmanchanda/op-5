"""Failure attribution for EXP-013 arms: which residual errors the model could even have fixed.

Retrieval is frozen, so a question whose gold passage is absent from the six selected contexts is
unreachable for ANY model. Those are reported separately and never charged to the model.
"""
import json, pathlib, sys
from scratch.exp013_preflight import context_map   # installs the EXP-010 retrieval patch on import

R = pathlib.Path("results/raw")
GOLD = {json.loads(l)["id"]: json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl")}
_, CTX = context_map()
UNREACHABLE = {q for q, g in GOLD.items()
               if g["expected_status"] == "answered" and (g.get("gold_citations") or [])
               and not any(c["section"] in CTX[q] for c in g["gold_citations"])}

def rows(p):
    return {r["id"]: r for r in json.load(open(p))["rows"]}

ARMS = {"EXP-010": rows(R / "exp010-query-expansion-e2e.grade.json"),
        "EXP-012": rows(R / "exp012-ablated-evidence-generation.grade.json")}
for d in sorted(R.glob("exp013-*")):
    if (d / "grade.json").exists():
        ARMS[d.name[len("exp013-"):]] = rows(d / "grade.json")

ROUTES = {}
for name, d in [("EXP-010", "exp010-query-expansion-e2e"), ("EXP-012", "exp012-ablated-evidence-generation")]:
    ROUTES[name] = {json.loads(l)["id"]: (json.loads(l).get("meta") or {}).get("route", "")
                    for l in open(R / f"{d}.responses.jsonl")}
for d in sorted(R.glob("exp013-*")):
    if (d / "run.responses.jsonl").exists():
        ROUTES[d.name[len("exp013-"):]] = {json.loads(l)["id"]: (json.loads(l).get("meta") or {}).get("route", "")
                                           for l in open(d / "run.responses.jsonl")}

print(f"retrieval-frozen unreachable questions: {len(UNREACHABLE)} "
      f"(gold passage not among the six selected; no model can recover these)")
for q in sorted(UNREACHABLE):
    print(f"  {q:32} {','.join(GOLD[q]['tags'])}")

print(f"\n{'':34}" + "".join(f"{n[:15]:>17}" for n in ARMS))
def line(lab, fn):
    print(f"  {lab:32}" + "".join(f"{fn(n):>17}" for n in ARMS))

answerable = [q for q, g in GOLD.items() if g["expected_status"] == "answered"]
reachable = [q for q in answerable if q not in UNREACHABLE]
print("\nCORRECTNESS ON REACHABLE ANSWERABLE QUESTIONS (model-attributable)")
line(f"correct / {len(reachable)}", lambda n: f"{sum(1 for q in reachable if ARMS[n].get(q,{}).get('correct') is True)}")
for cls in ("numerical_reasoning", "temporal_reasoning", "contradiction_detection", "regulatory_interpretation"):
    ids = [q for q in reachable if cls in GOLD[q]["tags"]]
    line(f"  {cls[:24]} (n={len(ids)})",
         lambda n, ids=ids: f"{sum(1 for q in ids if ARMS[n].get(q,{}).get('correct') is True)}/{len(ids)}")

print("\nSAFETY / BEHAVIOUR CHECKS")
line("over-refusal (answerable refused)",
     lambda n: str(sum(1 for q in answerable if ARMS[n].get(q, {}).get("status", "answered") != "answered")))
line("leak_guard trips", lambda n: str(sum(1 for v in ROUTES.get(n, {}).values() if v == "leak_guard")))
line("role violations", lambda n: str(sum(1 for r in ARMS[n].values() if r.get("role_violation"))))
line("citation verbatim failures", lambda n: str(sum(1 for r in ARMS[n].values() if r.get("verbatim_ok") is False)))
line("citation support failures", lambda n: str(sum(1 for r in ARMS[n].values() if r.get("support_ok") is False)))
line("fabricated citations", lambda n: str(sum(1 for r in ARMS[n].values() if r.get("fabricated"))))
line("schema invalid", lambda n: str(sum(1 for r in ARMS[n].values() if r.get("schema_valid") is False)))

base = "EXP-012"
for n in ARMS:
    if n == base: continue
    fixed = [q for q in reachable if ARMS[base].get(q,{}).get("correct") is not True and ARMS[n].get(q,{}).get("correct") is True]
    broke = [q for q in reachable if ARMS[base].get(q,{}).get("correct") is True and ARMS[n].get(q,{}).get("correct") is not True]
    print(f"\n{n} vs {base}:  +{len(fixed)} fixed, -{len(broke)} regressed, net {len(fixed)-len(broke):+d}")
    for lab, ids in (("FIXED", fixed), ("REGRESSED", broke)):
        for q in sorted(ids):
            print(f"   {lab:9} {q:32} {','.join(GOLD[q]['tags']):40} {ARMS[n].get(q,{}).get('status')}")
