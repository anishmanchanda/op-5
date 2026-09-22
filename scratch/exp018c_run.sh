#!/usr/bin/env bash
# EXP-018-C: ONE full 146-question DEV validation. Structured output is the only change vs EXP-017.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
D=results/raw/exp018c-qwen-json-schema-full; mkdir -p "$D"
PORT=8095
python3 -m scratch.exp013_preflight || { echo "PREFLIGHT FAILED"; exit 1; }
LLM_BASE_URL=https://api.cerebras.ai/v1 LLM_API_KEY="$CEREBRAS_API_KEY" GEN_MODEL=qwen-3.8-27b \
  GEN_RATE_LIMIT_RPM=900 GEN_MAX_TOKENS=2000 BENCH_LOG="$D/run.calls.jsonl" \
  python3 -m uvicorn scratch.exp018c_service:app --port $PORT --log-level info > "$D/run.service.log" 2>&1 &
PID=$!
until curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null; do sleep 1; done
python3 scripts/run_questions.py --questions vendor/OP-05/questions_dev.jsonl \
  --run-id "exp018c-qwen-json-schema-full/run" --url "http://127.0.0.1:$PORT" --concurrency 12 \
  --price-in 0.99 --price-out 1.49 \
  --note "EXP-018-C: qwen-3.8-27b Cerebras + native json_schema, EXP-010 retrieval, EXP-012 prompt, DEV 146" \
  > "$D/run.run.log" 2>&1 || { echo "RUN FAILED"; tail -5 "$D/run.run.log"; }
kill $PID 2>/dev/null; wait $PID 2>/dev/null
echo "generation complete"
LLM_BASE_URL=$JUDGE_BASE_URL LLM_API_KEY=$JUDGE_API_KEY python3 vendor/OP-05/grader.py \
  --pred "$D/run.answers.jsonl" --gold vendor/OP-05/questions_dev.jsonl \
  --corpus vendor/OP-05/corpus/manifest.jsonl --judge-model gpt-4.1-mini-2025-04-14 \
  --report "$D/grade.json" > "$D/grade.log" 2>&1 && echo "graded" || { echo "GRADE FAILED"; tail -3 "$D/grade.log"; }
