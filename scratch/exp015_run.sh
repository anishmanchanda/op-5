#!/usr/bin/env bash
# EXP-015 provider run. Provider = LLM_BASE_URL/LLM_API_KEY/GEN_MODEL; everything else frozen.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
LABEL=$1; BASE=$2; MODEL=$3; KEY=$4; RPM=$5; TAG=${6:-probe}
D=results/raw/exp015-provider-benchmark/$LABEL; mkdir -p "$D"
PORT=${PORT:-8091}
python3 -m scratch.exp013_preflight || { echo "PREFLIGHT FAILED"; exit 1; }
LLM_BASE_URL="$BASE" LLM_API_KEY="$KEY" GEN_MODEL="$MODEL" GEN_RATE_LIMIT_RPM="$RPM" \
  PROVIDER_LABEL="$LABEL" BENCH_LOG="$D/$TAG.calls.jsonl" \
  python3 -m uvicorn scratch.exp015_service:app --port "$PORT" --log-level info > "$D/$TAG.service.log" 2>&1 &
PID=$!
until curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null; do sleep 1; done
python3 scripts/run_questions.py --questions vendor/OP-05/questions_dev.jsonl \
  --run-id "exp015-provider-benchmark/$LABEL/$TAG" --url "http://127.0.0.1:$PORT" --concurrency 12 \
  --price-in 0 --price-out 0 --note "EXP-015 $LABEL $TAG: gpt-oss-120b, EXP-010 retrieval, EXP-012 prompt, RPM=$RPM (free tier)" \
  > "$D/$TAG.run.log" 2>&1
kill $PID 2>/dev/null; wait $PID 2>/dev/null
echo "run complete: $D/$TAG"
