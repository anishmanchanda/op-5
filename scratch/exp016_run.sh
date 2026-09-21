#!/usr/bin/env bash
# EXP-016 Cerebras run. Provider = LLM_BASE_URL/LLM_API_KEY/GEN_MODEL; everything else frozen.
# Unlike scratch/exp015_run.sh this takes the question file as an argument.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
TAG=$1; QFILE=$2; RPM=$3
D=results/raw/exp016-cerebras-gpt-oss-120b; mkdir -p "$D"
PORT=${PORT:-8092}
python3 -m scratch.exp013_preflight || { echo "PREFLIGHT FAILED - retrieval drifted"; exit 1; }
LLM_BASE_URL=https://api.cerebras.ai/v1 LLM_API_KEY="$CEREBRAS_API_KEY" GEN_MODEL=gpt-oss-120b \
  GEN_RATE_LIMIT_RPM="$RPM" PROVIDER_LABEL=cerebras BENCH_LOG="$D/$TAG.calls.jsonl" \
  python3 -m uvicorn scratch.exp015_service:app --port "$PORT" --log-level info > "$D/$TAG.service.log" 2>&1 &
PID=$!
until curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null; do sleep 1; done
python3 scripts/run_questions.py --questions "$QFILE" \
  --run-id "exp016-cerebras-gpt-oss-120b/$TAG" --url "http://127.0.0.1:$PORT" --concurrency 12 \
  --price-in "${PRICE_IN:-0}" --price-out "${PRICE_OUT:-0}" \
  --note "EXP-016 cerebras $TAG: gpt-oss-120b, EXP-010 retrieval, EXP-012 prompt, RPM=$RPM" \
  > "$D/$TAG.run.log" 2>&1 || { echo "RUN FAILED"; tail -5 "$D/$TAG.run.log"; }
kill $PID 2>/dev/null; wait $PID 2>/dev/null
echo "done: $TAG"
