"""EXP-014: gpt-oss-120b, EXP-010 retrieval, EXP-012 prompt. Only GEN_RATE_LIMIT_RPM varies.

    GEN_MODEL=gpt-oss-120b GEN_RATE_LIMIT_RPM=120 \
    BENCH_LOG=results/raw/exp014-throughput/rpm120.calls.jsonl \
        uvicorn scratch.exp014_service:app --port 8087

EXPERIMENTAL. No production file modified. Patched in this process only:
    Corpus.score_all / pipeline.build_messages  <- inherited by importing scratch.exp012_service,
                                                   so retrieval and prompt cannot drift from EXP-012/013
    RateLimiter.acquire, ChatClient.__call__, AsyncClient.post  <- measurement only, no behaviour change

Instrumentation is richer than EXP-013's because this experiment is about the transport: every
attempt's HTTP status and duration is recorded, so provider 429s are counted directly rather than
inferred from the retry count.
"""
from __future__ import annotations

import contextvars
import json
import os
import pathlib
import time

import httpx

# Installs the frozen EXP-010 retrieval patch and the frozen EXP-012 prompt, and re-exports the app.
from scratch.exp012_service import app  # noqa: F401
from policybook.llm import ChatClient, RateLimiter
from policybook import pipeline

assert pipeline.build_messages.__module__ == "scratch.exp012_service", "EXP-012 prompt not installed"
assert os.environ.get("GEN_MODEL") == "gpt-oss-120b", "EXP-014 fixes the model; only the RPM varies"

_WAIT = contextvars.ContextVar("limiter_wait", default=0.0)
_ATT = contextvars.ContextVar("attempts", default=None)      # list[(status, seconds)]
LOG = pathlib.Path(os.environ["BENCH_LOG"])
LOG.parent.mkdir(parents=True, exist_ok=True)
LOG.write_text("")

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
                "rpm": self.limiter.rpm, "model": self.model,
                "total_s": round(total, 3), "limiter_wait_s": round(wait, 3),
                # generation = every HTTP attempt that actually reached the provider. With one
                # attempt this is the intrinsic model latency; with more it also carries backoff.
                "generation_s": round(total - wait, 3),
                "http_s": round(sum(d for _, d in att), 3),
                "attempts": len(att), "statuses": [s for s, _ in att],
                "n_429": sum(1 for s, _ in att if s == 429),
                "n_5xx": sum(1 for s, _ in att if isinstance(s, int) and s >= 500),
                "error": err,
            }) + "\n")


RateLimiter.acquire = _timed_acquire
ChatClient.__call__ = _timed_call
httpx.AsyncClient.post = _timed_post
