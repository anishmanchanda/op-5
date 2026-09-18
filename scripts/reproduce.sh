#!/usr/bin/env bash
# Ask the Policy Book (OP-05). Plain Linux or macOS, Python >= 3.10, no GPU.
#
#   ./scripts/reproduce.sh setup              create .venv and install pinned dependencies
#   ./scripts/reproduce.sh test               offline tests (no API key): role isolation, versions, citations, restart
#   ./scripts/reproduce.sh retrieval          offline retrieval/routing diagnostics on dev
#   ./scripts/reproduce.sh serve              run the service in the foreground (POST /ask, GET /healthz)
#   ./scripts/reproduce.sh smoke [RUN_ID]     10-question protocol gate; exit 1 means do not spend a dev run
#   ./scripts/reproduce.sh dev [RUN_ID]       start service, answer dev questions at concurrency 12, grade, stop
#   ./scripts/reproduce.sh heldout [RUN_ID]   same for the unlabelled held-out questions (no grading)
#
# Environment:
#   CORPUS_DIR   corpus directory (manifest.jsonl, passages.jsonl, text/). Default: vendor/OP-05/corpus.
#                The index is rebuilt from these bytes at every start; nothing is persisted.
#   PORT         service port. Default 8080.
#   LLM_BASE_URL, LLM_API_KEY, GEN_MODEL      generation endpoint (the model this service answers with).
#   GEN_REASONING_EFFORT, LLM_PROFILE, GEN_JSON_MODE   see policybook/llm.py for the request-shape profile.
#   GEN_PRICE_IN_PER_M, GEN_PRICE_OUT_PER_M   list prices used for cost accounting. Default 0.25 / 2.00.
#   JUDGE_MODEL, JUDGE_BASE_URL, JUDGE_API_KEY   the grader's rubric judge (a different provider from
#                                                generation, per MODELS.md: pinned to gpt-4.1-mini-2025-04-14
#                                                for OP-05). Set JUDGE_MODEL to enable judged grading in `dev`;
#                                                JUDGE_BASE_URL/JUDGE_API_KEY default to LLM_BASE_URL/LLM_API_KEY
#                                                only if unset, so a generation key is never reused by accident.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
# Local credentials/model config, never committed. A reviewer can pass the same values as env vars.
if [ -f .env ]; then set -a; . ./.env; set +a; fi
export CORPUS_DIR="${CORPUS_DIR:-$ROOT/vendor/OP-05/corpus}"
export PORT="${PORT:-8080}"
PY="$ROOT/.venv/bin/python"
OP05="$ROOT/vendor/OP-05"

setup() {
  [ -x "$PY" ] || python3 -m venv .venv
  "$PY" -m pip --version >/dev/null 2>&1 || "$PY" -m ensurepip >/dev/null  # venvs made by uv ship without pip
  "$PY" -m pip install -q -r requirements.txt
}

start_service() {
  "$PY" -m uvicorn policybook.service:app --host 127.0.0.1 --port "$PORT" --log-level warning \
    > "results/raw/$1.service.log" 2>&1 &
  SERVICE_PID=$!
  trap 'kill $SERVICE_PID 2>/dev/null || true' EXIT
  for _ in $(seq 1 120); do
    curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1 && return 0
    kill -0 "$SERVICE_PID" 2>/dev/null || { cat "results/raw/$1.service.log"; exit 1; }
    sleep 0.5
  done
  echo "service did not become ready" >&2; exit 1
}

run_split() {  # $1 split file, $2 run id, $3 "gate" to require the smoke gate first
  [ -n "${LLM_API_KEY:-}" ] || { echo "LLM_API_KEY is required for $2" >&2; exit 2; }
  mkdir -p results/raw
  start_service "$2"
  if [ "${3:-}" = "gate" ]; then
    # Never spend a full split on a model that cannot follow the evidence-id protocol.
    "$PY" scripts/smoke_gate.py --run-id "$2" || { echo "smoke gate FAILED - not running $2" >&2; exit 3; }
  fi
  "$PY" scripts/run_questions.py --questions "$1" --run-id "$2" --concurrency 12
}

mode="${1:-}"
case "$mode" in
  setup) setup ;;
  test) setup; "$PY" -m pytest -q -p no:warnings ;;
  retrieval) setup; "$PY" scripts/eval_retrieval.py ;;
  serve) setup; exec "$PY" -m uvicorn policybook.service:app --host 0.0.0.0 --port "$PORT" ;;
  smoke)
    setup
    run_id="${2:-smoke-$(date -u +%Y%m%dT%H%M%SZ)}"
    [ -n "${LLM_API_KEY:-}" ] || { echo "LLM_API_KEY is required" >&2; exit 2; }
    mkdir -p results/raw
    start_service "$run_id"
    "$PY" scripts/smoke_gate.py --run-id "$run_id"
    ;;
  dev)
    setup
    run_id="${2:-dev-$(date -u +%Y%m%dT%H%M%SZ)}"
    run_split "$OP05/questions_dev.jsonl" "$run_id" gate
    judge_flag=--no-judge
    [ -n "${JUDGE_MODEL:-}" ] && judge_flag=
    # The judge is a separate provider/model from generation (MODELS.md pins gpt-4.1-mini for it).
    # Fall back to the generation credentials only if no judge-specific ones were given, never the reverse.
    LLM_BASE_URL="${JUDGE_BASE_URL:-${LLM_BASE_URL:-}}" LLM_API_KEY="${JUDGE_API_KEY:-${LLM_API_KEY:-}}" \
      "$PY" "$OP05/grader.py" --pred "results/raw/$run_id.answers.jsonl" --gold "$OP05/questions_dev.jsonl" \
      --corpus "$CORPUS_DIR/manifest.jsonl" --report "results/raw/$run_id.grade.json" $judge_flag
    ;;
  heldout)
    setup
    run_id="${2:-heldout-$(date -u +%Y%m%dT%H%M%SZ)}"
    run_split "$OP05/questions_heldout.jsonl" "$run_id"
    ;;
  *) sed -n '2,24p' "$0"; exit 64 ;;
esac
