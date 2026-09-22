"""EXP-019 full validation: qwen-3.8-27b on Cerebras with reasoning_effort="low".

The ONLY change versus EXP-017 is the reasoning_effort request parameter. No json_schema.
Retrieval (EXP-010) and prompt (EXP-012, byte-identical) are inherited from scratch.exp012_service.

policybook/llm.py sends reasoning_effort only on the `openai` profile, so Cerebras (`plain`) never
receives it. This patches ChatClient._body in-process to add it. policybook/ is NOT modified.

llm.py:98 silently drops optional params (reasoning_effort among them) after a 400, which would turn
this into an EXP-017 rerun without saying so - every call records whether the flag was actually sent.
"""
from __future__ import annotations

import contextvars, json, os, pathlib, time

import httpx

from scratch.exp012_service import app  # noqa: F401   frozen retrieval + prompt
from policybook.llm import ChatClient, RateLimiter
from policybook import pipeline

EFFORT = os.environ.get("EXP019_EFFORT", "low")
assert os.environ.get("GEN_MODEL") == "qwen-3.8-27b", "EXP-019 fixes the model"
assert pipeline.build_messages.__module__ == "scratch.exp012_service", "EXP-012 prompt not installed"
assert (pipeline.TOP_K, pipeline.ANCHOR_K) == (6, 4), "frozen retrieval changed"
assert os.environ.get("GEN_JSON_MODE", "0") != "1", "json_schema/json_object must be OFF for EXP-019"

_WAIT = contextvars.ContextVar("w", default=0.0)
_ATT = contextvars.ContextVar("a", default=None)
_SENT = contextvars.ContextVar("s", default=None)
LOG = pathlib.Path(os.environ["BENCH_LOG"]); LOG.parent.mkdir(parents=True, exist_ok=True); LOG.write_text("")

_body, _acquire, _call, _post = ChatClient._body, RateLimiter.acquire, ChatClient.__call__, httpx.AsyncClient.post


def _effort_body(self, messages):
    b = _body(self, messages)
    b["reasoning_effort"] = EFFORT
    assert "response_format" not in b, "json mode leaked into EXP-019"
    return b


async def _timed_acquire(self):
    t0 = time.perf_counter(); await _acquire(self); _WAIT.set(_WAIT.get() + time.perf_counter() - t0)


async def _timed_post(self, url, **kw):
    s = _SENT.get()
    if s is not None:
        s.append("reasoning_effort" in (kw.get("json") or {}))
    t0 = time.perf_counter()
    try:
        r = await _post(self, url, **kw); status = r.status_code; return r
    except Exception as e:
        status = type(e).__name__; raise
    finally:
        rec = _ATT.get()
        if rec is not None:
            rec.append((status, round(time.perf_counter() - t0, 3)))


async def _timed_call(self, messages):
    _WAIT.set(0.0); _ATT.set([]); _SENT.set([])
    t0 = time.perf_counter(); err, usage = None, {}
    try:
        text, usage = await _call(self, messages); return text, usage
    except Exception as e:
        err = f"{type(e).__name__}: {e}"[:200]; raise
    finally:
        total, wait = time.perf_counter() - t0, _WAIT.get()
        att, sent = _ATT.get() or [], _SENT.get() or []
        out = usage.get("output_tokens"); rt = usage.get("reasoning_tokens")
        LOG.open("a").write(json.dumps({
            "model": self.model, "rpm": self.limiter.rpm, "reasoning_effort": EFFORT,
            "effort_sent_per_attempt": sent, "effort_downgraded": any(not x for x in sent),
            "total_s": round(total, 3), "limiter_wait_s": round(wait, 3),
            "generation_s": round(total - wait, 3), "http_s": round(sum(d for _, d in att), 3),
            "attempts": len(att), "statuses": [s for s, _ in att],
            "n_429": sum(1 for s, _ in att if s == 429),
            "n_5xx": sum(1 for s, _ in att if isinstance(s, int) and s >= 500),
            "n_4xx": sum(1 for s, _ in att if isinstance(s, int) and 400 <= s < 500 and s != 429),
            "input_tokens": usage.get("input_tokens"), "output_tokens": out,
            "reasoning_tokens": rt,
            "visible_tokens": (out - rt) if (out is not None and rt is not None) else None,
            "hit_ceiling": out == int(os.environ.get("GEN_MAX_TOKENS", "2000")) if out is not None else None,
            "error": err}) + "\n")


ChatClient._body = _effort_body
RateLimiter.acquire = _timed_acquire
ChatClient.__call__ = _timed_call
httpx.AsyncClient.post = _timed_post
