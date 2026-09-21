#!/usr/bin/env bash
# Authoritative 146-question run. EXP-010 retrieval + EXP-012 prompt, model as the only variable.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
PORT=${PORT:-8086}
for MODEL in "$@"; do
  SAFE=$(echo "$MODEL" | tr '/.' '__'); D="results/raw/exp013-$SAFE"; mkdir -p "$D"
  echo "=== $MODEL ==="
  GEN_MODEL="$MODEL" BENCH_LOG="$D/calls.jsonl" \
    python3 -m uvicorn scratch.exp013_service:app --port "$PORT" --log-level info > "$D/service.log" 2>&1 &
  PID=$!
  for _ in $(seq 60); do curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null && break; sleep 1; done
  read PIN POUT < <(python3 -c "
import json,urllib.request,os
r=urllib.request.Request(os.environ['LLM_BASE_URL']+'/models',headers={'Authorization':'Bearer '+os.environ['LLM_API_KEY']})
p=[m['pricing'] for m in json.load(urllib.request.urlopen(r))['data'] if m['id']=='$MODEL'][0]
print(float(p['prompt'])*1e6, float(p['completion'])*1e6)")
  python3 scripts/run_questions.py --questions vendor/OP-05/questions_dev.jsonl \
    --run-id "exp013-$SAFE/run" --url "http://127.0.0.1:$PORT" --concurrency 12 \
    --price-in "$PIN" --price-out "$POUT" \
    --note "EXP-013: EXP-010 retrieval + EXP-012 prompt, model=$MODEL, temperature=0" > "$D/run.log" 2>&1 \
    && tail -1 "$D/run.log" >/dev/null && python3 -c "
import json;s=json.load(open('$D/run.summary.json'))
print('  ok=%s err=%s wall=%s p50=%s p95=%s in=%s out=%s'%(s['ok'],s['errors'],s['wall_seconds'],s['latency_ms']['p50'],s['latency_ms']['p95'],s['tokens_per_question']['input_mean'],s['tokens_per_question']['output_mean']))" \
    || { echo "  RUN FAILED"; tail -5 "$D/run.log"; }
  kill $PID 2>/dev/null; wait $PID 2>/dev/null
  LLM_BASE_URL=$JUDGE_BASE_URL LLM_API_KEY=$JUDGE_API_KEY python3 vendor/OP-05/grader.py \
    --pred "$D/run.answers.jsonl" --gold vendor/OP-05/questions_dev.jsonl \
    --corpus vendor/OP-05/corpus/manifest.jsonl --judge-model gpt-4.1-mini-2025-04-14 \
    --report "$D/grade.json" > "$D/grade.log" 2>&1 && echo "  graded" || { echo "  GRADE FAILED"; tail -3 "$D/grade.log"; }
  sleep 3
done
