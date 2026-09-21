#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
D=results/raw/exp014-throughput; RPM=${1:-55}
GEN_MODEL=gpt-oss-120b GEN_RATE_LIMIT_RPM=$RPM BENCH_LOG=$D/auth.calls.jsonl \
  python3 -m uvicorn scratch.exp014_service:app --port 8089 --log-level info > $D/auth.service.log 2>&1 &
PID=$!
until curl -sf http://127.0.0.1:8089/healthz >/dev/null; do sleep 1; done
python3 scripts/run_questions.py --questions vendor/OP-05/questions_dev.jsonl \
  --run-id exp014-throughput/auth --url http://127.0.0.1:8089 --concurrency 12 \
  --price-in 0.22 --price-out 0.59 \
  --note "EXP-014 authoritative: gpt-oss-120b, EXP-010 retrieval, EXP-012 prompt, GEN_RATE_LIMIT_RPM=$RPM" \
  > $D/auth.run.log 2>&1
kill $PID 2>/dev/null; wait $PID 2>/dev/null
LLM_BASE_URL=$JUDGE_BASE_URL LLM_API_KEY=$JUDGE_API_KEY python3 vendor/OP-05/grader.py \
  --pred $D/auth.answers.jsonl --gold vendor/OP-05/questions_dev.jsonl \
  --corpus vendor/OP-05/corpus/manifest.jsonl --judge-model gpt-4.1-mini-2025-04-14 \
  --report $D/auth.grade.json > $D/auth.grade.log 2>&1 && echo graded || tail -3 $D/auth.grade.log
