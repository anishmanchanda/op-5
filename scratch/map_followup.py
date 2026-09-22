"""Two follow-ups the A/B/C comparison raised. Offline, no API calls, nothing outside scratch/.

    .venv/bin/python scratch/map_followup.py

1. FACET ARITY. B recovered exactly the three depth failures whose question required TWO facets, and
   none of the five requiring one. A single required facet is satisfied by a quarter to a half of the
   corpus, so the conjunction is not discriminative and the rescue fires on noise. Variant B2 acts
   only when the question requires >=2 facets, and swaps at most one slot. Measured, not assumed.

2. Can the map help the 8 generation failures WITHOUT an LLM? Only by asking whether the structure the
   model got wrong was already recorded in the map for evidence it had already been given.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from policybook.pipeline import select_context                                   # noqa: E402
from scratch.evidence_map import build, map_score, parse_question                # noqa: E402
from scratch.map_strategies import (BY_ID, DEPTH, GENFAIL, MAP, POOL_DEPTH, QS,  # noqa: E402
                                    visible_for)

ROOT = Path(__file__).resolve().parents[1]
FAIL = {f["id"]: f for f in json.loads((ROOT / "results/raw/dev-002.failure_analysis.json").read_text())}
ANSWERS = {a["id"]: a for a in map(json.loads, filter(str.strip,
           (ROOT / "results/raw/dev-002.answers.jsonl").read_text().splitlines()))}
MIN_ARITY = 2
MAX_SWAPS_B2 = 1


def strat_b2(q, visible):
    """Rescue only when the question's facet conjunction is actually discriminative."""
    base = select_context(visible)
    intent = parse_question(q["question"])
    if len(intent.required) < MIN_ARITY:
        return base, []
    have = {p.pid for p in base}
    cands = [(map_score(intent, MAP[p.pid]), p) for _, p in visible[:POOL_DEPTH]
             if p.pid not in have and p.pid in MAP]
    full = sorted([(sc, p) for sc, p in cands if sc[0] == len(intent.required)],
                  key=lambda x: (-x[0][0], -x[0][1]))
    if not full:
        return base, []
    order = sorted(range(1, len(base)), key=lambda i: map_score(intent, MAP[base[i].pid]))
    out, swaps = list(base), []
    for (sc, p), slot in zip(full[:MAX_SWAPS_B2], order):
        swaps.append((out[slot].pid, p.pid))
        out[slot] = p
    return out, swaps


def main() -> None:
    answerable = [q["id"] for q in QS if q["expected_status"] == "answered" and q.get("gold_citations")]
    rows = {}
    for q in QS:
        vis = visible_for(q)
        rows[q["id"]] = {"A": select_context(vis), "B2": strat_b2(q, vis)}

    def hit(qid, ctx):
        gold = {g["section"] for g in BY_ID[qid].get("gold_citations") or []}
        return bool(gold & {p.pid for p in ctx})

    print("=" * 100)
    print("FOLLOW-UP 1 - does required-facet arity predict whether the map can discriminate?")
    print("=" * 100)
    by_arity = {}
    for short in DEPTH:
        qid = "indiafinbench_" + short
        n = len(parse_question(BY_ID[qid]["question"]).required)
        by_arity.setdefault(n, []).append((short, hit(qid, rows[qid]["B2"][0])))
    for n in sorted(by_arity):
        got = sum(1 for _, h in by_arity[n] for _ in [0] if h)
        print(f"  questions requiring {n} facet(s): {got}/{len(by_arity[n])} depth failures recovered by B2"
              f"   {[s for s, _ in by_arity[n]]}")

    a_hits = sum(hit(i, rows[i]["A"]) for i in answerable)
    b2_hits = sum(hit(i, rows[i]["B2"][0]) for i in answerable)
    lost = [i.replace("indiafinbench_", "") for i in answerable
            if hit(i, rows[i]["A"]) and not hit(i, rows[i]["B2"][0])]
    gained = [i.replace("indiafinbench_", "") for i in answerable
              if not hit(i, rows[i]["A"]) and hit(i, rows[i]["B2"][0])]
    touched = sum(1 for r in rows.values() if r["B2"][1])
    print(f"\n  B2 whole-dev gold-in-context: {b2_hits}/{len(answerable)} = {b2_hits / len(answerable):.4f}"
          f"   (A = {a_hits}/{len(answerable)} = {a_hits / len(answerable):.4f})")
    print(f"  lost vs A:   {lost or 'none'}")
    print(f"  gained vs A: {gained or 'none'}")
    print(f"  questions rewritten: {touched}/{len(QS)}   slots swapped: {sum(len(r['B2'][1]) for r in rows.values())}")
    gen = [("indiafinbench_" + s) for s in GENFAIL]
    print(f"  8 generation failures, gold preserved: {sum(hit(i, rows[i]['B2'][0]) for i in gen)}/8")

    print("\n" + "=" * 100)
    print("FOLLOW-UP 2 - is the structure the model got wrong already in the map for evidence it HAD?")
    print("=" * 100)
    print("  (no LLM call - this only asks whether the facet was recorded, not whether a model would use it)")
    for short in GENFAIL:
        qid = "indiafinbench_" + short
        gold = [g["section"] for g in BY_ID[qid]["gold_citations"]]
        sel = {p.pid for p in rows[qid]["A"]}
        print(f"\n  {short}  (gold in A's context: {bool(set(gold) & sel)})")
        for g in gold:
            e = MAP[g]
            print(f"    facets {e.facets}")
            print(f"    exception cue present: {'exception' in e.facets}   amendment cue present: "
                  f"{'amendment' in e.facets}   lettered clauses: {e.clause_letters}")
            print(f"    thresholds pct/amt/count: {e.percentages or '-'} / {e.amounts or '-'} / {e.counts or '-'}")
        print(f"    judge said: {' '.join(FAIL[qid]['reason'].split())[:150]}")


if __name__ == "__main__":
    main()
