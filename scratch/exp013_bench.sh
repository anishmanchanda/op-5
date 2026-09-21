#!/usr/bin/env bash
# 20-question benchmark, one arm per model. Everything except GEN_MODEL is inherited from .env.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
OUT=results/raw/model-benchmark
PORT=${PORT:-8085}
for MODEL in "$@"; do
  SAFE=$(echo "$MODEL" | tr '/.' '__')
  echo "=== $MODEL ==="
  if [ -f "$OUT/$SAFE.summary.json" ]; then echo "  already run, skipping"; continue; fi
  GEN_MODEL="$MODEL" BENCH_LOG="$OUT/$SAFE.calls.jsonl" \
    python3 -m uvicorn scratch.exp013_service:app --port "$PORT" --log-level warning \
    > "$OUT/$SAFE.service.log" 2>&1 &
  PID=$!
  for _ in $(seq 60); do curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null && break; sleep 1; done
  PIN=$(python3 -c "import json,urllib.request,os;r=urllib.request.Request('$LLM_BASE_URL/models',headers={'Authorization':'Bearer '+os.environ['LLM_API_KEY']});d=json.load(urllib.request.urlopen(r));p=[m['pricing'] for m in d['data'] if m['id']=='$MODEL'][0];print(float(p['prompt'])*1e6)")
  POUT=$(python3 -c "import json,urllib.request,os;r=urllib.request.Request('$LLM_BASE_URL/models',headers={'Authorization':'Bearer '+os.environ['LLM_API_KEY']});d=json.load(urllib.request.urlopen(r));p=[m['pricing'] for m in d['data'] if m['id']=='$MODEL'][0];print(float(p['completion'])*1e6)")
  python3 scripts/run_questions.py --questions "$OUT/bench20.jsonl" --run-id "model-benchmark/$SAFE" \
    --url "http://127.0.0.1:$PORT" --concurrency 12 --price-in "$PIN" --price-out "$POUT" \
    --note "20q benchmark, EXP-010 retrieval + EXP-012 prompt, model=$MODEL" > "$OUT/$SAFE.run.log" 2>&1
  python3 -c "
import json;s=json.load(open('$OUT/$SAFE.summary.json'))
print('  ok=%s err=%s wall=%ss p50=%s p95=%s in=%s out=%s status=%s'%(s['ok'],s['errors'],s['wall_seconds'],s['latency_ms']['p50'],s['latency_ms']['p95'],s['tokens_per_question']['input_mean'],s['tokens_per_question']['output_mean'],s['status']))" \
    || { echo "  RUN FAILED"; tail -5 "$OUT/$SAFE.run.log"; }
  kill $PID 2>/dev/null; wait $PID 2>/dev/null
  sleep 3
done
