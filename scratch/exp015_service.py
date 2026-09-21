"""EXP-015: gpt-oss-120b on an alternative provider. Only the inference PROVIDER varies.

    LLM_BASE_URL=https://api.groq.com/openai/v1 LLM_API_KEY=... GEN_MODEL=openai/gpt-oss-120b \
    GEN_RATE_LIMIT_RPM=30 BENCH_LOG=results/raw/exp015-provider-benchmark/groq/probe.calls.jsonl \
        uvicorn scratch.exp015_service:app --port 8090

EXPERIMENTAL. No production file modified. Patched in this process only:
    Corpus.score_all / pipeline.build_messages  <- inherited by importing scratch.exp012_service,
                                                   so EXP-010 retrieval and the EXP-012 prompt cannot
                                                   drift from the runs this is compared against
    RateLimiter.acquire, ChatClient.__call__, AsyncClient.post  <- measurement only (EXP-014 shape)

The provider is expressed entirely through LLM_BASE_URL / LLM_API_KEY / GEN_MODEL, which ChatClient
already reads. Nothing about the request shape is provider-special-cased: every provider gets the
same `plain` profile body (temperature=0, max_tokens=GEN_MAX_TOKENS, no response_format), because a
per-provider request tweak would be a second independent variable.
"""
from __future__ import annotations

import os

# Model identity is frozen; only the route to it may change. Providers namespace the id differently
# (SambaNova "gpt-oss-120b", Groq "openai/gpt-oss-120b"), so the check is on the model name itself.
_model = os.environ.get("GEN_MODEL", "")
assert _model.split("/")[-1] == "gpt-oss-120b", f"EXP-015 fixes the model; got {_model!r}"
os.environ["GEN_MODEL"] = _model  # keep the provider's exact id for the request

# EXP-014's instrumentation asserts GEN_MODEL == "gpt-oss-120b" exactly, which a namespaced provider
# id would trip. Importing the pieces directly keeps identical measurement without that assertion.
import contextvars, json, pathlib, time  # noqa: E402
import httpx  # noqa: E402

from scratch.exp012_service import app  # noqa: F401,E402  installs frozen retrieval + prompt
from policybook.llm import ChatClient, RateLimiter  # noqa: E402
from policybook import pipeline  # noqa: E402

assert pipeline.build_messages.__module__ == "scratch.exp012_service", "EXP-012 prompt not installed"

_WAIT = contextvars.ContextVar("limiter_wait", default=0.0)
_ATT = contextvars.ContextVar("attempts", default=None)
LOG = pathlib.Path(os.environ["BENCH_LOG"])
LOG.parent.mkdir(parents=True, exist_ok=True)
LOG.write_text("")
PROVIDER = os.environ.get("PROVIDER_LABEL", os.environ.get("LLM_BASE_URL", ""))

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
                "error": err,
            }) + "\n")


RateLimiter.acquire = _timed_acquire
ChatClient.__call__ = _timed_call
httpx.AsyncClient.post = _timed_post
