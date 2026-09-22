"""Does a corpus-derived evidence map recover the 9 depth failures inside the 6-passage budget?

    .venv/bin/python scratch/map_strategies.py            # full comparison + report
    .venv/bin/python scratch/map_strategies.py --brief    # report only

Offline. No API call, no grader, no production file touched. Reads vendor/OP-05/{corpus,questions_dev},
results/raw/dev-002.responses.jsonl (for the token calibration only), and scratch/evidence_map.py.

THREE STRATEGIES, ALL CAPPED AT 6 PASSAGES
  A  production        BM25 -> anchor doc (<=4 slots) -> top 6.
  B  BM25 + map        A's six, then map-rescue: among the visible BM25 top-30, any passage that
                       satisfies EVERY facet the question requires may take a slot, displacing the
                       lowest map-scoring slots. BM25 rank 1 is never displaced. At most 2 swaps.
  C  map-first         restrict the candidate pool to passages satisfying every required facet, then
                       run the unchanged BM25 + anchor selection inside that pool. Falls back to the
                       full visible set when the pool cannot fill 6 slots.

WHAT COUNTS AS A REGRESSION
  Any question whose gold passage is in A's context but not in B's / C's. The 8 generation failures
  are the sharpest version of that test - their evidence was already correct - but the check runs
  over all 146 dev questions, because a rule that helps 9 and quietly drops 15 others is worse.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from policybook.corpus import ROLE_RANK, Corpus                        # noqa: E402
from policybook.pipeline import TOP_K, build_messages, select_context  # noqa: E402
from scratch.evidence_map import build, map_score, parse_question      # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEPTH = ["REG_180", "REG_177", "REG_112", "REG_086", "REG_154", "NUM_010", "NUM_107", "REG_167", "REG_172"]
GENFAIL = ["REG_137", "NUM_124", "REG_023", "REG_173", "REG_197", "NUM_040", "REG_156", "NUM_098"]
POOL_DEPTH = 30      # how deep B looks for a rescue candidate
MAX_SWAPS = 2        # hard cap on how much of the production context B may rewrite

CORPUS = Corpus(ROOT / "vendor/OP-05/corpus")
MAP = build()
QS = [json.loads(l) for l in (ROOT / "vendor/OP-05/questions_dev.jsonl").read_text().splitlines() if l.strip()]
BY_ID = {q["id"]: q for q in QS}


def visible_for(q: dict) -> list:
    rank = ROLE_RANK[q["role"]]
    return [(s, p) for s, p in CORPUS.score_all(q["question"])
            if p.role_rank <= rank and CORPUS.in_force(p.doc_id, q.get("as_of"))]


def strat_a(q, visible):
    return select_context(visible)


def strat_b(q, visible):
    """Production six, then rescue full-facet-cover passages from deeper in the same ranking."""
    base = select_context(visible)
    intent = parse_question(q["question"])
    if not intent.required:
        return base, []
    have = {p.pid for p in base}
    pool = [p for _, p in visible[:POOL_DEPTH] if p.pid not in have]
    scored = [(map_score(intent, MAP[p.pid]), p) for p in pool if p.pid in MAP]
    full = [(sc, p) for sc, p in scored if sc[0] == len(intent.required)]
    full.sort(key=lambda x: (-x[0][0], -x[0][1]))
    if not full:
        return base, []
    # Slot 0 (BM25 rank 1) is never touched. The rest are ranked by how well they answer the KIND of
    # question asked; the weakest give way first.
    order = sorted(range(1, len(base)), key=lambda i: map_score(intent, MAP[base[i].pid]))
    out, swaps = list(base), []
    for (sc, p), slot in zip(full[:MAX_SWAPS], order):
        swaps.append((out[slot].pid, p.pid, sc))
        out[slot] = p
    return out, swaps


def strat_c(q, visible):
    """Route first: keep only passages that satisfy every required facet, then BM25+anchor inside."""
    intent = parse_question(q["question"])
    if not intent.required:
        return select_context(visible), False
    pool = [(s, p) for s, p in visible
            if p.pid in MAP and map_score(intent, MAP[p.pid])[0] == len(intent.required)]
    if len(pool) < TOP_K:
        return select_context(visible), True          # fell back
    return select_context(pool), False


def prompt_chars(q, context) -> int:
    msgs = build_messages(q["question"], context, CORPUS, q.get("as_of"))
    return sum(len(m["content"]) for m in msgs)


def main(brief: bool = False) -> None:
    # --- token calibration against the real dev-002 usage ------------------------------------------
    resp = [json.loads(l) for l in (ROOT / "results/raw/dev-002.responses.jsonl").read_text().splitlines()
            if l.strip()]
    actual = {r["id"]: r["meta"]["usage"]["input_tokens"] for r in resp
              if (r.get("meta") or {}).get("usage", {}).get("input_tokens")}

    rows = {}
    for q in QS:
        vis = visible_for(q)
        a = strat_a(q, vis)
        b, swaps = strat_b(q, vis)
        c, fell_back = strat_c(q, vis)
        rows[q["id"]] = {"q": q, "visible": vis, "A": a, "B": b, "C": c,
                         "swaps": swaps, "C_fellback": fell_back,
                         "chars": {k: prompt_chars(q, v) for k, v in (("A", a), ("B", b), ("C", c))}}

    cal = [(rows[i]["chars"]["A"], t) for i, t in actual.items()]
    cpt = sum(c for c, _ in cal) / sum(t for _, t in cal)   # chars per token, fitted on dev-002

    def est(qid, s):
        return rows[qid]["chars"][s] / cpt

    def gold_hit(qid, s):
        gold = {g["section"] for g in BY_ID[qid].get("gold_citations") or []}
        return bool(gold & {p.pid for p in rows[qid][s]})

    answerable = [q["id"] for q in QS if q["expected_status"] == "answered" and q.get("gold_citations")]

    if not brief:
        print("=" * 108)
        print("EVIDENCE-MAP PROTOTYPE - three local candidate-selection strategies, all capped at 6 passages")
        print(f"map: {len(MAP)} passages   token calibration: {cpt:.3f} chars/token "
              f"fitted on {len(cal)} real dev-002 prompts")
        print("=" * 108)
        print("\n### PART 1 - the nine depth failures, case by case\n")
        for short in DEPTH:
            qid = "indiafinbench_" + short
            r = rows[qid]
            q = r["q"]
            gold = [g["section"] for g in q["gold_citations"]]
            vr = {p.pid: i + 1 for i, (_, p) in enumerate(r["visible"])}
            intent = parse_question(q["question"])
            print("-" * 108)
            print(f"{short}  role={q['role']}  as_of={q['as_of']}")
            print(f"  Q: {' '.join(q['question'].split())}")
            print(f"  question requires facets: {intent.required or '(none)'}")
            for g in gold:
                e = MAP[g]
                print(f"  gold {g}")
                print(f"    BM25 visible rank        {vr.get(g, '-')}  (context cut at {TOP_K})")
                print(f"    map: section_refs        {e.section_refs or '-'}")
                print(f"    map: heading             {e.heading or '-'}")
                print(f"    map: facets              {e.facets}")
                print(f"    map: durations           {e.durations or '-'}")
                print(f"    map: pct/amount/count    {e.percentages or '-'} / {e.amounts or '-'} / {e.counts or '-'}")
                print(f"    map: entities            {e.entities[:4] or '-'}")
                print(f"    map score vs question    cover {map_score(intent, e)[0]}/{len(intent.required)}"
                      f"  stem-overlap {map_score(intent, e)[1]}")
            print(f"    reachable  A={gold_hit(qid, 'A')}  B={gold_hit(qid, 'B')}  C={gold_hit(qid, 'C')}")
            if r["swaps"]:
                for out_pid, in_pid, sc in r["swaps"]:
                    star = "  <-- GOLD" if in_pid in gold else ""
                    print(f"    B displaces  {out_pid}")
                    print(f"           with  {in_pid}  (cover {sc[0]}, overlap {sc[1]}){star}")
            else:
                print("    B displaces  nothing (no full-facet-cover candidate in the BM25 top-30)")
            print(f"    C pool fallback: {r['C_fellback']}")
            print(f"    B final: {[p.pid.split('#')[1] for p in r['B']]}")
            print(f"    C final: {[p.pid.split('#')[1] for p in r['C']]}")

        print("\n### PART 2 - the eight generation failures: is currently-selected gold evidence preserved?\n")
        print(f"  {'case':<10}{'A':<7}{'B':<7}{'C':<7} swaps  note")
        for short in GENFAIL:
            qid = "indiafinbench_" + short
            a, b, c = (gold_hit(qid, s) for s in "ABC")
            note = "" if (a == b == c) else "REGRESSION" if a and not (b and c) else "changed"
            print(f"  {short:<10}{str(a):<7}{str(b):<7}{str(c):<7} {len(rows[qid]['swaps']):<6} {note}")

    # --- corpus-wide accounting --------------------------------------------------------------------
    hits = {s: sum(gold_hit(i, s) for i in answerable) for s in "ABC"}
    lost = {s: [i for i in answerable if gold_hit(i, "A") and not gold_hit(i, s)] for s in "BC"}
    gained = {s: [i for i in answerable if not gold_hit(i, "A") and gold_hit(i, s)] for s in "BC"}
    swapped = sum(1 for r in rows.values() if r["swaps"])
    total_swaps = sum(len(r["swaps"]) for r in rows.values())
    fellback = sum(1 for r in rows.values() if r["C_fellback"])
    called = list(actual)

    def toks(s):
        v = [est(i, s) for i in called]
        return statistics.mean(v), sorted(v)[int(0.95 * len(v))]

    depth_ids = ["indiafinbench_" + s for s in DEPTH]
    gen_ids = ["indiafinbench_" + s for s in GENFAIL]

    print("\n" + "=" * 108)
    print("\nMAP PROTOTYPE")
    print("-------------")
    print("9 depth failures:")
    print(f"  reachable before:   {sum(gold_hit(i, 'A') for i in depth_ids)}/9")
    print(f"  reachable with map: B {sum(gold_hit(i, 'B') for i in depth_ids)}/9   "
          f"C {sum(gold_hit(i, 'C') for i in depth_ids)}/9")
    print("\nKnown 8 generation failures:")
    print(f"  gold evidence preserved: B {sum(gold_hit(i, 'B') for i in gen_ids)}/8   "
          f"C {sum(gold_hit(i, 'C') for i in gen_ids)}/8   (A baseline {sum(gold_hit(i, 'A') for i in gen_ids)}/8)")
    print(f"\nWhole dev set, gold in context ({len(answerable)} answerable questions with gold):")
    for s in "ABC":
        extra = ""
        if s in lost:
            extra = f"   lost vs A: {len(lost[s])}   gained vs A: {len(gained[s])}"
        print(f"  {s}: {hits[s]}/{len(answerable)} = {hits[s] / len(answerable):.4f}{extra}")
    for s in "BC":
        if lost[s]:
            print(f"  {s} lost: {[i.replace('indiafinbench_', '') for i in lost[s]]}")
        if gained[s]:
            print(f"  {s} gained: {[i.replace('indiafinbench_', '') for i in gained[s]]}")
    print("\nToken impact (estimated, %.3f chars/token fitted on %d measured dev-002 prompts):" % (cpt, len(cal)))
    for s in "ABC":
        m, p = toks(s)
        print(f"  {s}: mean {m:6.1f}   p95 {p:6.1f}")
    print(f"  (dev-002 measured: mean {statistics.mean(list(actual.values())):.1f}  "
          f"p95 {sorted(actual.values())[int(0.95 * len(actual))]:.1f})")
    print("\nDisplacements:")
    print(f"  B: {swapped}/{len(QS)} questions rewritten, {total_swaps} slots swapped "
          f"(cap {MAX_SWAPS}/question, slot 0 never touched)")
    print(f"  C: {fellback}/{len(QS)} questions fell back to the full visible pool "
          f"({len(QS) - fellback} routed through a facet-filtered pool)")


if __name__ == "__main__":
    main(brief="--brief" in sys.argv)
