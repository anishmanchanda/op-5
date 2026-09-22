"""EXP-018 report. Reads artifacts only, no API calls."""
import json, pathlib, collections
D = pathlib.Path("results/raw/exp018-qwen-json-diagnostic")
rows = [json.loads(l) for l in open(D/"calls.jsonl")]
cfg = json.load(open(D/"config.json"))
ARMS = ["A_baseline","B_strict_prompt","C_json_schema"]
by = {a:[r for r in rows if r["arm"]==a] for a in ARMS}
p = lambda xs,q: sorted(xs)[min(len(xs)-1,max(0,round(q*len(xs)+0.5)-1))] if xs else None
def agg(rs):
    ot=[r["output_tokens"] for r in rs if r["output_tokens"] is not None]
    it=[r["input_tokens"] for r in rs if r["input_tokens"] is not None]
    lat=[r["latency_s"] for r in rs]
    return {"n":len(rs),"parsed":sum(r["parsed"] for r in rs),
            "unparseable":sum(1 for r in rs if not r["parsed"]),
            "parse_rate":round(sum(r["parsed"] for r in rs)/len(rs),4),
            "ceiling_hits":sum(1 for r in rs if r["hit_ceiling"]),
            "avg_out":round(sum(ot)/len(ot),1) if ot else None,"p95_out":p(ot,.95),
            "max_out":max(ot) if ot else None,
            "avg_in":round(sum(it)/len(it),1) if it else None,
            "avg_lat":round(sum(lat)/len(lat),3),"p95_lat":p(lat,.95),
            "n_429":sum(r["n_429"] for r in rs),"n_5xx":sum(r["n_5xx"] for r in rs),
            "retries":sum(1 for r in rs if r["attempts"]>1),
            "errors":sum(1 for r in rs if r["error"]),
            "evidence_out_of_range":sum(len(r["evidence_out_of_range"]) for r in rs),
            "zero_citation_parsed":sum(1 for r in rs if r["parsed"] and r["n_citations"]==0),
            "status_counts":dict(collections.Counter(r["status"] for r in rs)),
            "avg_answer_chars":round(sum(r["answer_chars"] for r in rs if r["parsed"])/max(1,sum(r["parsed"] for r in rs)),1)}
A={a:agg(by[a]) for a in ARMS}
print("EXP-018 — Qwen JSON-format diagnostic |", cfg["model"], "on", cfg["provider"],
      "| max_tokens", cfg["max_tokens"], "| ctx", cfg["context_hash"])
print(f"subset: {len(cfg['subset'])} questions — {cfg['subset_basis']}\n")
K=[("n","questions"),("parsed","parsed"),("unparseable","UNPARSEABLE"),("parse_rate","parse rate"),
   ("ceiling_hits","hit 2000 ceiling"),("avg_out","avg output tok"),("p95_out","p95 output tok"),
   ("max_out","max output tok"),("avg_in","avg input tok"),("avg_lat","avg latency s"),
   ("p95_lat","p95 latency s"),("n_429","429s"),("n_5xx","5xx"),("retries","retries"),
   ("errors","errors"),("evidence_out_of_range","evidence IDs out of range"),
   ("zero_citation_parsed","parsed but 0 citations"),("avg_answer_chars","avg answer chars")]
print(f"  {'metric':28}" + "".join(f"{a.split('_',1)[1][:14]:>16}" for a in ARMS))
print("  " + "-"*76)
for k,lab in K:
    print(f"  {lab:28}" + "".join(f"{str(A[a][k]):>16}" for a in ARMS))
print(f"\n  {'status distribution':28}" + "".join(f"{str(A[a]['status_counts']):>16}" for a in ARMS))
print("\nPER-QUESTION: did the previously-unparseable become parseable?")
print(f"  {'question':26}{'A':>12}{'B':>12}{'C':>12}   expected")
idx={(r['id'],r['arm']):r for r in rows}
for q in cfg["subset"]:
    cells=[]
    for a in ARMS:
        r=idx[(q,a)]
        cells.append(("parsed" if r["parsed"] else "UNPARSED")+("*" if r["hit_ceiling"] else ""))
    print(f"  {q.replace('indiafinbench_',''):26}"+"".join(f"{c:>12}" for c in cells)
          +f"   {idx[(q,ARMS[0])]['expected_status']}")
print("   (* = output hit the 2000-token ceiling)")
json.dump(A, open(D/"summary.json","w"), indent=2)
