"""EXP-012 vs EXP-010 (and dev-002) changed-answer analysis. Offline, no API calls."""
from __future__ import annotations
import json, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scratch.query_expansion as QE  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUNS = {"dev002": "dev-002", "exp010": "exp010-query-expansion-e2e", "exp012": "exp012-ablated-evidence-generation"}
DEPTH9, GEN8 = QE.DEPTH9, QE.GEN8
NUM4 = ["NUM_009", "NUM_114", "NUM_108", "NUM_132"]
E10_REG = ["REG_186", "NUM_033", "REG_089", "REG_168"]
QS = {q["id"]: q for q in QE.QS}


def load(run):
    a = {x["id"]: x for x in map(json.loads, filter(str.strip, (ROOT / f"results/raw/{run}.answers.jsonl").read_text().splitlines()))}
    g = {r["id"]: r for r in json.loads((ROOT / f"results/raw/{run}.grade.json").read_text())["rows"]}
    return a, g


A = {k: load(v) for k, v in RUNS.items()}


def ans(run, qid): return A[run][0][qid]
def ok(run, qid): return A[run][1][qid]["correct"] is True   # grader uses None for un-judged rows


def main():
    rows = []
    for qid in QS:
        b, t = ans("exp010", qid), ans("exp012", qid)
        same = b["answer"].strip() == t["answer"].strip()
        bc, tc = ok("exp010", qid), ok("exp012", qid)
        if same and bc == tc:
            continue
        kind = ("JUDGE_NOISE" if same else
                "GENUINE_FIX" if (bc is False and tc is True) else
                "GENUINE_REGRESSION" if (bc is True and tc is False) else
                "EQUIVALENT_BOTH_CORRECT" if bc is True else "STILL_WRONG")
        rows.append({"id": qid, "kind": kind, "tags": QS[qid]["tags"],
                     "expected_status": QS[qid]["expected_status"],
                     "exp010_status": b["status"], "exp012_status": t["status"],
                     "exp010_correct": bc, "exp012_correct": tc, "text_identical": same})
    (ROOT / f"results/raw/{RUNS['exp012']}.failure_analysis.json").write_text(
        json.dumps({"baseline": RUNS["exp010"], "treatment": RUNS["exp012"],
                    "changed": len(rows), "rows": rows}, indent=1))

    print(f"changed vs EXP-010: {len(rows)}/146")
    for k, v in Counter(r["kind"] for r in rows).most_common():
        print(f"  {k:<26}{v}")

    print("\n=== refusal shift (the dominant effect) ===")
    flipped = [r for r in rows if r["exp010_status"] == "answered" and r["exp012_status"] != "answered"]
    print(f"  answered -> refused: {len(flipped)}   "
          f"({sum(1 for r in flipped if r['expected_status'] == 'answered')} of them answerable)")
    print(f"  of those answerable, were correct in EXP-010: "
          f"{sum(1 for r in flipped if r['exp010_correct'])}")
    unflipped = [r for r in rows if r["exp010_status"] != "answered" and r["exp012_status"] == "answered"]
    print(f"  refused -> answered: {len(unflipped)}")

    print("\n=== temporal slice collapse (as_of was exposed to the model) ===")
    tmp = [q for q in QS if "temporal_reasoning" in QS[q]["tags"]]
    for r in ("dev002", "exp010", "exp012"):
        print(f"  {r}: {sum(ok(r, q) for q in tmp)}/{len(tmp)} correct   "
              f"refusals {sum(1 for q in tmp if ans(r, q)['status'] != 'answered')}")
    broke = [q.replace('indiafinbench_', '') for q in tmp if ok("exp010", q) and not ok("exp012", q)]
    print(f"  broken by EXP-012: {broke}")

    print("\n=== 8 GENERATION FAILURES ===")
    print(f"  {'case':<10}{'e010 status':<15}{'e011 status':<15}{'e010 ok':<9}{'e011 ok':<9}outcome")
    for s in GEN8:
        q = "indiafinbench_" + s
        b, t = ok("exp010", q), ok("exp012", q)
        out = "FIXED" if (not b and t) else "REGRESSED" if (b and not t) else "unchanged"
        print(f"  {s:<10}{ans('exp010', q)['status']:<15}{ans('exp012', q)['status']:<15}{str(b):<9}{str(t):<9}{out}")

    print("\n=== 4 NUMERICAL FAILURES (explicit-calculation rule) ===")
    for s in NUM4:
        q = "indiafinbench_" + s
        print(f"  {s:<10} {ans('exp010', q)['status']:<14} -> {ans('exp012', q)['status']:<14} "
              f"{ok('exp010', q)} -> {ok('exp012', q)}   text changed: "
              f"{ans('exp010', q)['answer'].strip() != ans('exp012', q)['answer'].strip()}")

    print("\n=== EXP-010's 4 GENERATION REGRESSIONS - did the prompt stabilise them? ===")
    for s in E10_REG:
        q = "indiafinbench_" + s
        d, b, t = ok("dev002", q), ok("exp010", q), ok("exp012", q)
        print(f"  {s:<10} dev002 {str(d):<6} exp010 {str(b):<6} exp011 {str(t):<6}  "
              f"{'recovered' if (not b and t) else 'still broken' if not t else 'n/a'}")

    print("\n=== 9 DEPTH FAILURES (retrieval frozen - context identical to EXP-010) ===")
    print(f"  {'case':<10}{'gold in ctx':<13}{'e010 ok':<9}{'e011 ok':<9}{'answer changed':<16}remaining cause")
    from policybook.corpus import Corpus, ROLE_RANK
    from policybook.pipeline import select_context
    import scratch.exp012_service  # noqa: F401  applies the (identical) retrieval patch
    C = Corpus(ROOT / "vendor/OP-05/corpus")
    for s in DEPTH9:
        q = "indiafinbench_" + s
        qq = QS[q]; rank = ROLE_RANK[qq["role"]]
        vis = [(x, p) for x, p in C.score_all(qq["question"]) if p.role_rank <= rank and C.in_force(p.doc_id, qq.get("as_of"))]
        inctx = bool(QE.gold_of(q) & {p.pid for p in select_context(vis)})
        cause = "n/a (correct)" if ok("exp012", q) else ("GENERATION" if inctx else "RETRIEVAL")
        print(f"  {s:<10}{str(inctx):<13}{str(ok('exp010', q)):<9}{str(ok('exp012', q)):<9}"
              f"{str(ans('exp010', q)['answer'].strip() != ans('exp012', q)['answer'].strip()):<16}{cause}")


if __name__ == "__main__":
    main()
