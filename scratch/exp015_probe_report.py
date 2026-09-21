"""EXP-015 probe metrics for one provider run. Counts every question, including failures."""
import json, sys, pathlib

D = pathlib.Path(sys.argv[1])          # e.g. results/raw/exp015-provider-benchmark/groq
TAG = sys.argv[2] if len(sys.argv) > 2 else "probe"
s = json.load(open(D / f"{TAG}.summary.json"))
calls = [json.loads(l) for l in open(D / f"{TAG}.calls.jsonl")]
resp = [json.loads(l) for l in open(D / f"{TAG}.responses.jsonl")]
ok = [r for r in calls if not r["error"]]
p = lambda xs, q: round(sorted(xs)[min(len(xs) - 1, max(0, round(q * len(xs) + 0.5) - 1))], 2) if xs else None

# System-level latency: every question that was asked, with failures carried at their observed
# wall time. Excluding them would be the survivorship bias the brief forbids.
all_lat = [r["client_latency_ms"] / 1000 for r in resp if r.get("client_latency_ms") is not None]
ok_lat = [r["client_latency_ms"] / 1000 for r in resp if r.get("http_status") == 200]
http1 = [r["http_s"] for r in ok if r["attempts"] == 1]

out = {
    "provider": calls[0]["provider"] if calls else None, "model": calls[0]["model"] if calls else None,
    "configured_rpm": calls[0]["rpm"] if calls else None,
    "questions": s["n"], "questions_answered": s["ok"], "questions_failed": s["errors"],
    "llm_calls_attempted": len(calls), "llm_calls_completed": len(ok),
    "llm_calls_failed": len(calls) - len(ok),
    "http_429": sum(r["n_429"] for r in calls), "http_5xx": sum(r["n_5xx"] for r in calls),
    "other_http_errors": sum(1 for r in calls for st in r["statuses"]
                             if not isinstance(st, int) or (st >= 400 and st != 429 and st < 500)),
    "retries": sum(1 for r in calls if r["attempts"] > 1),
    "limiter_wait_s": {"p50": p([r["limiter_wait_s"] for r in ok], .5),
                       "p95": p([r["limiter_wait_s"] for r in ok], .95)},
    "provider_backoff_s": {"p50": p([round(r["generation_s"] - r["http_s"], 3) for r in ok], .5),
                           "p95": p([round(r["generation_s"] - r["http_s"], 3) for r in ok], .95),
                           "note": "generation minus pure HTTP time = 429 backoff sleeps"},
    "intrinsic_generation_s": {"p50": p(http1, .5), "p95": p(http1, .95),
                               "note": "single-attempt HTTP time only; no limiter wait, no backoff"},
    "e2e_all_questions_s": {"p50": p(all_lat, .5), "p95": p(all_lat, .95),
                            "note": "ALL questions including failures - the system-level number"},
    "e2e_successful_only_s": {"p50": p(ok_lat, .5), "p95": p(ok_lat, .95),
                              "note": "survivorship-biased; reported only for contrast"},
    "throughput_successful_calls_per_min": round(len(ok) / s["wall_seconds"] * 60, 2),
    "wall_seconds": s["wall_seconds"],
    "tokens": s["tokens_per_question"], "cost_usd": s["cost_usd"], "status": s["status"],
}
(D / f"{TAG}_metrics.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps(out, indent=2))
