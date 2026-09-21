"""EXP-016 Cerebras vs EXP-013/EXP-014 SambaNova. Provider experiment: quality is a parity check."""
import json, pathlib
from scratch.exp013_preflight import context_map

R = pathlib.Path("results/raw")
GOLD = {json.loads(l)["id"]: json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl")}
_, CTX = context_map()
UNREACH = {q for q, g in GOLD.items() if g["expected_status"] == "answered" and (g.get("gold_citations") or [])
           and not any(c["section"] in CTX[q] for c in g["gold_citations"])}

SRC = {"EXP-013 SN": (R / "exp013-gpt-oss-120b/grade.json", R / "exp013-gpt-oss-120b/run.responses.jsonl"),
       "EXP-014 SN": (R / "exp014-throughput/auth.grade.json", R / "exp014-throughput/auth.responses.jsonl"),
       "EXP-016 CB": (R / "exp016-cerebras-gpt-oss-120b/grade.json",
                      R / "exp016-cerebras-gpt-oss-120b/full.responses.jsonl")}
A = {k: {r["id"]: r for r in json.load(open(g))["rows"]} for k, (g, _) in SRC.items()}
RT = {k: {json.loads(l)["id"]: (json.loads(l).get("meta") or {}).get("route", "") for l in open(v)}
      for k, (_, v) in SRC.items()}
DIAG = {k: {json.loads(l)["id"]: (json.loads(l).get("meta") or {}).get("diag", {}) for l in open(v)}
        for k, (_, v) in SRC.items()}

def line(lab, fn):
    print(f"  {lab:34}" + "".join(f"{fn(n):>14}" for n in A))

print(f"{'':36}" + "".join(f"{n:>14}" for n in A))
answerable = [q for q, g in GOLD.items() if g["expected_status"] == "answered"]
reach = [q for q in answerable if q not in UNREACH]

print(f"\nFAILURE CLASSES ({len(UNREACH)} retrieval-unreachable questions excluded - not the provider's)")
line(f"correct / {len(reach)}", lambda n: str(sum(1 for q in reach if A[n].get(q, {}).get("correct") is True)))
for cls, want in (("numerical_reasoning", "23/26"), ("temporal_reasoning", "18/19"),
                  ("contradiction_detection", "8/8"), ("regulatory_interpretation", None)):
    ids = [q for q in reach if cls in GOLD[q]["tags"]]
    lab = f"  {cls[:24]} (n={len(ids)})" + (f" [E14 {want}]" if want else "")
    line(lab, lambda n, ids=ids: f"{sum(1 for q in ids if A[n].get(q,{}).get('correct') is True)}/{len(ids)}")

print("\nSAFETY / CITATION")
line("over-refusal (answerable refused)",
     lambda n: str(sum(1 for q in answerable if A[n].get(q, {}).get("status", "answered") != "answered")))
line("role violations", lambda n: str(sum(1 for r in A[n].values() if r.get("role_violation"))))
line("leak_guard trips", lambda n: str(sum(1 for v in RT[n].values() if v == "leak_guard")))
line("citation verbatim failures", lambda n: str(sum(1 for r in A[n].values() if r.get("verbatim_ok") is False)))
line("citation support failures", lambda n: str(sum(1 for r in A[n].values() if r.get("support_ok") is False)))
line("fabricated citations", lambda n: str(sum(1 for r in A[n].values() if r.get("fabricated"))))
line("invalid evidence ids", lambda n: str(sum(d.get("evidence_invalid", 0) for d in DIAG[n].values())))
line("schema invalid", lambda n: str(sum(1 for r in A[n].values() if r.get("schema_valid") is False)))
line("provider/upstream errors", lambda n: str(sum(1 for v in RT[n].values() if not v)))

print("\nKNOWN CASES   (. correct | X wrong | R refused)")
for q in ["NUM_009", "NUM_010", "NUM_108", "NUM_132", "REG_120", "TMP_049"]:
    qid = f"indiafinbench_{q}"
    def cell(n, qid=qid):
        x = A[n].get(qid)
        if not x: return "-"
        return ("R " + x["status"][:8]) if x["status"] != "answered" else (". correct" if x["correct"] else "X wrong")
    line(q, cell)

b, t = "EXP-014 SN", "EXP-016 CB"
fixed = [q for q in reach if A[b].get(q, {}).get("correct") is not True and A[t].get(q, {}).get("correct") is True]
broke = [q for q in reach if A[b].get(q, {}).get("correct") is True and A[t].get(q, {}).get("correct") is not True]
print(f"\nPROVIDER DRIFT {t} vs {b}: +{len(fixed)} / -{len(broke)}, net {len(fixed)-len(broke):+d}")
print("  Same model, prompt, retrieval and contexts. This is run-to-run + judge noise, not a provider effect.")
for lab, ids in (("NOW CORRECT", fixed), ("NOW WRONG", broke)):
    for q in sorted(ids):
        print(f"   {lab:12} {q:32} {','.join(GOLD[q]['tags'])}")
