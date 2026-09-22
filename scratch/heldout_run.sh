#!/usr/bin/env bash
# Held-out validation run. Identical service/config to the committed EXP-016 checkpoint (3d8d9cf);
# only the question file and the output directory differ, so the qualifying configuration is untouched.
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
D=results/raw/heldout-validation; mkdir -p "$D"
PORT=${PORT:-8093}
python3 -m scratch.exp013_preflight || { echo "PREFLIGHT FAILED - retrieval drifted"; exit 1; }
LLM_BASE_URL=https://api.cerebras.ai/v1 LLM_API_KEY="$CEREBRAS_API_KEY" GEN_MODEL=gpt-oss-120b \
  GEN_RATE_LIMIT_RPM=900 PROVIDER_LABEL=cerebras BENCH_LOG="$D/run.calls.jsonl" \
  python3 -m uvicorn scratch.exp015_service:app --port "$PORT" --log-level info > "$D/run.service.log" 2>&1 &
PID=$!
until curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null; do sleep 1; done
python3 scripts/run_questions.py --questions vendor/OP-05/questions_heldout.jsonl \
  --run-id "heldout-validation/run" --url "http://127.0.0.1:$PORT" --concurrency 12 \
  --price-in 0.35 --price-out 0.75 \
  --note "HELD-OUT validation, frozen EXP-016 config from commit 3d8d9cf, gold withheld" \
  > "$D/run.run.log" 2>&1 || { echo "RUN FAILED"; tail -5 "$D/run.run.log"; }
kill $PID 2>/dev/null; wait $PID 2>/dev/null
echo "held-out run complete"
