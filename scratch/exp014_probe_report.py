"""EXP-014 probe table. Same 146-question workload every arm; GEN_RATE_LIMIT_RPM is the only variable."""
import json, pathlib, re

D = pathlib.Path("results/raw/exp014-throughput")
ARMS = [("55", "rpm55"), ("55 (replicate)", "rpm55rep"), ("58", "rpm58"), ("60", "rpm60"), ("65", "rpm65"),
        ("70", "rpm70"), ("85", "rpm85"), ("120", "rpm120"), ("150", "rpm150"), ("300", "rpm300")]
p = lambda xs, q: round(sorted(xs)[min(len(xs) - 1, max(0, round(q * len(xs) + 0.5) - 1))], 2) if xs else None

H = (f"{'RPM':>14} {'req':>4} {'done':>5} {'429':>4} {'retry':>6} {'err':>4} | {'wait p50':>8} {'wait p95':>8}"
     f" | {'http p50':>8} {'http p95':>8} | {'e2e p50':>8} {'e2e p95':>8} | {'thru/min':>8} {'wall':>7}")
print(H); print("-" * len(H))
out = []
for lab, stem in ARMS:
    s = json.load(open(D / f"{stem}.summary.json"))
    c = [json.loads(l) for l in open(D / f"{stem}.calls.jsonl")]
    ok = [r for r in c if not r["error"]]
    # http_s is the pure transport time of the attempts that reached the provider: it excludes BOTH
    # our limiter wait and the 429 backoff sleeps, so it is the only clean intrinsic-latency measure.
    http1 = [r["http_s"] for r in ok if r["attempts"] == 1]
    wait = [r["limiter_wait_s"] for r in ok]
    e = s["errors"]
    row = dict(rpm=lab, req=len(c), done=len(ok), n429=sum(r["n_429"] for r in c),
               retry=sum(1 for r in c if r["attempts"] > 1), err=e,
               wait50=p(wait, .5), wait95=p(wait, .95), http50=p(http1, .5), http95=p(http1, .95),
               e2e50=(s["latency_ms"]["p50"] or 0) / 1000, e2e95=(s["latency_ms"]["p95"] or 0) / 1000,
               thru=round(len(ok) / s["wall_seconds"] * 60, 1), wall=s["wall_seconds"])
    out.append(row)
    print(f"{lab:>14} {row['req']:>4} {row['done']:>5} {row['n429']:>4} {row['retry']:>6} {row['err']:>4} |"
          f" {row['wait50']:>8} {row['wait95']:>8} | {row['http50']:>8} {row['http95']:>8} |"
          f" {row['e2e50']:>8.2f} {row['e2e95']:>8.2f} | {row['thru']:>8} {row['wall']:>7}")
(D / "probe_results.json").write_text(json.dumps(out, indent=2) + "\n")
print("\nreq = LLM calls attempted (146 questions, the rest are pre-LLM refusals)")
print("err = questions that returned no answer at all (attempt budget exhausted against 429s)")
print("thru = SUCCESSFUL calls per minute of wall clock")
