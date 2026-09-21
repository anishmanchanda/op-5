"""EXP-010 correctness analysis: classify every changed answer. Offline, no API calls.

    .venv/bin/python scratch/exp010_analysis.py

Writes results/raw/exp010-query-expansion-e2e.failure_analysis.json and prints the classification.
Reads only existing artifacts plus the corpus; makes no model or judge call.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from policybook.corpus import ROLE_RANK, Corpus          # noqa: E402
from policybook.pipeline import select_context           # noqa: E402
import scratch.query_expansion as QE                     # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BASE, TREAT = "dev-002", "exp010-query-expansion-e2e"
DEPTH9 = QE.DEPTH9
GEN8 = QE.GEN8
NUM4 = ["NUM_009", "NUM_114", "NUM_108", "NUM_132"]
EXP008_REG = ["NUM_093", "NUM_039", "REG_089"]


def load(run):
    ans = {a["id"]: a for a in map(json.loads, filter(str.strip,
           (ROOT / f"results/raw/{run}.answers.jsonl").read_text().splitlines()))}
    grade = {r["id"]: r for r in json.loads((ROOT / f"results/raw/{run}.grade.json").read_text())["rows"]}
    return ans, grade


def main() -> None:
    ba, bg = load(BASE)
    ta, tg = load(TREAT)
    QS = {q["id"]: q for q in QE.QS}
    corpus = Corpus(ROOT / "vendor/OP-05/corpus")

    def ctx(qid, expanded):
        q = QS[qid]
        rank = ROLE_RANK[q["role"]]
        scored = (QE.score_weighted(QE.expand(q["question"], alpha=0.35)[0]) if expanded
                  else corpus.score_all(q["question"]))
        vis = [(s, p) for s, p in scored if p.role_rank <= rank and corpus.in_force(p.doc_id, q.get("as_of"))]
        return vis, select_context(vis)

    def gold_rank(qid, expanded):
        vis, _ = ctx(qid, expanded)
        golds = QE.gold_of(qid)
        for i, (_, p) in enumerate(vis):
            if p.pid in golds:
                return i + 1
        return None

    changed, rows = [], []
    for qid in QS:
        b, t = ba[qid], ta[qid]
        same_text = b["answer"].strip() == t["answer"].strip()
        bc, tc = bg[qid]["correct"], tg[qid]["correct"]
        if same_text and bc == tc:
            continue
        # classification
        if bc is False and tc is True:
            kind = "GENUINE_FIX"
        elif bc is True and tc is False:
            kind = "GENUINE_REGRESSION"
        elif same_text:
            kind = "JUDGE_NOISE_IDENTICAL_TEXT"
        elif bc == tc and bc is True:
            kind = "EQUIVALENT_BOTH_CORRECT"
        elif bc == tc and bc is False:
            gb, gt = gold_rank(qid, False), gold_rank(qid, True)
            in_b = gb is not None and gb <= 6
            in_t = gt is not None and gt <= 6
            kind = ("RETRIEVAL_GAIN_NO_ANSWER_GAIN" if (in_t and not in_b)
                    else "STILL_WRONG_UNCHANGED_CAUSE")
        else:
            kind = "OTHER"
        rows.append({"id": qid, "kind": kind, "tags": QS[qid]["tags"],
                     "expected_status": QS[qid]["expected_status"],
                     "base_status": b["status"], "treat_status": t["status"],
                     "base_correct": bc, "treat_correct": tc,
                     "base_support_ok": bg[qid]["support_ok"], "treat_support_ok": tg[qid]["support_ok"],
                     "answer_text_identical": same_text})
        changed.append(qid)

    (ROOT / f"results/raw/{TREAT}.failure_analysis.json").write_text(
        json.dumps({"baseline": BASE, "treatment": TREAT, "changed": len(changed), "rows": rows}, indent=1))

    from collections import Counter
    counts = Counter(r["kind"] for r in rows)
    print(f"answers differing in text or verdict: {len(rows)}/146")
    for k, v in counts.most_common():
        print(f"  {k:<32} {v}")
        for r in rows:
            if r["kind"] == k:
                print(f"      {r['id'].replace('indiafinbench_', ''):<14} {r['base_status']:>14} -> "
                      f"{r['treat_status']:<14} correct {r['base_correct']} -> {r['treat_correct']}")

    print("\n=== 9 DEPTH FAILURES ===")
    print(f"  {'case':<10}{'base rank':<11}{'exp rank':<10}{'in top6':<9}{'base ok':<9}{'treat ok':<9}improved")
    for s in DEPTH9:
        qid = "indiafinbench_" + s
        gb, gt = gold_rank(qid, False), gold_rank(qid, True)
        print(f"  {s:<10}{str(gb):<11}{str(gt):<10}{str(gt is not None and gt <= 6):<9}"
              f"{str(bg[qid]['correct']):<9}{str(tg[qid]['correct']):<9}"
              f"{'YES' if (tg[qid]['correct'] and not bg[qid]['correct']) else '-'}")

    print("\n=== 8 GENERATION FAILURES ===")
    print(f"  {'case':<10}{'gold in ctx':<13}{'answer changed':<16}{'base ok':<9}treat ok")
    for s in GEN8:
        qid = "indiafinbench_" + s
        _, c = ctx(qid, True)
        print(f"  {s:<10}{str(bool(QE.gold_of(qid) & {p.pid for p in c})):<13}"
              f"{str(ba[qid]['answer'].strip() != ta[qid]['answer'].strip()):<16}"
              f"{str(bg[qid]['correct']):<9}{tg[qid]['correct']}")

    print("\n=== 4 NUMERICAL FAILURES ===")
    for s in NUM4:
        qid = "indiafinbench_" + s
        print(f"  {s:<10} changed={ba[qid]['answer'].strip() != ta[qid]['answer'].strip()!s:<6} "
              f"{bg[qid]['correct']} -> {tg[qid]['correct']}")

    print("\n=== EXP-008 REGRESSIONS, under EXP-010 ===")
    for s in EXP008_REG:
        qid = "indiafinbench_" + s
        print(f"  {s:<10} {ba[qid]['status']:>14} -> {ta[qid]['status']:<14} "
              f"correct {bg[qid]['correct']} -> {tg[qid]['correct']}")

    print("\n=== SUPPORT-RATE MOVEMENT ===")
    lost = [r["id"].replace("indiafinbench_", "") for r in rows
            if r["base_support_ok"] and not r["treat_support_ok"]]
    print(f"  questions losing support_ok: {lost or 'none'}")


if __name__ == "__main__":
    main()
