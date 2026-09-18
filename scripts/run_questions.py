"""Send a question file to a running /ask service; write graded-format answers, raw responses and a run summary.

Only {id, question, role, as_of} leave this script, mirroring references/evaluation_inputs.py, so gold
labels cannot reach the service even when the input file carries them.

    python scripts/run_questions.py --questions vendor/OP-05/questions_dev.jsonl --run-id dev-001
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def pctl(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, max(0, round(p * len(xs) + 0.5) - 1))], 1)  # nearest-rank


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--url", default=f"http://127.0.0.1:{os.environ.get('PORT', '8080')}")
    ap.add_argument("--concurrency", type=int, default=12)
    ap.add_argument("--price-in", type=float, default=float(os.environ.get("GEN_PRICE_IN_PER_M", "0.25")))
    ap.add_argument("--price-out", type=float, default=float(os.environ.get("GEN_PRICE_OUT_PER_M", "2.00")))
    ap.add_argument("--note", default="")
    a = ap.parse_args()

    src = Path(a.questions).read_bytes()
    rows = [json.loads(l) for l in src.decode().splitlines() if l.strip()]
    sem = asyncio.Semaphore(a.concurrency)
    raw_dir = ROOT / "results/raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")

    async with httpx.AsyncClient(timeout=180) as http:
        health = (await http.get(f"{a.url}/healthz")).json()

        async def one(q: dict) -> dict:
            body = {k: q[k] for k in ("id", "question", "role", "as_of") if k in q}
            async with sem:
                t0 = time.perf_counter()
                try:
                    r = await http.post(f"{a.url}/ask", json=body)
                    out = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"error": r.text[:200]}
                    out["http_status"] = r.status_code
                except httpx.HTTPError as e:
                    out = {"error": f"{type(e).__name__}: {e}", "http_status": None}
                out["id"] = q["id"]
                out["client_latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
                return out

        t_all = time.perf_counter()
        results = await asyncio.gather(*[one(q) for q in rows])
        wall_s = time.perf_counter() - t_all

    ok = [r for r in results if r.get("http_status") == 200]
    usage = [r["meta"]["usage"] for r in ok]
    tin = [u.get("input_tokens", 0) for u in usage]
    tout = [u.get("output_tokens", 0) for u in usage]
    cost = [(i * a.price_in + o * a.price_out) / 1e6 for i, o in zip(tin, tout)]
    models = sorted({u["model"] for u in usage if u.get("model")})

    answers = raw_dir / f"{a.run_id}.answers.jsonl"
    answers.write_text("".join(json.dumps({"id": r["id"], "status": r["status"], "answer": r["answer"], "citations": r["citations"],
                                           "cost_usd": round(c, 8), "latency_ms": r["client_latency_ms"]}) + "\n"
                               for r, c in zip(ok, cost)))
    (raw_dir / f"{a.run_id}.responses.jsonl").write_text("".join(json.dumps(r) + "\n" for r in results))

    lat = [r["client_latency_ms"] for r in ok]
    summary = {
        "run_id": a.run_id, "started_utc": started, "note": a.note, "questions": a.questions,
        "input_sha256": hashlib.sha256(src).hexdigest(), "n": len(rows), "ok": len(ok), "errors": len(rows) - len(ok),
        "concurrency": a.concurrency, "wall_seconds": round(wall_s, 1),
        "model": models,
        "request_shape": {"profile": os.environ.get("LLM_PROFILE") or "auto", "base_url": os.environ.get("LLM_BASE_URL", ""),
                          "reasoning_effort": os.environ.get("GEN_REASONING_EFFORT", ""),
                          "json_mode": os.environ.get("GEN_JSON_MODE", "")},
        "price_per_m_tokens": {"input": a.price_in, "output": a.price_out},
        "status": dict(Counter(r["status"] for r in ok)), "routes": dict(Counter(r["meta"]["route"] for r in ok)),
        "llm_calls": sum(1 for u in usage if u.get("input_tokens")),
        "tokens_per_question": {"input_mean": round(statistics.mean(tin), 1) if tin else None,
                                "output_mean": round(statistics.mean(tout), 1) if tout else None},
        "cost_usd": {"total": round(sum(cost), 6), "per_question": round(sum(cost) / len(ok), 8) if ok else None},
        "latency_ms": {"p50": pctl(lat, 0.5), "p95": pctl(lat, 0.95), "max": max(lat) if lat else None},
        "index": {k: health.get(k) for k in ("documents", "passages", "index_seconds", "index_api_cost_usd", "corpus_dir")},
        "answers_path": str(answers.relative_to(ROOT)),
    }
    (raw_dir / f"{a.run_id}.summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
