"""EXP-017: Cerebras `qwen-3.8-27b` (eligible budget class) on the frozen EXP-010 + EXP-012 stack.

    LLM_BASE_URL=https://api.cerebras.ai/v1 LLM_API_KEY=$CEREBRAS_API_KEY \
    GEN_MODEL=qwen-3.8-27b GEN_RATE_LIMIT_RPM=900 \
    BENCH_LOG=results/raw/exp017-cerebras-qwen-3_8-27b/run.calls.jsonl \
        uvicorn scratch.exp017_cerebras_qwen27b:app --port 8094

EXPERIMENTAL. No production file modified. The ONLY intended independent variable versus EXP-016 is
GEN_MODEL. Retrieval (EXP-010, alpha=0.35) and the generation prompt (EXP-012) are INHERITED by
importing scratch.exp012_service - never retyped - so they cannot drift from the runs this is
compared against. Instrumentation is identical to EXP-015/016.

Model identifier `qwen-3.8-27b` is taken from the Cerebras catalog as recorded in
results/raw/exp015-provider-benchmark/provider_discovery.json and re-confirmed against
GET /v1/models. It is not guessed.
"""
from __future__ import annotations

import contextvars, json, os, pathlib, time

import httpx

# Installs the frozen EXP-010 retrieval patch and the frozen EXP-012 prompt; re-exports the app.
from scratch.exp012_service import app  # noqa: F401
from policybook.llm import ChatClient, RateLimiter
from policybook import pipeline

_model = os.environ.get("GEN_MODEL", "")
assert _model == "qwen-3.8-27b", f"EXP-017 fixes the model to qwen-3.8-27b; got {_model!r}"
assert pipeline.build_messages.__module__ == "scratch.exp012_service", "EXP-012 prompt not installed"
assert (pipeline.TOP_K, pipeline.ANCHOR_K) == (6, 4), "frozen retrieval changed; aborting"

_WAIT = contextvars.ContextVar("limiter_wait", default=0.0)
_ATT = contextvars.ContextVar("attempts", default=None)
LOG = pathlib.Path(os.environ["BENCH_LOG"])
LOG.parent.mkdir(parents=True, exist_ok=True)
LOG.write_text("")
PROVIDER = os.environ.get("PROVIDER_LABEL", "cerebras")

_acquire, _call, _post = RateLimiter.acquire, ChatClient.__call__, httpx.AsyncClient.post


async def _timed_acquire(self):
    t0 = time.perf_counter()
    await _acquire(self)
    _WAIT.set(_WAIT.get() + time.perf_counter() - t0)


async def _timed_post(self, url, **kw):
    t0 = time.perf_counter()
    try:
        r = await _post(self, url, **kw)
        status = r.status_code
        return r
    except Exception as e:
        status = type(e).__name__
        raise
    finally:
        rec = _ATT.get()
        if rec is not None:
            rec.append((status, round(time.perf_counter() - t0, 3)))


async def _timed_call(self, messages):
    _WAIT.set(0.0)
    _ATT.set([])
    t0 = time.perf_counter()
    err = None
    try:
        return await _call(self, messages)
    except Exception as e:
        err = f"{type(e).__name__}: {e}"[:200]
        raise
    finally:
        total, wait, att = time.perf_counter() - t0, _WAIT.get(), _ATT.get() or []
        with LOG.open("a") as f:
            f.write(json.dumps({
                "provider": PROVIDER, "rpm": self.limiter.rpm, "model": self.model,
                "total_s": round(total, 3), "limiter_wait_s": round(wait, 3),
                "generation_s": round(total - wait, 3), "http_s": round(sum(d for _, d in att), 3),
                "attempts": len(att), "statuses": [s for s, _ in att],
                "n_429": sum(1 for s, _ in att if s == 429),
                "n_5xx": sum(1 for s, _ in att if isinstance(s, int) and s >= 500),
                "n_4xx": sum(1 for s, _ in att if isinstance(s, int) and 400 <= s < 500 and s != 429),
                "error": err,
            }) + "\n")


RateLimiter.acquire = _timed_acquire
ChatClient.__call__ = _timed_call
httpx.AsyncClient.post = _timed_post
