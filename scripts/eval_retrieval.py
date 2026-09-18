"""Retrieval + routing diagnostics on the dev split. No LLM calls.

For answerable questions: rank of the gold passage / gold document among passages the requester may see.
For every question: the routing features (best allowed score, best withheld score) against expected_status.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from policybook.corpus import ROLE_RANK, Corpus  # noqa: E402
from policybook.pipeline import select_context  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
corpus = Corpus(ROOT / "vendor/OP-05/corpus")
dev = [json.loads(l) for l in (ROOT / "vendor/OP-05/questions_dev.jsonl").read_text().splitlines() if l.strip()]

rows = []
for q in dev:
    rank = ROLE_RANK[q["role"]]
    scored = corpus.score_all(q["question"])
    allowed = [(s, p) for s, p in scored if p.role_rank <= rank and corpus.in_force(p.doc_id, q.get("as_of"))]
    withheld = [(s, p) for s, p in scored if p.role_rank > rank]
    gold_p = {c["section"] for c in q.get("gold_citations", [])}
    gold_d = {c["doc_id"] for c in q.get("gold_citations", [])}
    prank = next((i for i, (_, p) in enumerate(allowed) if p.pid in gold_p), None)
    drank = next((i for i, (_, p) in enumerate(allowed) if p.doc_id in gold_d), None)
    shipped = select_context(allowed)  # exactly what the service sends to the model
    rows.append({"id": q["id"], "status": q["expected_status"], "tags": q["tags"], "prank": prank, "drank": drank,
                 "gold_in_context": bool(gold_p & {p.pid for p in shipped}),
                 "context_chars": sum(len(p.text) for p in shipped),
                 "top_allowed": round(allowed[0][0], 2) if allowed else 0.0,
                 "top_withheld": round(withheld[0][0], 2) if withheld else 0.0})

ans = [r for r in rows if r["status"] == "answered"]
print(f"gold passage in shipped context: {sum(r['gold_in_context'] for r in ans)/len(ans):.3f}   "
      f"mean context chars {sum(r['context_chars'] for r in ans)/len(ans):.0f}")
for k in (1, 3, 6, 10):
    print(f"passage recall@{k}: {sum(r['prank'] is not None and r['prank'] < k for r in ans)/len(ans):.3f}   "
          f"doc recall@{k}: {sum(r['drank'] is not None and r['drank'] < k for r in ans)/len(ans):.3f}")
for status in ("answered", "not_permitted", "not_in_corpus"):
    sub = [r for r in rows if r["status"] == status]
    print(status, len(sub))
    for r in sorted(sub, key=lambda r: r["top_withheld"] - r["top_allowed"])[-8:] if status == "answered" else sub:
        print(f"   {r['id']:32s} allowed={r['top_allowed']:6.2f} withheld={r['top_withheld']:6.2f} prank={r['prank']} drank={r['drank']}")
out = ROOT / "results/raw/retrieval_bm25_dev.jsonl"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text("".join(json.dumps(r) + "\n" for r in rows))
