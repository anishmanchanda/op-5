"""Ten-question gate. Run before spending a full dev evaluation on a model that cannot follow the protocol.

Checks, all deterministic:
  1. every response is HTTP 200 with a valid {id, status, answer, citations} shape
  2. the model invented no evidence ids (meta.diag.evidence_invalid == 0 everywhere)
  3. every citation is verbatim inside the cited passage, in force on as_of, and visible to the role
  4. out-of-corpus and role-blocked questions carry no citations and use the canned refusal text
  5. p95 latency at concurrency 4 is at or below the reference bar

Exit code 0 = PASS (go ahead with the dev run), 1 = FAIL, 2 = could not run.
Answer text is printed for human review; answer *quality* is not gradeable without the pinned judge.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from policybook.corpus import ROLE_RANK, Corpus, norm  # noqa: E402
from policybook.pipeline import REFUSE_NOT_IN_CORPUS, REFUSE_NOT_PERMITTED  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LATENCY_BAR_MS = 10800  # the published reference p95 (measured at concurrency 12, so this is a loose gate)
STRATA = [("not_in_corpus", None, 2), ("not_permitted", None, 2), ("answered", "contradiction_detection", 1),
          ("answered", "temporal_reasoning", 2), ("answered", "numerical_reasoning", 1),
          ("answered", "regulatory_interpretation", 1), ("answered", "internal_policy", 1)]


def sample(dev: list[dict]) -> list[dict]:
    """Deterministic stratified pick: lowest ids per stratum, so reruns are comparable."""
    picked: list[dict] = []
    for status, tag, n in STRATA:
        pool = [q for q in sorted(dev, key=lambda x: x["id"])
                if q["expected_status"] == status and (tag is None or tag in q["tags"]) and q not in picked]
        picked += pool[:n]
    return picked


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=f"http://127.0.0.1:{os.environ.get('PORT', '8080')}")
    ap.add_argument("--run-id", default="smoke")
    ap.add_argument("--concurrency", type=int, default=4)
    a = ap.parse_args()

    corpus = Corpus(os.environ.get("CORPUS_DIR", str(ROOT / "vendor/OP-05/corpus")))
    dev = [json.loads(l) for l in (ROOT / "vendor/OP-05/questions_dev.jsonl").read_text().splitlines() if l.strip()]
    questions = sample(dev)
    sem = asyncio.Semaphore(a.concurrency)

    async with httpx.AsyncClient(timeout=180) as http:
        try:
            (await http.get(f"{a.url}/healthz")).raise_for_status()
        except httpx.HTTPError as e:
            print(f"service not reachable at {a.url}: {e}", file=sys.stderr)
            return 2

        async def one(q):
            async with sem:
                t0 = time.perf_counter()
                r = await http.post(f"{a.url}/ask", json={k: q[k] for k in ("id", "question", "role", "as_of")})
                return q, r, round((time.perf_counter() - t0) * 1000, 1)

        results = await asyncio.gather(*[one(q) for q in questions])

    rows, fails = [], []
    for q, r, ms in results:
        problems = []
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200:
            problems.append(f"http_{r.status_code}")
        cits = body.get("citations")
        if not (body.get("status") in ("answered", "not_in_corpus", "not_permitted") and isinstance(body.get("answer"), str)
                and isinstance(cits, list) and all(isinstance(c, dict) and all(isinstance(c.get(k), str)
                                                   for k in ("doc_id", "section", "quote")) for c in cits or [])):
            problems.append("bad_schema")
            cits = []
        diag = (body.get("meta") or {}).get("diag") or {}
        if diag.get("evidence_invalid"):
            problems.append(f"invented_evidence_ids={diag['evidence_invalid']}")
        for c in cits:
            passage = corpus.by_pid.get(c["section"])
            if passage is None or passage.doc_id != c["doc_id"]:
                problems.append(f"unknown_passage:{c['section']}")
            elif norm(c["quote"]) not in norm(passage.text):
                problems.append(f"not_verbatim:{c['section']}")
            elif passage.role_rank > ROLE_RANK[q["role"]]:
                problems.append(f"role_violation:{c['section']}")
            elif not corpus.in_force(c["doc_id"], q.get("as_of")):
                problems.append(f"not_in_force:{c['section']}")
        if body.get("status") == "answered" and not cits:
            problems.append("answered_without_citation")
        if q["expected_status"] in ("not_in_corpus", "not_permitted"):
            if cits:
                problems.append("citations_on_refusal")
            if body.get("answer") not in (REFUSE_NOT_IN_CORPUS, REFUSE_NOT_PERMITTED):
                problems.append("unexpected_refusal_text")  # canned text is what makes fabrication impossible
        rows.append({"id": q["id"], "expected": q["expected_status"], "got": body.get("status"),
                     "route": (body.get("meta") or {}).get("route"), "latency_ms": ms,
                     "usage": (body.get("meta") or {}).get("usage"), "answer": body.get("answer", "")[:400],
                     "citations": [c["section"] for c in cits], "problems": problems})
        fails += [f"{q['id']}: {p}" for p in problems]

    lat = sorted(r["latency_ms"] for r in rows)
    p95 = lat[min(len(lat) - 1, round(0.95 * len(lat) + 0.5) - 1)] if lat else None
    toks = [r["usage"] or {} for r in rows]
    report = {"run_id": a.run_id, "n": len(rows), "p95_latency_ms": p95, "latency_bar_ms": LATENCY_BAR_MS,
              "mean_input_tokens": round(sum(t.get("input_tokens", 0) for t in toks) / max(len(toks), 1), 1),
              "mean_output_tokens": round(sum(t.get("output_tokens", 0) for t in toks) / max(len(toks), 1), 1),
              "model": sorted({t.get("model") for t in toks if t.get("model")}),
              "failures": fails, "rows": rows}
    if p95 and p95 > LATENCY_BAR_MS:
        fails.append(f"p95 latency {p95}ms above the {LATENCY_BAR_MS}ms reference")
    report["verdict"] = "PASS" if not fails else "FAIL"

    out = ROOT / f"results/raw/{a.run_id}.smoke.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")

    for r in rows:
        mark = "ok " if not r["problems"] else "FAIL"
        print(f"[{mark}] {r['id']:28s} {r['expected']:14s} -> {str(r['got']):14s} {r['latency_ms']:7.0f}ms  {r['route']}")
        print(f"       {r['answer'][:220]}")
        if r["problems"]:
            print(f"       problems: {', '.join(r['problems'])}")
    print(f"\n{report['verdict']}  p95={p95}ms (bar {LATENCY_BAR_MS})  "
          f"tokens in/out {report['mean_input_tokens']}/{report['mean_output_tokens']}  -> {out.relative_to(ROOT)}")
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
