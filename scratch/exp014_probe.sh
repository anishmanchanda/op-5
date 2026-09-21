#!/usr/bin/env bash
# Throughput probe. Same 146-question workload every arm; GEN_RATE_LIMIT_RPM is the only variable.
# Ungraded: these arms measure transport, not correctness.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
D=results/raw/exp014-throughput; mkdir -p "$D"
PORT=${PORT:-8087}
for RPM in "$@"; do
  echo "=== RPM $RPM ==="
  [ -f "$D/rpm$RPM.summary.json" ] && { echo "  cached"; continue; }
  GEN_MODEL=gpt-oss-120b GEN_RATE_LIMIT_RPM="$RPM" BENCH_LOG="$D/rpm$RPM.calls.jsonl" \
    python3 -m uvicorn scratch.exp014_service:app --port "$PORT" --log-level warning > "$D/rpm$RPM.service.log" 2>&1 &
  PID=$!
  for _ in $(seq 60); do curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null && break; sleep 1; done
  python3 scripts/run_questions.py --questions vendor/OP-05/questions_dev.jsonl \
    --run-id "exp014-throughput/rpm$RPM" --url "http://127.0.0.1:$PORT" --concurrency 12 \
    --price-in 0.22 --price-out 0.59 --note "EXP-014 probe, gpt-oss-120b, GEN_RATE_LIMIT_RPM=$RPM" \
    > "$D/rpm$RPM.run.log" 2>&1 || { echo "  RUN FAILED"; tail -5 "$D/rpm$RPM.run.log"; }
  kill $PID 2>/dev/null; wait $PID 2>/dev/null
  python3 - "$RPM" <<'PY'
import json, sys
RPM = sys.argv[1]; D = "results/raw/exp014-throughput"
s = json.load(open(f"{D}/rpm{RPM}.summary.json"))
c = [json.loads(l) for l in open(f"{D}/rpm{RPM}.calls.jsonl")]
ok = [r for r in c if not r["error"]]
p = lambda xs, q: round(sorted(xs)[min(len(xs)-1, max(0, round(q*len(xs)+0.5)-1))], 2) if xs else None
gen = [r["generation_s"] for r in ok if r["attempts"] == 1]
print(f"  ok={s['ok']} err={s['errors']} wall={s['wall_seconds']}s 429={sum(r['n_429'] for r in c)} "
      f"5xx={sum(r['n_5xx'] for r in c)} retries={sum(1 for r in c if r['attempts']>1)} "
      f"wait_p95={p([r['limiter_wait_s'] for r in ok], .95)} gen_p95={p(gen, .95)} "
      f"e2e_p95={(s['latency_ms']['p95'] or 0)/1000:.2f}s")
PY
  sleep 5
done
