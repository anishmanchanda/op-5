"""Composition-controlled shift analysis. Appends to the audit report. Offline, artifacts only."""
import json, pathlib, collections
D = pathlib.Path("results/raw/heldout-retrieval-audit")
rows = [json.loads(l) for l in open(D/"per_question.jsonl")]
dev=[r for r in rows if r["set"]=="dev"]; held=[r for r in rows if r["set"]=="heldout"]
devq={json.loads(l)["id"]:json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl")}
thr=sorted(r["top1"] for r in dev)[max(0,round(.10*len(dev))-1)]
tg =sorted((r["gap_6_7_rel"] or 1) for r in dev)[max(0,round(.10*len(dev))-1)]
gb=[r for r in dev if "gold_in_selected" in r]

out={"thresholds":{"weak_top1_dev_p10":round(thr,4),"tight_gap_dev_p10":round(tg,4)},
 "weak_top1_by_role":{}, "diagnostic_value_on_dev":{}, "composition":{}}
for role in ("public","ops","legal"):
    d=[r for r in dev if r["role"]==role]; h=[r for r in held if r["role"]==role]
    out["weak_top1_by_role"][role]={"dev_n":len(d),"dev_weak_pct":round(100*sum(1 for r in d if r["top1"]<thr)/len(d),1),
                                    "held_n":len(h),"held_weak_pct":round(100*sum(1 for r in h if r["top1"]<thr)/len(h),1)}
exp=sum((sum(1 for r in dev if r["role"]==ro and r["top1"]<thr)/len([r for r in dev if r["role"]==ro]))
        *len([r for r in held if r["role"]==ro]) for ro in ("public","ops","legal"))
act=sum(1 for r in held if r["top1"]<thr)
out["role_standardised"]={"expected_from_dev_rates":round(exp,1),"expected_pct":round(100*exp/272,1),
    "observed":act,"observed_pct":round(100*act/272,1),"residual_pp":round(100*(act-exp)/272,1)}

wk=[r for r in gb if r["top1"]<thr]; st=[r for r in gb if r["top1"]>=thr]
wg=[r for r in gb if (r["gap_6_7_rel"] or 1)<tg]; sg=[r for r in gb if (r["gap_6_7_rel"] or 1)>=tg]
out["diagnostic_value_on_dev"]={
 "weak_top1_among_119_answerable": len(wk),
 "note_weak_top1": "ZERO answerable dev questions have weak top-1; it is the signature of OOC/role-blocked",
 "top1_median_by_expected_status": {s: round(sorted([r["top1"] for r in dev if devq[r["id"]]["expected_status"]==s])
                                             [len([r for r in dev if devq[r["id"]]["expected_status"]==s])//2],3)
                                    for s in ("answered","not_in_corpus","not_permitted")},
 "weak_rate_by_expected_status": {s: round(100*sum(1 for r in dev if devq[r["id"]]["expected_status"]==s and r["top1"]<thr)
                                  /len([r for r in dev if devq[r["id"]]["expected_status"]==s]),1)
                                  for s in ("answered","not_in_corpus","not_permitted")},
 "tight_gap_recall_selected": round(sum(r["gold_in_selected"] for r in wg)/len(wg),4),
 "loose_gap_recall_selected": round(sum(r["gold_in_selected"] for r in sg)/len(sg),4),
 "tight_gap_n": len(wg), "loose_gap_n": len(sg)}
out["composition"]={
 "dev_labelled_non_answerable_pct": round(100*sum(1 for q in devq.values() if q["expected_status"]!="answered")/146,1),
 "dev_observed_non_answered_pct": round(100*sum(1 for l in open("results/raw/exp016-cerebras-gpt-oss-120b/full.answers.jsonl")
                                                if json.loads(l)["status"]!="answered")/146,1),
 "held_observed_non_answered_pct": round(100*sum(1 for l in open("results/raw/heldout-validation/run.answers.jsonl")
                                                 if json.loads(l)["status"]!="answered")/272,1),
 "held_labelled_non_answerable_pct": None,
 "note": "held-out composition is UNKNOWN (gold withheld); observed non-answered rate is the system's own output, not a label"}
out["tight_gap_rates"]={"dev_pct": round(100*sum(1 for r in dev if (r["gap_6_7_rel"] or 1)<tg)/146,1),
                        "held_pct": round(100*sum(1 for r in held if (r["gap_6_7_rel"] or 1)<tg)/272,1)}
out["flagged_heldout_weakest"]=[{k:r[k] for k in ("id","role","top1","gap_6_7_rel","distinct_docs_selected","anchor_passages_in_context")}
                                for r in sorted(held,key=lambda x:x["top1"])[:20]]
out["flagged_heldout_tightest_cut"]=[{k:r[k] for k in ("id","role","top1","top6","rank7","gap_6_7_rel")}
                                     for r in sorted([x for x in held if x["gap_6_7_rel"] is not None],
                                                     key=lambda x:x["gap_6_7_rel"])[:20]]
json.dump(out, open(D/"shift_analysis.json","w"), indent=2)
print(json.dumps({k:v for k,v in out.items() if not k.startswith("flagged")}, indent=2))
