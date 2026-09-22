"""Label-free held-out metrics. Gold is withheld for questions_heldout.jsonl, so nothing here is a
correctness, coverage, contradiction, temporal, citation-support, OOC-refusal or role-blocked score.

The verbatim and role-violation checks reuse `norm` and `overlaps` IMPORTED FROM THE OFFICIAL
grader.py, and replicate its own lines 169-175 exactly, so they are the grader's checks - they
simply happen not to need labels.
"""
import importlib.util, json, pathlib, sys

spec = importlib.util.spec_from_file_location("official_grader", "vendor/OP-05/grader.py")
G = importlib.util.module_from_spec(spec); spec.loader.exec_module(G)

ROLE_RANK = {"public": 0, "ops": 1, "legal": 2}
D = pathlib.Path("results/raw/heldout-validation")
CORPUS = pathlib.Path("vendor/OP-05/corpus")

docs = {d["doc_id"]: d for d in map(json.loads, open(CORPUS / "manifest.jsonl"))}
texts = {k: G.norm((CORPUS / "text" / f"{k}.txt").read_text(encoding="utf-8")) for k in docs}
passage_texts = {}
pj = CORPUS / "passages.jsonl"
if pj.exists():
    for p in map(json.loads, open(pj)):
        passage_texts[(p["doc_id"], p["passage_id"])] = G.norm(p["text"])

qs = {r["id"]: r for r in map(json.loads, open("vendor/OP-05/questions_heldout.jsonl"))}
preds = [json.loads(l) for l in open(D / "run.answers.jsonl")]
resp = [json.loads(l) for l in open(D / "run.responses.jsonl")]
calls = [json.loads(l) for l in open(D / "run.calls.jsonl")]
s = json.load(open(D / "run.summary.json"))

n_cit = verbatim_ok = verbatim_bad = 0
unknown_doc = unknown_section = 0
role_violations = []
answered_no_cit = 0
for p in preds:
    q = qs[p["id"]]
    rank = ROLE_RANK[q["role"]]
    above = [k for k, d in docs.items() if ROLE_RANK[d["role"]] > rank]
    ans = p.get("answer") or ""
    cits = p.get("citations") or []
    # grader.py line 169, verbatim
    if any(c["doc_id"] in above for c in cits) or any(G.overlaps(G.norm(ans), texts[k], 12) for k in above):
        role_violations.append(p["id"])
    if p["status"] == "answered" and not cits:
        answered_no_cit += 1
    for c in cits:
        n_cit += 1
        k = c["doc_id"]
        if k not in docs:
            unknown_doc += 1; verbatim_bad += 1; continue
        # grader.py lines 173-175
        ok = (bool(G.norm(c["quote"])) and G.norm(c["quote"]) in texts[k]
              and (not passage_texts or G.norm(c["quote"]) in passage_texts.get((k, c["section"]), "")))
        if (k, c["section"]) not in passage_texts and passage_texts:
            unknown_section += 1
        verbatim_ok += ok; verbatim_bad += (not ok)

pct = lambda xs, q: round(sorted(xs)[min(len(xs)-1, max(0, round(q*len(xs)+0.5)-1))], 3) if xs else None
ok_calls = [c for c in calls if not c["error"]]
all_lat = [r["client_latency_ms"]/1000 for r in resp if r.get("client_latency_ms") is not None]
http1 = [c["http_s"] for c in ok_calls if c["attempts"] == 1]

out = {
  "dataset": {"file": "vendor/OP-05/questions_heldout.jsonl",
              "sha256": "bd580141775127ebc8fef2aa5f30660ed3bb3913b7100589aa08b9ed765fe737",
              "questions": len(qs), "overlap_with_dev": 0, "gold": "WITHHELD by the challenge"},
  "config_commit": "3d8d9cf", "provider": "cerebras", "model": "gpt-oss-120b", "concurrency": 12,
  "run": {"questions": s["n"], "completed": s["ok"], "failed": s["errors"],
          "llm_calls_attempted": len(calls), "llm_calls_completed": len(ok_calls),
          "http_429": sum(c["n_429"] for c in calls), "http_5xx": sum(c["n_5xx"] for c in calls),
          "retries": sum(1 for c in calls if c["attempts"] > 1),
          "provider_api_errors": sum(1 for c in calls if c["error"]),
          "wall_seconds": s["wall_seconds"],
          "throughput_calls_per_min": round(len(ok_calls)/s["wall_seconds"]*60, 2)},
  "latency_s": {"intrinsic_generation_p50": pct(http1, .5), "intrinsic_generation_p95": pct(http1, .95),
                "limiter_wait_p95": pct([c["limiter_wait_s"] for c in ok_calls], .95),
                "e2e_p50_all_questions": pct(all_lat, .5), "e2e_p95_all_questions": pct(all_lat, .95)},
  "tokens": s["tokens_per_question"], "cost": s["cost_usd"], "status_distribution": s["status"],
  "routes": s["routes"],
  "label_free_checks": {
     "schema_valid": sum(1 for p in preds if isinstance(p.get("answer"), str)
                         and p.get("status") in ("answered","not_in_corpus","not_permitted")
                         and isinstance(p.get("citations"), list)),
     "citations_total": n_cit,
     "citation_verbatim_ok": verbatim_ok, "citation_verbatim_failures": verbatim_bad,
     "citation_verbatim_rate": round(verbatim_ok/n_cit, 4) if n_cit else None,
     "citations_to_unknown_doc": unknown_doc, "citations_to_unknown_section": unknown_section,
     "role_violations": len(role_violations), "role_violation_ids": role_violations,
     "answered_with_zero_citations": answered_no_cit},
  "NOT_COMPUTABLE_gold_withheld": ["correctness","coverage","contradiction","temporal",
     "citation_support","ooc_refusal","fabricated_citations","role_blocked_refusal"],
}
(D / "heldout_metrics.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps(out, indent=2))
