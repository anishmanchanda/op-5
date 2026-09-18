"""POST /ask and GET /healthz, per references/OP-05/freshness_contract.md.

The index is rebuilt from CORPUS_DIR bytes on every start and nothing is persisted, so a restart
after the corpus directory is replaced cannot answer from removed source bytes.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import pipeline
from .corpus import Corpus
from .llm import ChatClient, UpstreamError

log = logging.getLogger("policybook")
logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(message)s")
DEFAULT_CORPUS = Path(__file__).resolve().parents[1] / "vendor/OP-05/corpus"
state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    corpus_dir = os.environ.get("CORPUS_DIR", str(DEFAULT_CORPUS))
    t0 = time.perf_counter()
    state["corpus"] = Corpus(corpus_dir)
    index_s = time.perf_counter() - t0
    state["index"] = {"corpus_dir": corpus_dir, "documents": len(state["corpus"].docs),
                      "passages": len(state["corpus"].passages), "index_seconds": round(index_s, 3),
                      "index_api_cost_usd": 0.0}
    log.info(json.dumps({"event": "index_ready", **state["index"]}))
    state["llm"] = getattr(app.state, "llm", None) or ChatClient()
    yield
    if isinstance(state["llm"], ChatClient):
        await state["llm"].aclose()
    state.clear()


app = FastAPI(title="Ask the Policy Book", lifespan=lifespan)


class Ask(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    question: str = Field(min_length=1, max_length=4000)
    role: Literal["public", "ops", "legal"]
    as_of: date | None = None


@app.get("/healthz")
async def healthz():
    if "corpus" not in state:
        return JSONResponse({"ready": False}, status_code=503)
    return {"ready": True, **state["index"]}


@app.post("/ask")
async def ask(body: Ask):
    t0 = time.perf_counter()
    q = {"id": body.id, "question": body.question, "role": body.role,
         "as_of": body.as_of.isoformat() if body.as_of else None}
    try:
        res = await pipeline.answer(state["corpus"], q, state["llm"])
    except UpstreamError as e:
        # Not a refusal: saying "not in the book" because the model provider was down would be a lie.
        log.info(json.dumps({"event": "ask_error", "id": body.id, "error": str(e)[:300]}))
        return JSONResponse({"id": body.id, "error": "upstream_unavailable"}, status_code=503)
    ms = round((time.perf_counter() - t0) * 1000, 1)
    log.info(json.dumps({"event": "ask", "id": body.id, "role": body.role, "as_of": q["as_of"], "status": res.status,
                         "route": res.route, "cited": [c["section"] for c in res.citations], "latency_ms": ms, **res.diag,
                         **{k: v for k, v in res.usage.items() if k != "model"}}))
    return {**res.record(), "meta": {"route": res.route, "usage": res.usage, "diag": res.diag, "latency_ms": ms}}
