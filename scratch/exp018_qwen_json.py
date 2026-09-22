"""EXP-018: diagnose Qwen's JSON truncation from EXP-017. Output-format control is the ONLY variable.

Everything else is frozen and inherited, not retyped:
  retrieval  EXP-010 (alpha=0.35, TOP_K=6, ANCHOR_K=4) via scratch.exp013_preflight/exp012_service
  prompt     EXP-012 SYSTEM_ABLATED, imported from scratch.exp012_service
  model      qwen-3.8-27b on Cerebras          temperature 0      max_tokens 2000 (UNCHANGED)
  passages   the same six per question, from the same frozen context map

Three arms, same 15 questions, same messages:
  A  baseline        exactly EXP-017 - SYSTEM_ABLATED verbatim, no response_format
  B  strict prompt   ONLY the final output-format line of SYSTEM_ABLATED is strengthened;
                     all eight content rules are byte-identical to EXP-012
  C  json_schema     SYSTEM_ABLATED verbatim (semantic task untouched) + the provider's native
                     structured-output response_format, confirmed supported by probe

Calls go straight to the provider with the messages the frozen pipeline builds, and the frozen
pipeline.parse() decides parsed/unparsed - so the parse layer under test is production's own.
No second LLM call, no retry-on-malformed, no max_tokens change, no grader change.
"""
from __future__ import annotations

import asyncio, hashlib, json, os, pathlib, time

import httpx

from scratch.exp013_preflight import context_map          # installs frozen EXP-010 retrieval
from scratch.exp012_service import SYSTEM_ABLATED         # frozen EXP-012 prompt
from policybook.corpus import ROLE_RANK
from policybook import pipeline

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "results/raw/exp018-qwen-json-diagnostic"
MODEL, BASE = "qwen-3.8-27b", "https://api.cerebras.ai/v1"
MAX_TOKENS, TEMPERATURE, CONCURRENCY = 2000, 0, 12

# EXP-017's failures, from results/raw/exp017-*/run.responses.jsonl: all 13 unparseable calls plus
# the two remaining over-refusals (REG_167, NUM_107 - both known retrieval-unreachable questions).
SUBSET = [f"indiafinbench_{q}" for q in (
    "CON_036 NUM_009 NUM_114 NUM_132 REG_086 REG_130 REG_134 REG_142 REG_154 REG_173 REG_186 "
    "TMP_008 TMP_013 REG_167 NUM_107").split()]

_last = SYSTEM_ABLATED.rsplit("\n", 1)[1]
assert _last.startswith("Reply with JSON only:"), "prompt shape changed; aborting"
STRICT_LINE = ('Reply with ONE JSON object and nothing else - no analysis before or after it. '
               'Exactly: {"status": "answered" or "not_found", "answer": "...", '
               '"evidence": [integers 1-6]}. Keep "answer" to a few sentences. '
               'Stop after the closing brace.')
SYSTEM_STRICT = SYSTEM_ABLATED.rsplit("\n", 1)[0] + "\n" + STRICT_LINE
assert SYSTEM_ABLATED.rsplit("\n", 1)[0] == SYSTEM_STRICT.rsplit("\n", 1)[0], "content rules drifted"

SCHEMA = {"type": "object", "properties": {
    "status": {"type": "string", "enum": ["answered", "not_found"]},
    "answer": {"type": "string"},
    "evidence": {"type": "array", "items": {"type": "integer"}}},
    "required": ["status", "answer", "evidence"], "additionalProperties": False}

ARMS = {
    "A_baseline":     {"system": SYSTEM_ABLATED, "extra": {}},
    "B_strict_prompt": {"system": SYSTEM_STRICT,  "extra": {}},
    "C_json_schema":  {"system": SYSTEM_ABLATED, "extra": {"response_format": {
        "type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": SCHEMA}}}},
}


def build(corpus, row):
    rank = ROLE_RANK[row["role"]]
    scored = corpus.score_all(row["question"])
    visible = [(s, p) for s, p in scored if p.role_rank <= rank and corpus.in_force(p.doc_id, row.get("as_of"))]
    ctx = pipeline.select_context(visible)
    msgs = pipeline.build_messages(row["question"], ctx, corpus, row.get("as_of"))
    return msgs, ctx


async def one(client, sem, arm, row, msgs, ctx):
    system = ARMS[arm]["system"]
    body = {"model": MODEL, "messages": [{"role": "system", "content": system}, msgs[1]],
            "max_tokens": MAX_TOKENS, "temperature": TEMPERATURE, **ARMS[arm]["extra"]}
    async with sem:
        t0 = time.perf_counter()
        codes, attempts, text, usage, err = [], 0, "", {}, None
        for attempt in range(6):                      # frozen harness retry shape; 429 only
            attempts += 1
            try:
                r = await client.post(f"{BASE}/chat/completions", json=body)
                codes.append(r.status_code)
                if r.status_code == 429:
                    await asyncio.sleep(1.0 * 2 ** attempt); continue
                r.raise_for_status()
                d = r.json()
                text = d["choices"][0]["message"].get("content") or ""
                usage = d.get("usage") or {}
                break
            except Exception as e:
                err = f"{type(e).__name__}: {e}"[:200]
                if attempt == 5: break
                await asyncio.sleep(1.0 * 2 ** attempt)
        lat = time.perf_counter() - t0
    parsed = pipeline.parse(text)                      # production's own parser
    out_tok = usage.get("completion_tokens")
    ev = parsed["evidence"] if parsed else []
    return {"id": row["id"], "arm": arm, "expected_status": row.get("expected_status"),
            "parsed": parsed is not None, "status": (parsed or {}).get("status"),
            "evidence": ev, "evidence_out_of_range": [e for e in ev if not 1 <= e <= len(ctx)],
            "n_citations": len([e for e in ev if 1 <= e <= len(ctx)]),
            "answer_chars": len((parsed or {}).get("answer", "")),
            "input_tokens": usage.get("prompt_tokens"), "output_tokens": out_tok,
            "hit_ceiling": out_tok == MAX_TOKENS if out_tok is not None else None,
            "latency_s": round(lat, 3), "http_codes": codes, "attempts": attempts,
            "n_429": sum(1 for c in codes if c == 429),
            "n_5xx": sum(1 for c in codes if c >= 500), "error": err,
            "raw_tail": text[-160:] if text else ""}


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    corpus, cmap = context_map()
    h = hashlib.sha256(json.dumps(cmap, sort_keys=True).encode()).hexdigest()[:24]
    assert h == "58b6244f379fbb58a4fa2af9", f"retrieval drifted: {h}"
    rows = {json.loads(l)["id"]: json.loads(l) for l in open(ROOT / "vendor/OP-05/questions_dev.jsonl")}
    built = {q: build(corpus, rows[q]) for q in SUBSET}
    print(f"context hash {h} OK | subset {len(SUBSET)} questions | arms {list(ARMS)}")
    for a, v in ARMS.items():
        print(f"  {a:16} system_chars={len(v['system']):5} sha={hashlib.sha256(v['system'].encode()).hexdigest()[:12]} "
              f"response_format={'yes' if v['extra'] else 'no'}")
    results = []
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + os.environ["CEREBRAS_API_KEY"]},
                                 timeout=httpx.Timeout(120.0, connect=10.0)) as client:
        sem = asyncio.Semaphore(CONCURRENCY)
        for arm in ARMS:
            t0 = time.perf_counter()
            res = await asyncio.gather(*[one(client, sem, arm, rows[q], *built[q]) for q in SUBSET])
            results += res
            print(f"  {arm:16} done in {time.perf_counter()-t0:5.1f}s  parsed "
                  f"{sum(r['parsed'] for r in res)}/{len(res)}")
    (OUT / "calls.jsonl").write_text("".join(json.dumps(r) + "\n" for r in results))
    (OUT / "config.json").write_text(json.dumps({
        "experiment": "EXP-018 qwen JSON-truncation diagnostic", "model": MODEL, "provider": "cerebras",
        "base_url": BASE, "max_tokens": MAX_TOKENS, "temperature": TEMPERATURE,
        "concurrency": CONCURRENCY, "context_hash": h, "subset": SUBSET,
        "subset_basis": "all 13 EXP-017 unparseable calls + the 2 remaining over-refusals (REG_167, NUM_107)",
        "arms": {a: {"system_sha256_16": hashlib.sha256(v["system"].encode()).hexdigest()[:16],
                     "system_chars": len(v["system"]), "response_format": bool(v["extra"])}
                 for a, v in ARMS.items()},
        "frozen": "retrieval EXP-010 and the EXP-012 content rules are byte-identical across arms; "
                  "only the final output-format line (B) or the provider response_format (C) differ",
        "structured_output_support": "probed: json_object and json_schema both accepted (HTTP 200)",
        "question_set": "15 of questions_dev.jsonl - DIAGNOSTIC SUBSET, not a qualification run",
    }, indent=2) + "\n")
    print(f"\nwrote {OUT}/calls.jsonl and config.json")


if __name__ == "__main__":
    asyncio.run(main())
