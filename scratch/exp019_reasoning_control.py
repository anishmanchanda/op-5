"""EXP-019: does a supported reasoning-control parameter reduce Qwen's hidden reasoning consumption?

Diagnostic only - 15 questions, no grading, no full evaluation, no promotion.

Frozen and inherited (not retyped): EXP-010 retrieval (alpha=0.35, TOP_K=6, ANCHOR_K=4, ctx
58b6244f379fbb58a4fa2af9) and the EXP-012 SYSTEM_ABLATED prompt, both via scratch.exp012_service.
max_tokens=2000, temperature=0, concurrency 12, model qwen-3.8-27b on Cerebras. NO json_schema.

Arms differ ONLY by the reasoning_effort request parameter:
  A_baseline   nothing sent            <- exactly EXP-017's request shape
  B_none       reasoning_effort=none   <- lowest supported setting
  C_low        reasoning_effort=low    <- next-lowest supported setting

Parameter support was established by probe, not assumed: reasoning_effort is accepted (HTTP 200) and
demonstrably changes reasoning_tokens; chat_template_kwargs and enable_thinking are rejected (400).
Note policybook/llm.py sends reasoning_effort only on the `openai` profile, so Cerebras (`plain`)
has never received it - this diagnostic adds it in-process only. policybook/ is NOT modified.
"""
from __future__ import annotations

import asyncio, hashlib, json, os, pathlib, time

import httpx

from scratch.exp013_preflight import context_map
from scratch.exp012_service import SYSTEM_ABLATED
from policybook.corpus import ROLE_RANK
from policybook import pipeline

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "results/raw/exp019-qwen-reasoning-control"
MODEL, BASE, MAX_TOKENS, TEMP, CONC = "qwen-3.8-27b", "https://api.cerebras.ai/v1", 2000, 0, 12

SUBSET = [f"indiafinbench_{q}" for q in (
    "CON_036 NUM_009 NUM_114 NUM_132 REG_086 REG_130 REG_134 REG_142 REG_154 REG_173 REG_186 "
    "TMP_008 TMP_013 REG_167 NUM_107").split()]

ARMS = {"A_baseline": {}, "B_effort_none": {"reasoning_effort": "none"},
        "C_effort_low": {"reasoning_effort": "low"}}


def build(corpus, row):
    rank = ROLE_RANK[row["role"]]
    scored = corpus.score_all(row["question"])
    vis = [(s, p) for s, p in scored if p.role_rank <= rank and corpus.in_force(p.doc_id, row.get("as_of"))]
    ctx = pipeline.select_context(vis)
    return pipeline.build_messages(row["question"], ctx, corpus, row.get("as_of")), ctx


async def one(client, sem, arm, row, msgs, ctx):
    body = {"model": MODEL, "messages": msgs, "max_tokens": MAX_TOKENS, "temperature": TEMP}
    body.update(ARMS[arm])
    async with sem:
        t0 = time.perf_counter(); codes, text, u, err = [], "", {}, None
        for attempt in range(6):
            try:
                r = await client.post(f"{BASE}/chat/completions", json=body)
                codes.append(r.status_code)
                if r.status_code == 429:
                    await asyncio.sleep(1.0 * 2 ** attempt); continue
                r.raise_for_status()
                d = r.json(); text = d["choices"][0]["message"].get("content") or ""; u = d.get("usage") or {}
                break
            except Exception as e:
                err = f"{type(e).__name__}: {e}"[:200]
                if attempt == 5: break
                await asyncio.sleep(1.0 * 2 ** attempt)
        lat = time.perf_counter() - t0
    parsed = pipeline.parse(text)
    ct = u.get("completion_tokens"); rt = (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
    ev = parsed["evidence"] if parsed else []
    return {"id": row["id"], "arm": arm, "request_params": dict(ARMS[arm]),
            "expected_status": row.get("expected_status"),
            "parsed": parsed is not None, "status": (parsed or {}).get("status"),
            "evidence": ev, "evidence_out_of_range": [e for e in ev if not 1 <= e <= len(ctx)],
            "n_citations": len([e for e in ev if 1 <= e <= len(ctx)]),
            "answer_chars": len((parsed or {}).get("answer", "")),
            "input_tokens": u.get("prompt_tokens"), "output_tokens": ct,
            "reasoning_tokens": rt, "visible_tokens": (ct - rt) if ct is not None else None,
            "hit_ceiling": ct == MAX_TOKENS if ct is not None else None,
            "latency_s": round(lat, 3), "http_codes": codes,
            "n_429": sum(1 for c in codes if c == 429), "n_5xx": sum(1 for c in codes if c >= 500),
            "attempts": len(codes), "error": err, "raw_tail": text[-120:]}


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    corpus, cmap = context_map()
    h = hashlib.sha256(json.dumps(cmap, sort_keys=True).encode()).hexdigest()[:24]
    assert h == "58b6244f379fbb58a4fa2af9", f"retrieval drifted: {h}"
    rows = {json.loads(l)["id"]: json.loads(l) for l in open(ROOT / "vendor/OP-05/questions_dev.jsonl")}
    built = {q: build(corpus, rows[q]) for q in SUBSET}
    print(f"ctx {h} OK | prompt sha {hashlib.sha256(SYSTEM_ABLATED.encode()).hexdigest()[:16]} | "
          f"{len(SUBSET)} questions | arms {list(ARMS)}")
    res = []
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + os.environ["CEREBRAS_API_KEY"]},
                                 timeout=httpx.Timeout(120.0, connect=10.0)) as c:
        sem = asyncio.Semaphore(CONC)
        for arm in ARMS:
            t0 = time.perf_counter()
            r = await asyncio.gather(*[one(c, sem, arm, rows[q], *built[q]) for q in SUBSET])
            res += r
            print(f"  {arm:16} {time.perf_counter()-t0:5.1f}s  parsed {sum(x['parsed'] for x in r)}/{len(r)}")
    (OUT / "calls.jsonl").write_text("".join(json.dumps(x) + "\n" for x in res))
    (OUT / "config.json").write_text(json.dumps({
        "experiment": "EXP-019 reasoning-control diagnostic", "model": MODEL, "provider": "cerebras",
        "base_url": BASE, "max_tokens": MAX_TOKENS, "temperature": TEMP, "concurrency": CONC,
        "context_hash": h, "prompt_sha256_16": hashlib.sha256(SYSTEM_ABLATED.encode()).hexdigest()[:16],
        "json_schema_used": False, "subset": SUBSET, "arms": {k: v for k, v in ARMS.items()},
        "parameter_support_probe": {
            "reasoning_effort": "ACCEPTED (HTTP 200) and effective: none->0 reasoning tokens, "
                                "low->848, medium->842, control->2000 on a reasoning-heavy probe",
            "chat_template_kwargs.enable_thinking": "REJECTED HTTP 400 'property unsupported'",
            "enable_thinking": "REJECTED HTTP 400 'property unsupported'",
            "max_completion_tokens": "accepted (alias); not a reasoning control"},
        "note": "diagnostic only - not graded, not a qualification run, nothing promoted",
    }, indent=2) + "\n")
    print(f"\nwrote {OUT}/calls.jsonl")


if __name__ == "__main__":
    asyncio.run(main())
