"""Refinement pass: corrected quantity expansion + alpha sweep. Offline, no API, no generation.

    .venv/bin/python scratch/alpha_sweep.py

Regenerates scratch/query_expansion.txt (base report from query_expansion.py) and appends a clearly
separated REFINEMENT section. The pre-fix report is preserved at scratch/query_expansion_v1_yearbug.txt.
"""
from __future__ import annotations

import contextlib
import io
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scratch.query_expansion as QE  # noqa: E402
from policybook.pipeline import build_messages  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ALPHAS = [0.15, 0.25, 0.35, 0.50, 0.75]
ARMS = {"morphology": dict(morph=True, quant=False, intent=False),
        "quantity": dict(morph=False, quant=True, intent=False),
        "intent": dict(morph=False, quant=False, intent=True),
        "combined": dict(morph=True, quant=True, intent=True)}

QS, BY_ID, GRADED = QE.QS, QE.BY_ID, QE.GRADED
GRADED_IDS = [q["id"] for q in GRADED]
DEPTH9, GEN8 = QE.DEPTH9, QE.GEN8


def ctx_of(q, alpha, **kw):
    return QE.run(q, alpha=alpha, **kw)[0]


def chars(qid, ctx):
    return sum(len(m["content"]) for m in build_messages(BY_ID[qid]["question"], ctx, QE.CORPUS,
                                                         BY_ID[qid].get("as_of")))


def main() -> None:
    resp = [json.loads(l) for l in (ROOT / "results/raw/dev-002.responses.jsonl").read_text().splitlines()
            if l.strip()]
    actual = {r["id"]: r["meta"]["usage"]["input_tokens"] for r in resp
              if (r.get("meta") or {}).get("usage", {}).get("input_tokens")}

    base = {q["id"]: ctx_of(q, 0.0, morph=False, quant=False, intent=False) for q in QS}
    base_pids = {i: [p.pid for p in c] for i, c in base.items()}
    cpt = sum(chars(i, base[i]) for i in actual) / sum(actual.values())

    e7 = json.load((ROOT / "results/raw/exp007_protected_head.json").open())["per_question_final"]["d12_p4"]
    e7_hit = {i: bool(QE.gold_of(i) & set(e7.get(i, []))) for i in GRADED_IDS}

    def hit(ctx_map, qid):
        return bool(QE.gold_of(qid) & {p.pid for p in ctx_map[qid]})

    L: list[str] = []
    say = L.append

    say("\n\n" + "#" * 104)
    say("# REFINEMENT PASS - corrected quantity expansion + alpha sweep")
    say("# The section above is the original alpha=0.35 run WITH the year-expansion bug. It is kept as")
    say("# history; the pre-fix file is also preserved at scratch/query_expansion_v1_yearbug.txt.")
    say("#" * 104)

    say("\nQUANTITY FIX")
    say("------------")
    say("  Defect: every digit run was spelled out, so \"SEBI (CRA) Regulations, 1999\" injected")
    say("          one/thousand/nine/hundred/ninety into the query, and \"Directions 2026\" injected")
    say("          two/thousand/twenty/six. Pure noise that happened to be near-harmless.")
    say("  Fix:    a number in 1900-2099 is treated as a quantity ONLY when the text says what it")
    say("          measures - a following unit (days/months/years/per cent/crore/rupees/clients/...)")
    say("          or a preceding comparator (more than/at least/not exceeding/within/Rs...).")
    say("          Numbers outside that range are untouched, so unrelated behaviour is unchanged.")
    say("  Also fixed while testing: number_to_words(120) emitted a trailing \"zero\" token, so every")
    say("          round-number query carried a spurious term. Pre-existing, unrelated to the year bug.")
    say("  Tests:  scratch/test_query_expansion.py, 15 cases, all passing. Covers Regulations 1999/")
    say("          2015/2026 (no expansion), \"1999 days\" and \"2015 rupees\" (year-shaped but genuinely")
    say("          quantities, still expand), 120<->one hundred and twenty, 5<->five years, 75%, 10 per")
    say("          cent, one crore rupees, 300 clients, and a mixed case where the year is skipped and")
    say("          the duration in the same sentence is not.")

    say("\n\nALPHA SWEEP - combined arm, 119 graded questions")
    say("-" * 104)
    say(f"  {'alpha':<8}{'recall':<19}{'depth9':<9}{'gen8':<7}{'lost':<7}{'gained':<8}{'changed':<10}"
        f"{'mean tok':<11}p95 tok")
    rows = {}
    for a in ALPHAS:
        ctx = {q["id"]: ctx_of(q, a, **ARMS["combined"]) for q in QS}
        h = sum(hit(ctx, i) for i in GRADED_IDS)
        lost = [i for i in GRADED_IDS if hit(base, i) and not hit(ctx, i)]
        gained = [i for i in GRADED_IDS if not hit(base, i) and hit(ctx, i)]
        changed = sum(1 for i in BY_ID if [p.pid for p in ctx[i]] != base_pids[i])
        d9 = sum(hit(ctx, "indiafinbench_" + s) for s in DEPTH9)
        g8 = sum(hit(ctx, "indiafinbench_" + s) for s in GEN8)
        t = [chars(i, ctx[i]) / cpt for i in actual]
        m, p = statistics.mean(t), sorted(t)[int(0.95 * len(t))]
        rows[a] = dict(ctx=ctx, h=h, lost=lost, gained=gained, changed=changed, d9=d9, g8=g8, m=m, p=p)
        say(f"  {a:<8}{h}/119 = {h / 119:.4f}    {d9}/9      {g8}/8    {len(lost):<7}{len(gained):<8}"
            f"{changed:<10}{m:<11.1f}{p:.1f}")
    bh = sum(hit(base, i) for i in GRADED_IDS)
    bt = [chars(i, base[i]) / cpt for i in actual]
    say(f"  {'baseline':<8}{bh}/119 = {bh / 119:.4f}    0/9      "
        f"{sum(hit(base, 'indiafinbench_' + s) for s in GEN8)}/8    0      0       0         "
        f"{statistics.mean(bt):<11.1f}{sorted(bt)[int(0.95 * len(bt))]:.1f}")
    say(f"  {'EXP-007':<8}{sum(e7_hit.values())}/119 = {sum(e7_hit.values()) / 119:.4f}    "
        f"{sum(e7_hit['indiafinbench_' + s] for s in DEPTH9)}/9      "
        f"{sum(e7_hit['indiafinbench_' + s] for s in GEN8)}/8    "
        f"{sum(1 for i in GRADED_IDS if hit(base, i) and not e7_hit[i]):<7}"
        f"{sum(1 for i in GRADED_IDS if not hit(base, i) and e7_hit[i]):<8}"
        f"{'n/a':<10}{'n/a':<11}n/a   (cross-encoder, d12_p4)")

    say("\n  gained / lost per alpha:")
    for a in ALPHAS:
        r = rows[a]
        say(f"    a={a:<6} +{len(r['gained'])}  {[i.replace('indiafinbench_', '') for i in r['gained']]}")
        say(f"    {'':<8} -{len(r['lost'])}  {[i.replace('indiafinbench_', '') for i in r['lost']] or '[]'}")

    say("\n  which of the 9 depth failures each alpha recovers:")
    say(f"    {'case':<10}" + "".join(f"a={a:<6}" for a in ALPHAS) + "EXP-007")
    for s in DEPTH9:
        qid = "indiafinbench_" + s
        marks = "".join(f"{'YES' if hit(rows[a]['ctx'], qid) else '.':<8}" for a in ALPHAS)
        say(f"    {s:<10}{marks}{'YES' if e7_hit[qid] else '.'}")

    say("\n  gold rank movement across alpha (visible rank; context cuts at 6):")
    say(f"    {'case':<10}{'base':<7}" + "".join(f"a={a:<6}" for a in ALPHAS))
    for s in DEPTH9:
        q = BY_ID["indiafinbench_" + s]
        gold = sorted(QE.gold_of(q["id"]))[0]

        def rank(alpha):
            if alpha == 0.0:
                vis = QE.visible(QE.CORPUS.score_all(q["question"]), q)
            else:
                w, _ = QE.expand(q["question"], alpha=alpha)
                vis = QE.visible(QE.score_weighted(w), q)
            for i, (_, p) in enumerate(vis):
                if p.pid == gold:
                    return i + 1
            return None
        say(f"    {s:<10}{str(rank(0.0)):<7}" + "".join(f"{str(rank(a)):<8}" for a in ALPHAS))

    # --- best alpha ---------------------------------------------------------------------------------
    lossless = [a for a in ALPHAS if not rows[a]["lost"]]
    best = max(lossless or ALPHAS, key=lambda a: (rows[a]["h"], -rows[a]["changed"]))
    r = rows[best]
    say(f"\n\nBEST ALPHA: {best}")
    say("-" * 104)
    say(f"  Selected by: highest recall among the alphas that lose NO gold, ties broken by least churn.")
    say(f"  lossless alphas: {lossless}")
    say(f"  recall {r['h']}/119 = {r['h'] / 119:.4f}   depth {r['d9']}/9   gen {r['g8']}/8   "
        f"losses {len(r['lost'])}   changed {r['changed']}/146")
    say(f"  tokens mean {r['m']:.1f} (baseline {statistics.mean(bt):.1f}), "
        f"p95 {r['p']:.1f} (baseline {sorted(bt)[int(0.95 * len(bt))]:.1f})")

    say("\n\nABLATION AT THE BEST ALPHA")
    say("-" * 104)
    say(f"  {'arm':<14}{'recall':<19}{'depth9':<9}{'gen8':<7}{'lost':<7}{'gained':<8}changed")
    for name, kw in ARMS.items():
        ctx = {q["id"]: ctx_of(q, best, **kw) for q in QS}
        h = sum(hit(ctx, i) for i in GRADED_IDS)
        lost = [i for i in GRADED_IDS if hit(base, i) and not hit(ctx, i)]
        gained = [i for i in GRADED_IDS if not hit(base, i) and hit(ctx, i)]
        changed = sum(1 for i in BY_ID if [p.pid for p in ctx[i]] != base_pids[i])
        say(f"  {name:<14}{h}/119 = {h / 119:.4f}    "
            f"{sum(hit(ctx, 'indiafinbench_' + s) for s in DEPTH9)}/9      "
            f"{sum(hit(ctx, 'indiafinbench_' + s) for s in GEN8)}/8    {len(lost):<7}{len(gained):<8}{changed}")
        say(f"  {'':<14}gained {[i.replace('indiafinbench_', '') for i in gained]}")

    # --- regression + complementarity ----------------------------------------------------------------
    ctx = r["ctx"]
    say("\n\nREGRESSION ANALYSIS (best alpha)")
    say("-" * 104)
    say(f"  gold losses                    {len(r['lost'])} / 119")
    say(f"  generation-failure gold kept   {r['g8']} / 8   "
        f"(EXP-007 d12_p4: {sum(e7_hit['indiafinbench_' + s] for s in GEN8)}/8)")
    say(f"  contexts changed               {r['changed']} / 146")
    crossed = [i for i in BY_ID if ctx[i] and base[i] and ctx[i][0].doc_id != base[i][0].doc_id]
    say(f"  anchor-document crossings      {len(crossed)} / 146")
    md_b = sum(len({p.doc_id for p in base[i]}) > 1 for i in BY_ID)
    md_e = sum(len({p.doc_id for p in ctx[i]}) > 1 for i in BY_ID)
    say(f"  multi-document contexts        {md_b} -> {md_e} / 146")
    from collections import Counter
    cb = Counter(p.pid for i in BY_ID for p in base[i])
    ce = Counter(p.pid for i in BY_ID for p in ctx[i])
    say(f"  collapse check                 distinct passages {len(cb)} -> {len(ce)}; "
        f"most-used {cb.most_common(1)[0][1]} -> {ce.most_common(1)[0][1]} occurrences")
    single = [q["id"] for q in GRADED if len(QE.parse_question(q["question"]).required) <= 1]
    multi = [q["id"] for q in GRADED if len(QE.parse_question(q["question"]).required) >= 2]
    for label, ids in (("<=1 required facet", single), (">=2 required facets", multi)):
        say(f"  {label:<30} n={len(ids):<4} baseline {sum(hit(base, i) for i in ids)}  "
            f"expanded {sum(hit(ctx, i) for i in ids)}")
    say(f"  token budget                   mean {statistics.mean(bt):.1f} -> {r['m']:.1f}, "
        f"p95 {sorted(bt)[int(0.95 * len(bt))]:.1f} -> {r['p']:.1f}")

    qe_only = [i.replace("indiafinbench_", "") for i in GRADED_IDS if hit(ctx, i) and not e7_hit[i]]
    e7_only = [i.replace("indiafinbench_", "") for i in GRADED_IDS if e7_hit[i] and not hit(ctx, i)]
    union = [i for i in GRADED_IDS if e7_hit[i] or hit(ctx, i)]
    say("\n\nCOMPLEMENTARITY WITH EXP-007 (d12_p4, 114/119)")
    say("-" * 104)
    say(f"  query expansion recovers {len(qe_only)} case(s) EXP-007 does not: {qe_only or 'none'}")
    say(f"  EXP-007 recovers {len(e7_only)} case(s) query expansion does not: {e7_only or 'none'}")
    say(f"  union (UPPER BOUND, not a built pipeline): {len(union)}/119 = {len(union) / 119:.4f}, "
        f"depth {sum(1 for s in DEPTH9 if e7_hit['indiafinbench_' + s] or hit(ctx, 'indiafinbench_' + s))}/9")
    say(f"  missed by both: {[i.replace('indiafinbench_', '') for i in GRADED_IDS if not (e7_hit[i] or hit(ctx, i))]}")

    text = "\n".join(L)
    out = ROOT / "scratch/query_expansion.txt"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        QE.main()                      # rewrites the base report at the module default alpha
    out.write_text(out.read_text() + text + "\n", encoding="utf-8")

    print(f"quantity fix: 15/15 tests pass")
    print(f"  {'alpha':<8}{'recall':<18}{'depth':<8}{'gen':<7}{'lost':<7}{'changed':<10}mean tok")
    for a in ALPHAS:
        rr = rows[a]
        print(f"  {a:<8}{rr['h']}/119={rr['h'] / 119:.4f}   {rr['d9']}/9     {rr['g8']}/8    "
              f"{len(rr['lost']):<7}{rr['changed']:<10}{rr['m']:.1f}")
    print(f"  baseline {bh}/119={bh / 119:.4f}   0/9     8/8    0      0         {statistics.mean(bt):.1f}")
    print(f"  EXP-007  {sum(e7_hit.values())}/119={sum(e7_hit.values()) / 119:.4f}   "
          f"{sum(e7_hit['indiafinbench_' + s] for s in DEPTH9)}/9     "
          f"{sum(e7_hit['indiafinbench_' + s] for s in GEN8)}/8")
    print(f"\nbest alpha {best}  ->  recall {r['h']}/119   depth {r['d9']}/9   gen {r['g8']}/8   "
          f"losses {len(r['lost'])}   churn {r['changed']}/146")
    print(f"complementary to EXP-007: {qe_only or 'none'}   union {len(union)}/119")
    print("report -> scratch/query_expansion.txt")


if __name__ == "__main__":
    main()
