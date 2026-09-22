"""EXP-018-C full validation: qwen-3.8-27b on Cerebras with NATIVE json_schema structured output.

The ONLY change versus EXP-017 is the provider's structured-output parameter. The semantic prompt is
the frozen EXP-012 SYSTEM_ABLATED, byte-identical, imported (not retyped) - the schema is supplied
through the API, never injected into the prompt text.

Patched in this process only (policybook/ untouched):
    Corpus.score_all / pipeline.build_messages  <- inherited from scratch.exp012_service (EXP-010 + EXP-012)
    ChatClient._body                            <- adds response_format json_schema
    RateLimiter.acquire / ChatClient.__call__ / AsyncClient.post  <- measurement only

The schema mirrors exactly what policybook.pipeline.parse() requires: status in {answered,not_found},
answer string, evidence array of integers.

llm.py:98 silently drops optional params (including response_format) after a 400. That would turn
this into an EXP-017 rerun without saying so, so every call records whether the schema was actually
sent.
"""
from __future__ import annotations

import contextvars, json, os, pathlib, time

import httpx

from scratch.exp012_service import app  # noqa: F401   installs frozen retrieval + prompt
from policybook.llm import ChatClient, RateLimiter
from policybook import pipeline

assert os.environ.get("GEN_MODEL") == "qwen-3.8-27b", "EXP-018-C fixes the model"
assert pipeline.build_messages.__module__ == "scratch.exp012_service", "EXP-012 prompt not installed"
assert (pipeline.TOP_K, pipeline.ANCHOR_K) == (6, 4), "frozen retrieval changed"

SCHEMA = {"type": "object", "properties": {
    "status": {"type": "string", "enum": ["answered", "not_found"]},
    "answer": {"type": "string"},
    "evidence": {"type": "array", "items": {"type": "integer"}}},
    "required": ["status", "answer", "evidence"], "additionalProperties": False}
RESPONSE_FORMAT = {"type": "json_schema",
                   "json_schema": {"name": "answer", "strict": True, "schema": SCHEMA}}

_WAIT = contextvars.ContextVar("limiter_wait", default=0.0)
_ATT = contextvars.ContextVar("attempts", default=None)
_SCHEMA_SENT = contextvars.ContextVar("schema_sent", default=None)
LOG = pathlib.Path(os.environ["BENCH_LOG"])
LOG.parent.mkdir(parents=True, exist_ok=True)
LOG.write_text("")

_body, _acquire, _call, _post = ChatClient._body, RateLimiter.acquire, ChatClient.__call__, httpx.AsyncClient.post


def _schema_body(self, messages):
    b = _body(self, messages)
    b["response_format"] = RESPONSE_FORMAT
    return b


async def _timed_acquire(self):
    t0 = time.perf_counter()
    await _acquire(self)
    _WAIT.set(_WAIT.get() + time.perf_counter() - t0)


async def _timed_post(self, url, **kw):
    # Records whether THIS attempt still carried the schema; a downgrade after a 400 would drop it.
    sent = "response_format" in (kw.get("json") or {})
    s = _SCHEMA_SENT.get()
    if s is not None:
        s.append(sent)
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
    _WAIT.set(0.0); _ATT.set([]); _SCHEMA_SENT.set([])
    t0 = time.perf_counter()
    err, usage = None, {}
    try:
        text, usage = await _call(self, messages)
        return text, usage
    except Exception as e:
        err = f"{type(e).__name__}: {e}"[:200]
        raise
    finally:
        total, wait = time.perf_counter() - t0, _WAIT.get()
        att, sent = _ATT.get() or [], _SCHEMA_SENT.get() or []
        out = usage.get("output_tokens"); rt = usage.get("reasoning_tokens")
        LOG.open("a").write(json.dumps({
            "model": self.model, "rpm": self.limiter.rpm,
            "total_s": round(total, 3), "limiter_wait_s": round(wait, 3),
            "generation_s": round(total - wait, 3), "http_s": round(sum(d for _, d in att), 3),
            "attempts": len(att), "statuses": [s for s, _ in att],
            "n_429": sum(1 for s, _ in att if s == 429),
            "n_5xx": sum(1 for s, _ in att if isinstance(s, int) and s >= 500),
            "n_4xx": sum(1 for s, _ in att if isinstance(s, int) and 400 <= s < 500 and s != 429),
            "schema_sent_per_attempt": sent, "schema_downgraded": any(not x for x in sent),
            "input_tokens": usage.get("input_tokens"), "output_tokens": out,
            "reasoning_tokens": rt,
            "visible_tokens": (out - rt) if (out is not None and rt is not None) else None,
            "hit_ceiling": out == int(os.environ.get("GEN_MAX_TOKENS", "2000")) if out is not None else None,
            "error": err,
        }) + "\n")


ChatClient._body = _schema_body
RateLimiter.acquire = _timed_acquire
ChatClient.__call__ = _timed_call
httpx.AsyncClient.post = _timed_post
