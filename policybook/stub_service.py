"""The real service with a canned model, for offline plumbing checks. No API key, no network.

    uvicorn policybook.stub_service:app

Used to verify the smoke gate and the runner without spending API budget. The stub answers every
question from passage [1], which is exactly the behaviour the gate must catch on an out-of-corpus
question, so a stub run is expected to FAIL the gate.
"""
import json

from .service import app

TOKENS = {"model": "stub", "input_tokens": 900, "output_tokens": 120, "reasoning_tokens": 0, "attempts": 1}


async def stub(messages: list[dict]) -> tuple[str, dict]:
    return json.dumps({"status": "answered", "answer": "Stub answer drawn from passage 1.", "evidence": [1]}), TOKENS


app.state.llm = stub
