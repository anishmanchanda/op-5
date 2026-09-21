"""EXP-013: EXP-010 retrieval + the EXP-012 prompt, verbatim, with the generation model as the ONLY
variable. Adds per-call latency instrumentation so provider queueing can be separated from generation.

    GEN_MODEL=gpt-oss-120b BENCH_LOG=results/raw/model-benchmark/gpt-oss-120b.calls.jsonl \
        uvicorn scratch.exp013_service:app --port 8085

EXPERIMENTAL. No production file modified. Patched in this process only:
    Corpus.score_all        <- EXP-010 query expansion, alpha=0.35   (byte-identical to exp012_service)
    pipeline.build_messages <- EXP-012 ablated prompt                 (imported, not re-typed)
    RateLimiter.acquire     <- records limiter wait, no behaviour change
    ChatClient.__call__     <- records timings, no behaviour change

The prompt and the retrieval patch are IMPORTED from scratch.exp012_service rather than copied, so
they cannot silently drift from the run they are being compared against.
"""
from __future__ import annotations

import contextvars
import json
import os
import pathlib
import time

# Importing exp012_service installs both patches (Corpus.score_all, pipeline.build_messages) and
# re-exports the app. Nothing here changes either one.
from scratch.exp012_service import app, SYSTEM_ABLATED  # noqa: F401
from policybook.llm import ChatClient, RateLimiter
from policybook import pipeline

assert pipeline.build_messages.__module__ == "scratch.exp012_service", "EXP-012 prompt not installed"

_WAIT = contextvars.ContextVar("limiter_wait", default=0.0)
LOG = pathlib.Path(os.environ["BENCH_LOG"]) if os.environ.get("BENCH_LOG") else None
if LOG:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("")

_acquire = RateLimiter.acquire


async def _timed_acquire(self):
    t0 = time.perf_counter()
    await _acquire(self)
    _WAIT.set(_WAIT.get() + time.perf_counter() - t0)


_call = ChatClient.__call__


async def _timed_call(self, messages):
    _WAIT.set(0.0)
    t0 = time.perf_counter()
    err = None
    try:
        text, usage = await _call(self, messages)
    except Exception as e:                       # recorded, then re-raised unchanged
        err, text, usage = f"{type(e).__name__}: {e}"[:300], "", {}
        raise
    finally:
        total = time.perf_counter() - t0
        wait = _WAIT.get()
        if LOG:
            with LOG.open("a") as f:
                f.write(json.dumps({
                    "model": self.model,
                    # total = the whole client call. wait = time parked in our own rate limiter.
                    # generation = what the provider actually took, once queueing is removed.
                    "total_s": round(total, 3), "limiter_wait_s": round(wait, 3),
                    "generation_s": round(total - wait, 3),
                    "attempts": usage.get("attempts"), "input_tokens": usage.get("input_tokens"),
                    "output_tokens": usage.get("output_tokens"),
                    "reasoning_tokens": usage.get("reasoning_tokens"), "error": err,
                }) + "\n")
    return text, usage


RateLimiter.acquire = _timed_acquire
ChatClient.__call__ = _timed_call
