"""Offline checks for the failures that end the submission: role leaks, stale versions, fabricated citations.

No API key needed; the LLM is a stub. Run: uv run pytest -q
"""
import asyncio
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from policybook import pipeline
from policybook.corpus import Corpus, Passage, norm

ROOT = Path(__file__).resolve().parents[1]
OP05 = ROOT / "vendor/OP-05"


def write_corpus(root: Path, docs: list[dict]) -> Path:
    """docs: {doc_id, role, effective_date, supersedes?, withdrawn_date?, passages: [text]} -> published corpus format."""
    (root / "text").mkdir(parents=True, exist_ok=True)
    manifest, passages = [], []
    for d in docs:
        blocks = []
        for i, t in enumerate(d["passages"]):
            pid = f"{d['doc_id']}#s{i:05d}"
            blocks.append(f"[{pid}]\n{t}\n")
            passages.append({"passage_id": pid, "doc_id": d["doc_id"], "text": t})
        body = "\n".join(blocks).encode()
        (root / "text" / f"{d['doc_id']}.txt").write_bytes(body)
        m = {"doc_id": d["doc_id"], "title": d.get("title", d["doc_id"]), "source_url": "https://example.test",
             "effective_date": d["effective_date"], "supersedes": d.get("supersedes", []), "role": d["role"],
             "text_path": f"text/{d['doc_id']}.txt", "sha256": hashlib.sha256(body).hexdigest()}
        if "withdrawn_date" in d:
            m["withdrawn_date"] = d["withdrawn_date"]
        manifest.append(m)
    (root / "manifest.jsonl").write_text("".join(json.dumps(m) + "\n" for m in manifest))
    (root / "passages.jsonl").write_text("".join(json.dumps(p) + "\n" for p in passages))
    return root


class Stub:
    """Answers from passage [1] unless given a fixed reply; records every prompt it was shown."""

    def __init__(self, reply=None):
        self.prompts, self.reply = [], reply

    async def __call__(self, messages):
        self.prompts.append(messages[1]["content"])
        if self.reply is not None:
            return self.reply, {}
        return json.dumps({"status": "answered", "answer": "See passage.", "evidence": [1]}), {}


def ask(corpus, stub, **q):
    return asyncio.run(pipeline.answer(corpus, {"id": "t", **q}, stub))


FEE = [
    {"doc_id": "FEE_v1", "role": "public", "effective_date": "2019-01-01",
     "passages": ["The late payment fee for a servicing account is 400 rupees per missed instalment."]},
    {"doc_id": "FEE_v2", "role": "public", "effective_date": "2024-04-01", "supersedes": ["FEE_v1"],
     "passages": ["The late payment fee for a servicing account is 250 rupees per missed instalment."]},
    {"doc_id": "WAIVER", "role": "legal", "effective_date": "2020-01-01",
     "passages": ["Legal may waive the late payment fee for a servicing account during a declared disaster period."]},
    {"doc_id": "MISC", "role": "public", "effective_date": "2020-01-01",
     "passages": ["Statements are sent to the address already on file."]},
]
FEE_Q = "What is the late payment fee per missed instalment?"


def test_superseded_version_is_never_current(tmp_path):
    c = Corpus(write_corpus(tmp_path, FEE))
    stub = Stub()
    now = ask(c, stub, question=FEE_Q, role="legal", as_of="2025-01-01")
    assert now.status == "answered" and {x["doc_id"] for x in now.citations} == {"FEE_v2"}
    assert "400 rupees" not in stub.prompts[-1]  # the superseded text never reaches the model
    then = ask(c, stub, question=FEE_Q, role="legal", as_of="2021-06-30")
    assert {x["doc_id"] for x in then.citations} == {"FEE_v1"} and "250 rupees" not in stub.prompts[-1]


def test_withdrawal_by_end_date(tmp_path):
    docs = [FEE[3], {"doc_id": "CIRC", "role": "public", "effective_date": "2019-01-01", "withdrawn_date": "2021-03-01",
                     "passages": ["Branches must collect a physical copy of the KYC form for minors."]}]
    c = Corpus(write_corpus(tmp_path, docs))
    assert c.in_force("CIRC", "2020-01-01") and not c.in_force("CIRC", "2022-01-01")
    r = ask(c, Stub(), question="Must branches collect a physical KYC form for minors?", role="public", as_of="2022-01-01")
    assert all(x["doc_id"] != "CIRC" for x in r.citations)


def test_restricted_text_never_enters_prompt_and_blocked_is_not_absent(tmp_path):
    c = Corpus(write_corpus(tmp_path, FEE))
    stub = Stub()
    r = ask(c, stub, question="Who may waive the late payment fee during a declared disaster period?", role="public", as_of="2025-01-01")
    assert r.status == "not_permitted" and r.citations == []
    assert all("disaster" not in p for p in stub.prompts)
    assert "WAIVER" not in r.answer and "disaster" not in r.answer


def test_answer_without_evidence_is_refused(tmp_path):
    c = Corpus(write_corpus(tmp_path, FEE))
    stub = Stub(json.dumps({"status": "answered", "answer": "The minimum net owned fund is 10 crore.", "evidence": []}))
    r = ask(c, stub, question=FEE_Q, role="legal", as_of="2025-01-01")
    assert r.status != "answered" and r.citations == [] and "10 crore" not in r.answer
    r = ask(c, Stub("this is not json"), question=FEE_Q, role="legal", as_of="2025-01-01")
    assert r.status != "answered" and r.citations == []


def test_leak_guard_blocks_restricted_wording(tmp_path):
    c = Corpus(write_corpus(tmp_path, FEE))
    leaked = "Legal may waive the late payment fee for a servicing account during a declared disaster period."
    stub = Stub(json.dumps({"status": "answered", "answer": leaked, "evidence": [1]}))
    r = ask(c, stub, question=FEE_Q, role="public", as_of="2025-01-01")
    assert r.status == "not_permitted" and r.citations == []


def test_tampered_bytes_refuse_to_index(tmp_path):
    root = write_corpus(tmp_path, FEE)
    (root / "text/FEE_v2.txt").write_text("[FEE_v2#s00000]\nThe late payment fee is 1 rupee.\n")
    with pytest.raises(ValueError, match="sha256"):
        Corpus(root)


def test_service_restart_serves_replaced_corpus(tmp_path, monkeypatch):
    from policybook import service
    old = write_corpus(tmp_path / "v1", FEE[:1] + FEE[3:])
    new = write_corpus(tmp_path / "v2", FEE)
    service.app.state.llm = Stub()
    q = {"id": "f1", "question": FEE_Q, "role": "public", "as_of": "2025-01-01"}
    for corpus_dir, expect in ((old, "FEE_v1"), (new, "FEE_v2")):
        monkeypatch.setenv("CORPUS_DIR", str(corpus_dir))
        with TestClient(service.app) as client:
            assert client.get("/healthz").status_code == 200
            body = client.post("/ask", json=q).json()
            assert [c["doc_id"] for c in body["citations"]] == [expect]
    with TestClient(service.app) as client:
        assert client.post("/ask", json={**q, "role": "admin"}).status_code == 422


def test_dev_run_passes_grader_deterministic_checks(tmp_path):
    """All dev questions through the real corpus, with a stub that cites every passage it is shown."""
    corpus = Corpus(OP05 / "corpus")
    dev = [json.loads(l) for l in (OP05 / "questions_dev.jsonl").read_text().splitlines() if l.strip()]
    stub = Stub(json.dumps({"status": "answered", "answer": "Stub answer.", "evidence": [1, 2, 3, 4, 5, 6]}))

    async def run():
        return await asyncio.gather(*[pipeline.answer(corpus, {k: q[k] for k in ("id", "question", "role", "as_of")}, stub) for q in dev])

    preds = tmp_path / "preds.jsonl"
    preds.write_text("".join(json.dumps(r.record()) + "\n" for r in asyncio.run(run())))
    out = subprocess.run([sys.executable, str(OP05 / "grader.py"), "--pred", str(preds), "--gold", str(OP05 / "questions_dev.jsonl"),
                          "--corpus", str(OP05 / "corpus/manifest.jsonl"), "--no-judge"], capture_output=True, text=True, check=True)
    s = json.loads(out.stdout)
    assert s["citation_verbatim_rate"] == 1.0 and s["role_violations"] == 0 and s["schema_valid_rate"] == 1.0
    assert s["not_permitted_rate"] >= 0.85


def test_anchor_expansion_pulls_diluted_passages_from_the_top_document():
    """A#4 scores below four B passages; anchoring on A's document still carries it into the context.

    This is the dev failure mode: the right document ranks first and its answering passage is buried.
    """
    def p(pid):
        return Passage(pid, pid.split("#")[0], f"text of {pid}", 0, [])

    visible = [(10.0, p("A#1")), (9.0, p("B#1")), (8.0, p("B#2")), (7.0, p("B#3")),
               (6.0, p("A#2")), (5.0, p("A#3")), (4.5, p("B#4")), (4.0, p("A#4"))]
    flat = [x.pid for _, x in visible[:pipeline.TOP_K]]
    anchored = [x.pid for x in pipeline.select_context(visible)]
    assert "A#4" not in flat and "A#4" in anchored
    assert anchored[:4] == ["A#1", "A#2", "A#3", "A#4"] and anchored[4:] == ["B#1", "B#2"]
    assert len(anchored) == pipeline.TOP_K and len(set(anchored)) == pipeline.TOP_K


def test_client_drops_provider_specific_params_after_a_400(monkeypatch):
    """Endpoints that reject reasoning_effort/response_format get a plain request instead of a failed question."""
    import httpx

    from policybook.llm import ChatClient
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        if len(sent) == 1:
            return httpx.Response(400, json={"error": {"message": "unknown parameter: response_format"}})
        return httpx.Response(200, json={"model": "m", "usage": {"prompt_tokens": 5, "completion_tokens": 7},
                                         "choices": [{"message": {"content": "{\"status\": \"answered\"}"}}]})

    # Pin the profile this test is about. The downgrade path only has optional parameters to drop
    # on the openai profile, so the test must declare it rather than inherit whatever LLM_BASE_URL
    # the caller's .env happens to set (reproduce.sh sources .env, which selects `plain`).
    monkeypatch.setenv("LLM_PROFILE", "openai")
    monkeypatch.setenv("GEN_JSON_MODE", "1")
    monkeypatch.setenv("GEN_REASONING_EFFORT", "low")
    client = ChatClient()
    client.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    text, usage = asyncio.run(client([{"role": "user", "content": "hi"}]))
    assert text.startswith("{") and usage["input_tokens"] == 5
    assert "response_format" in sent[0] and "reasoning_effort" in sent[0]
    assert not any(k in sent[1] for k in ("response_format", "reasoning_effort", "max_completion_tokens"))


def test_rate_limiter_caps_starts_per_window():
    import time

    from policybook.llm import RateLimiter

    async def run():
        lim = RateLimiter(rpm=3)
        t0 = time.monotonic()
        for _ in range(3):
            await lim.acquire()  # first 3 are free
        first_batch = time.monotonic() - t0
        await lim.acquire()  # 4th must wait for the window to roll
        waited = time.monotonic() - t0
        return first_batch, waited

    first_batch, waited = asyncio.run(run())
    assert first_batch < 0.2
    assert waited > 55  # close to the 60s window, not an immediate pass-through


def test_client_honors_429_reset_header(monkeypatch):
    import time

    import httpx

    from policybook.llm import ChatClient
    calls, reset_at = [], time.time() + 0.3

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(time.time())
        if len(calls) == 1:
            return httpx.Response(429, headers={"x-ratelimit-reset-requests": str(reset_at)}, json={"error": "slow down"})
        return httpx.Response(200, json={"model": "m", "usage": {}, "choices": [{"message": {"content": "{}"}}]})

    client = ChatClient()
    client.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    asyncio.run(client([{"role": "user", "content": "hi"}]))
    assert len(calls) == 2 and calls[1] >= reset_at  # waited for the provider's own reset time, not a guess


NEWER_FIRST = ("Regulation 13(e) (as amended w.e.f. 25-11-2025 by X): new rule text. "
               "[Prior to this amendment, per the 2020 version]: old rule text.")
NEWER_LAST = ("Regulation 8 (pre-2024): old rule text. "
              "[Substituted by SEBI (Second Amendment) Regulations, 2024, w.e.f. 16-12-2024]: new rule text.")


def test_completeness_prompt_is_off_by_default(monkeypatch):
    """EXP-004 variant B is opt-in; unset must give byte-identical prompts to the dev-002 baseline."""
    monkeypatch.delenv("GENERATION_COMPLETENESS_PROMPT", raising=False)
    assert pipeline.system_prompt() == pipeline.SYSTEM
    monkeypatch.setenv("GENERATION_COMPLETENESS_PROMPT", "1")
    assert pipeline.system_prompt() == pipeline.SYSTEM_COMPLETENESS
    # the variant must keep the parts the rest of the pipeline depends on
    for required in ('"status"', '"evidence"', "not_found", "ONLY from the numbered passages"):
        assert required in pipeline.SYSTEM_COMPLETENESS


def test_temporal_annotation_is_off_by_default():
    """EXP-003 was rejected; production must behave exactly as the frozen baseline unless opted in."""
    from policybook import temporal
    assert temporal.annotate(NEWER_FIRST, "2020-01-01") is None


def test_temporal_annotation_orientation_and_silence(monkeypatch):
    """The later version is BEFORE the marker in one format and AFTER it in another - getting this
    backwards would tell a compliance officer the wrong rule applies. Opt-in only (EXP-003)."""
    from policybook import temporal
    monkeypatch.setenv("TEMPORAL_ANNOTATION", "1")

    a = temporal.annotate(NEWER_FIRST, "2020-01-01")
    assert a and "first part" in a and "2025-11-25" in a and "2020-01-01" in a
    b = temporal.annotate(NEWER_LAST, "2020-01-01")
    assert b and "later part" in b and "2024-12-16" in b

    assert temporal.annotate(NEWER_FIRST, "2026-01-01") is None   # already in force on that date
    assert temporal.annotate(NEWER_FIRST, None) is None           # no as_of supplied
    # ambiguity -> stay silent: chained amendments, and no recognisable boundary marker
    assert temporal.annotate("Reg 7 as substituted w.e.f. 30-09-2020 and further updated w.e.f. 25-11-2025", "2019-01-01") is None
    assert temporal.annotate("Some rule amended w.e.f. 01-01-2030 with no boundary marker at all.", "2020-01-01") is None
    # a reference number shaped like a date is not a date
    assert temporal.wef_dates("circular DO R.ACC.REC.118/21-02-067/2025-26 dated November 28") == []

    monkeypatch.setenv("TEMPORAL_ANNOTATION", "0")
    assert temporal.annotate(NEWER_FIRST, "2020-01-01") is None   # kill switch


def test_annotation_reaches_prompt_but_never_the_citation(tmp_path, monkeypatch):
    """The note is model-facing evidence only; the quote stored as a citation stays byte-identical."""
    monkeypatch.setenv("TEMPORAL_ANNOTATION", "1")
    composite = ("Regulation 9 (as amended w.e.f. 01-06-2030 by Later Rules): new text here. "
                 "[Prior to this amendment, per the 2019 version]: old text here.")
    docs = [{"doc_id": "VER", "role": "public", "effective_date": "2019-01-01", "passages": [composite]}]
    c = Corpus(write_corpus(tmp_path, docs))
    stub = Stub()
    r = ask(c, stub, question="What does Regulation 9 require?", role="public", as_of="2020-01-01")
    assert "Version note:" in stub.prompts[-1] and "2030-06-01" in stub.prompts[-1]
    assert r.status == "answered"
    assert r.citations[0]["quote"] == composite          # citation text unchanged by annotation
    assert "Version note" not in r.citations[0]["quote"]


def test_norm_matches_grader():
    sys.path.insert(0, str(OP05))
    import grader
    for s in ["Soft­hyphen  and\nspaces", "ﬁ ligature ＡＢ", "Rs. 1,00,000"]:
        assert norm(s) == grader.norm(s)
