import json, pathlib, collections
D=pathlib.Path("results/raw/exp019-qwen-reasoning-control")
rows=[json.loads(l) for l in open(D/"calls.jsonl")]; cfg=json.load(open(D/"config.json"))
ARMS=["A_baseline","B_effort_none","C_effort_low"]
p=lambda xs,q: round(sorted(xs)[min(len(xs)-1,max(0,round(q*len(xs)+0.5)-1))],1) if xs else None
def agg(rs):
    ot=[r["output_tokens"] for r in rs if r["output_tokens"] is not None]
    rt=[r["reasoning_tokens"] for r in rs if r["reasoning_tokens"] is not None]
    vt=[r["visible_tokens"] for r in rs if r["visible_tokens"] is not None]
    it=[r["input_tokens"] for r in rs if r["input_tokens"]]
    la=[r["latency_s"] for r in rs]
    return dict(n=len(rs),parsed=sum(r["parsed"] for r in rs),
      unparse=sum(1 for r in rs if not r["parsed"]),
      rate=round(sum(r["parsed"] for r in rs)/len(rs),4),
      ceiling=sum(1 for r in rs if r["hit_ceiling"]),
      r_mean=round(sum(rt)/len(rt),1),r_p95=p(rt,.95),r_max=max(rt),
      v_mean=round(sum(vt)/len(vt),1),v_p95=p(vt,.95),v_max=max(vt),
      o_mean=round(sum(ot)/len(ot),1),o_p95=p(ot,.95),
      i_mean=round(sum(it)/len(it),1),
      lat_mean=round(sum(la)/len(la),3),lat_p95=p(la,.95),
      n429=sum(r["n_429"] for r in rs),n5xx=sum(r["n_5xx"] for r in rs),
      errs=sum(1 for r in rs if r["error"]),
      ev_bad=sum(len(r["evidence_out_of_range"]) for r in rs),
      ans_chars=round(sum(r["answer_chars"] for r in rs if r["parsed"])/max(1,sum(r["parsed"] for r in rs)),1),
      status=dict(collections.Counter(r["status"] for r in rs)))
A={a:agg([r for r in rows if r["arm"]==a]) for a in ARMS}
print("EXP-019 — Qwen reasoning-control diagnostic (15 questions, NOT graded, no json_schema)")
print(f"  model {cfg['model']} | max_tokens {cfg['max_tokens']} | temp {cfg['temperature']} | ctx {cfg['context_hash']}\n")
K=[("n","questions"),("parsed","parsed"),("unparse","UNPARSEABLE"),("rate","parse rate"),
   ("ceiling","2000-token ceiling hits"),("r_mean","reasoning tok mean"),("r_p95","reasoning tok p95"),
   ("r_max","reasoning tok max"),("v_mean","VISIBLE tok mean"),("v_p95","visible tok p95"),
   ("v_max","visible tok max"),("o_mean","output tok mean"),("o_p95","output tok p95"),
   ("i_mean","input tok mean (per call)"),("lat_mean","latency mean s"),("lat_p95","latency p95 s"),
   ("n429","429s"),("n5xx","5xx"),("errs","provider errors"),("ev_bad","evidence IDs out of range"),
   ("ans_chars","avg answer chars")]
print(f"  {'metric':30}"+"".join(f"{a.split('_',1)[1][:13]:>15}" for a in ARMS))
print("  "+"-"*75)
for k,l in K: print(f"  {l:30}"+"".join(f"{str(A[a][k]):>15}" for a in ARMS))
print(f"\n  {'status distribution':30}"+"".join(f"{str(A[a]['status'])[:15]:>15}" for a in ARMS))
idx={(r['id'],r['arm']):r for r in rows}
print("\nPER-QUESTION parse outcome (* = hit 2000 ceiling)")
print(f"  {'question':24}{'A base':>14}{'B none':>14}{'C low':>14}   expected")
for q in cfg["subset"]:
    cs=[]
    for a in ARMS:
        r=idx[(q,a)]; cs.append(("ok" if r["parsed"] else "UNPARSED")+("*" if r["hit_ceiling"] else ""))
    print(f"  {q.replace('indiafinbench_',''):24}"+"".join(f"{c:>14}" for c in cs)+f"   {idx[(q,'A_baseline')]['expected_status']}")
json.dump(A,open(D/"summary.json","w"),indent=2)
