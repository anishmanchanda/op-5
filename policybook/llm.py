"""OpenAI-compatible chat-completions client with bounded retries. Configured entirely by environment."""
from __future__ import annotations

import asyncio
import os
import time
from collections import deque

import httpx


class UpstreamError(RuntimeError):
    pass


class RateLimiter:
    """Sliding-window cap: at most `rpm` calls start in any trailing 60s. 0 = unlimited (default).

    Some accounts cap specific models well below the account's own listed tier (observed: 60 req/min
    on one model, no header at all on two others on the same paid key) - so this is per-ChatClient,
    set from GEN_RATE_LIMIT_RPM, never assumed from the account or hardcoded to one model.
    """

    def __init__(self, rpm: int) -> None:
        self.rpm = rpm
        self._starts: deque[float] = deque()
        self._lock = asyncio.Lock()

    def _drop_stale(self, now: float) -> None:
        while self._starts and now - self._starts[0] > 60:
            self._starts.popleft()

    async def acquire(self) -> None:
        if self.rpm <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            self._drop_stale(now)
            if len(self._starts) >= self.rpm:
                await asyncio.sleep(60 - (now - self._starts[0]) + 0.05)
                self._drop_stale(time.monotonic())
            self._starts.append(time.monotonic())


class ChatClient:
    def __init__(self) -> None:
        self.limiter = RateLimiter(int(os.environ.get("GEN_RATE_LIMIT_RPM", "0")))
        self.base_url = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.model = os.environ.get("GEN_MODEL", "gpt-5-mini-2025-08-07")
        # Sent on both profiles when set. Cerebras accepts it for qwen-3.8-27b and it is the
        # control for hidden reasoning: without it the model can spend the whole completion
        # budget thinking and emit no parseable JSON (EXP-018/019). Empty = do not send.
        self.effort = os.environ.get("GEN_REASONING_EFFORT", "")
        self.max_tokens = int(os.environ.get("GEN_MAX_TOKENS", "2000"))
        # The request shape is declared, not discovered. LLM_PROFILE=openai sends the OpenAI-only
        # parameters; plain sends the lowest common denominator of the chat-completions API.
        self.profile = os.environ.get("LLM_PROFILE") or ("openai" if "api.openai.com" in self.base_url else "plain")
        if self.profile not in ("openai", "plain"):
            raise ValueError(f"LLM_PROFILE must be openai or plain, got {self.profile!r}")
        self.json_mode = os.environ.get("GEN_JSON_MODE", "1" if self.profile == "openai" else "0") == "1"
        headers = {"Authorization": f"Bearer {os.environ.get('LLM_API_KEY', '')}"}
        self.http = httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(60.0, connect=10.0),
                                      limits=httpx.Limits(max_connections=32))

    # Safety net only; the profile above is the intended shape. A 400 naming one of these drops the
    # optional parameters once and retries, so one unexpected endpoint does not fail every question.
    OPTIONAL = ("reasoning_effort", "response_format", "max_completion_tokens", "temperature")

    def _body(self, messages: list[dict]) -> dict:
        if self.profile == "openai":
            body = {"model": self.model, "messages": messages, "max_completion_tokens": self.max_tokens}
            if self.effort:
                body["reasoning_effort"] = self.effort
        else:
            body = {"model": self.model, "messages": messages, "max_tokens": self.max_tokens, "temperature": 0}
            if self.effort:
                body["reasoning_effort"] = self.effort
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        return body

    async def __call__(self, messages: list[dict]) -> tuple[str, dict]:
        body = self._body(messages)
        last, downgraded = None, False
        max_attempts = 6 if self.limiter.rpm > 0 else 3  # 429 is expected/recoverable under a known limit
        for attempt in range(max_attempts):
            await self.limiter.acquire()
            try:
                r = await self.http.post(f"{self.base_url}/chat/completions", json=body)
                if r.status_code == 429:
                    last, wait = "HTTP 429", None
                    reset = r.headers.get("x-ratelimit-reset-requests")
                    if reset:
                        try:
                            wait = max(0.0, float(reset) - time.time()) + 0.5
                        except ValueError:
                            pass
                    await asyncio.sleep(min(wait, 65.0) if wait is not None else 1.0 * 2 ** attempt)
                    continue  # provider told us exactly how long to wait; do not also apply backoff below
                if r.status_code >= 500:
                    last = f"HTTP {r.status_code}"
                elif r.status_code >= 400:
                    if not downgraded and any(k in r.text for k in self.OPTIONAL):
                        downgraded = True
                        body = {"model": self.model, "messages": messages, "max_tokens": self.max_tokens}
                        continue  # plainest request this endpoint will accept; same attempt budget
                    raise UpstreamError(f"HTTP {r.status_code}: {r.text[:300]}")  # will not improve on retry
                else:
                    data = r.json()
                    u = data.get("usage") or {}
                    usage = {"model": data.get("model", self.model),
                             "input_tokens": u.get("prompt_tokens", 0),
                             "output_tokens": u.get("completion_tokens", 0),
                             "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0),
                             "attempts": attempt + 1}
                    return (data["choices"][0]["message"].get("content") or ""), usage
            except (httpx.TransportError, ValueError, KeyError, IndexError) as e:
                last = f"{type(e).__name__}: {e}"
            await asyncio.sleep(1.0 * 2 ** attempt)
        raise UpstreamError(f"upstream failed after {max_attempts} attempts: {last}")

    async def aclose(self) -> None:
        await self.http.aclose()
