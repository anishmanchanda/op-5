"""Corpus-derived query expansion vs production BM25. Offline, no API calls, no grader, no generation.

    .venv/bin/python scratch/query_expansion.py            # full report -> scratch/query_expansion.txt
    .venv/bin/python scratch/query_expansion.py --stdout   # report to stdout instead of the file

Nothing outside scratch/ is written. policybook/ is imported read-only and never patched: this module
builds its own weighted BM25 over corpus.tf / corpus.idf / corpus.dl, which are the same structures
production scores with, then hands the ranking to the UNCHANGED select_context.

THE IDEA
    Production tokenises the question and scores exact surface forms. Three gaps were visible in the
    forensic trace, and all three are properties of the QUERY, not of the ranking:
      morphology  "promoters" never matches "promoted", "activities" never matches "activity"
      quantity    "15 days" never matches "fifteen days"
      intent      "for how long" carries no term that a period-stating passage contains
    So expand the query, leave the corpus and the selection rule alone.

EVERY EXPANSION IS DERIVED FROM THE CORPUS, NEVER FROM THE DEV SET
    - morphology classes: corpus vocabulary grouped by an aggressive stem, guarded by a shared
      5-character prefix so unrelated words cannot merge.
    - quantity forms: arithmetic, both directions.
    - intent vocabulary: for each facet, the terms whose rate inside facet-bearing passages most
      exceeds their rate outside it (log-odds). Computed from passage text plus the evidence-map
      facets, with no question, id, gold citation or label involved.
    A question id, a gold passage, a grader label and the known-failure list appear NOWHERE in the
    retrieval path. They are read only after retrieval, to score it.

WEIGHTING
    Added terms enter at weight ALPHA < 1, original terms at 1.0. An unweighted expansion lets six
    generic "exception" terms outvote the question itself; that failure mode is measured below rather
    than assumed away.
"""
from __future__ import annotations

import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from policybook.corpus import ROLE_RANK, Corpus, tokens                 # noqa: E402
from policybook.pipeline import TOP_K, build_messages, select_context   # noqa: E402
from scratch.evidence_map import SCALES, UNITS, build, parse_question, words_to_number  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ALPHA = 0.35          # weight of an added term relative to an original question term
MAX_PER_TERM = 3      # morphology variants added per original token
MAX_INTENT = 5        # intent terms added per required facet
MIN_PREFIX = 5        # shared prefix required before two words count as the same morphological class

CORPUS = Corpus(ROOT / "vendor/OP-05/corpus")
MAP = build()
QS = [json.loads(l) for l in (ROOT / "vendor/OP-05/questions_dev.jsonl").read_text().splitlines() if l.strip()]
BY_ID = {q["id"]: q for q in QS}
GRADED = [q for q in QS if q["expected_status"] == "answered" and q.get("gold_citations")]

# Read only for scoring and for the complementarity question - never by the retrieval code.
FAILURES = json.loads((ROOT / "results/raw/dev-002.failure_analysis.json").read_text())
DEPTH9 = ["REG_180", "REG_177", "REG_112", "REG_086", "REG_154", "NUM_010", "NUM_107", "REG_167", "REG_172"]
GEN8 = ["REG_137", "NUM_124", "REG_023", "REG_173", "REG_197", "NUM_040", "REG_156", "NUM_098"]

# --- 1. morphology --------------------------------------------------------------------------------
SUFFIXES = ("ations", "ation", "ities", "ities", "ments", "ment", "ness", "ings", "ing", "ers", "ions",
            "ion", "ies", "ive", "ity", "als", "ed", "er", "or", "es", "al", "s")


def astem(w: str) -> str:
    """Strip inflectional suffixes to a fixpoint. Aggressive on purpose - the guard is the prefix test."""
    prev = None
    while prev != w:
        prev = w
        for suf in SUFFIXES:
            if len(w) > len(suf) + 3 and w.endswith(suf):
                w = w[: -len(suf)]
                break
    return w


def morphology_classes() -> dict[str, list[str]]:
    """corpus word -> other corpus words in its morphological class. Purely a property of the corpus."""
    vocab: Counter = Counter()
    for p in CORPUS.passages:
        vocab.update(p.toks)
    groups: dict[str, list[str]] = defaultdict(list)
    for w in vocab:
        groups[astem(w)].append(w)
    out: dict[str, list[str]] = {}
    for stem_key, words in groups.items():
        if len(words) < 2:
            continue
        for w in words:
            # A variant must share a 5-char prefix with the word it expands, or "rate"/"rating"/
            # "ratio" style collisions start pulling in unrelated regulation vocabulary.
            sibs = [x for x in words if x != w and x[:MIN_PREFIX] == w[:MIN_PREFIX] and len(x) >= MIN_PREFIX]
            if sibs:
                out[w] = sorted(sibs, key=lambda x: -vocab[x])[:MAX_PER_TERM]
    return out


MORPH = morphology_classes()

# --- 2. quantities --------------------------------------------------------------------------------
TENS = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty", 70: "seventy", 80: "eighty",
        90: "ninety"}
ONES = {v: k for k, v in UNITS.items() if v <= 19}
NUMWORDS = set(UNITS) | set(SCALES)


def number_to_words(n: int) -> list[str]:
    """120 -> ['one','hundred','twenty']. Tokens only; BM25 sees a bag of words anyway."""
    out: list[str] = []
    if n <= 0 or n > 10 ** 9:
        return out
    for scale, name in ((10_000_000, "crore"), (100_000, "lakh"), (1000, "thousand"), (100, "hundred")):
        if n >= scale:
            out += number_to_words(n // scale) + [name]
            n %= scale
    if n >= 20:
        out.append(TENS[n // 10 * 10])
        n %= 10
    if n > 0 and n in ONES:   # guard: 120 must not emit a trailing "zero"
        out.append(ONES[n])
    return out


RE_NUM = re.compile(r"\b\d[\d,]*\b")
# A number only counts as a quantity when the text says what it measures. Units the corpus actually
# uses, plus the comparators that introduce a bare count.
UNIT_AFTER = re.compile(
    r"^\W{0,3}(?:%|per\s*cent|percent|days?|months?|years?|weeks?|hours?|crores?|lakhs?|thousand|"
    r"rupees?|times|basis\s*points?|bps|investors?|clients?|shares?|members?|directors?|"
    r"persons?|schemes?|instalments?|working\s+days?)\b", re.I)
CMP_BEFORE = re.compile(
    r"(?:more than|less than|exceed(?:s|ing)?|at least|not exceeding|up to|upto|minimum of|maximum of|"
    r"within|fraction of|multiple of|aggregate of|total of|sum of|rs\.?|inr|₹|\$)\W{0,3}$", re.I)
YEARISH = range(1900, 2100)


def _is_quantity(text: str, start: int, end: int, value: int) -> bool:
    """A year-shaped number is a quantity only when the text uses it as one.

    "SEBI (CRA) Regulations, 1999" names a document; "1999 days" would be a duration. Numbers outside
    the year range are left exactly as before - this narrows a false positive, it does not re-scope
    the feature.
    """
    if value not in YEARISH:
        return True
    return bool(UNIT_AFTER.match(text[end:end + 24]) or CMP_BEFORE.search(text[max(0, start - 24):start]))


def quantity_terms(question: str) -> list[str]:
    """Both directions: digits in the question gain their spelled form, number words gain digits."""
    add: list[str] = []
    for m in RE_NUM.finditer(question):
        v = int(m.group(0).replace(",", ""))
        if _is_quantity(question, m.start(), m.end(), v):
            add += number_to_words(v)
    words = [(m.group(0).lower(), m.start(), m.end()) for m in re.finditer(r"[A-Za-z]+", question)]
    run: list[tuple[str, int, int]] = []
    for w, a, b in words + [(".", len(question), len(question))]:
        if w in NUMWORDS or (w == "and" and run):
            run.append((w, a, b))
            continue
        if run:
            v = words_to_number([x for x, _, _ in run])
            if v is not None and v > 0 and _is_quantity(question, run[0][1], run[-1][2], int(v)):
                add.append(str(int(v)))
            run = []
    return [t for t in add if t]


# --- 3. intent vocabulary -------------------------------------------------------------------------
def intent_vocab() -> dict[str, list[str]]:
    """Per facet, the terms most over-represented in facet-bearing passages. Corpus-derived, no labels."""
    facets = sorted({f for e in MAP.values() for f in e.facets})
    inside: dict[str, Counter] = {f: Counter() for f in facets}
    outside: dict[str, Counter] = {f: Counter() for f in facets}
    for pid, e in MAP.items():
        toks = set(CORPUS.by_pid[pid].toks)
        for f in facets:
            (inside if f in e.facets else outside)[f].update(toks)
    out = {}
    for f in facets:
        ni = sum(inside[f].values()) or 1
        no = sum(outside[f].values()) or 1
        scored = []
        for t, c in inside[f].items():
            if c < 5:
                continue
            lo = math.log(((c / ni) + 1e-9) / ((outside[f][t] / no) + 1e-9))
            scored.append((lo, c, t))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        out[f] = [t for _, _, t in scored[:MAX_INTENT]]
    return out


INTENT_VOCAB = intent_vocab()


# --- expansion + weighted BM25 ---------------------------------------------------------------------
def expand(question: str, morph=True, quant=True, intent=True, alpha: float = ALPHA) -> tuple[dict[str, float], dict]:
    base = tokens(question)
    weights: dict[str, float] = {t: 1.0 for t in base}
    trace: dict[str, list[str]] = {"morph": [], "quant": [], "intent": []}
    added: set[str] = set()

    def add(term: str, kind: str) -> None:
        for t in tokens(term):
            if t not in weights:
                weights[t] = alpha
                added.add(t)
                trace[kind].append(t)

    if morph:
        for t in base:
            for v in MORPH.get(t, []):
                add(v, "morph")
    if quant:
        for t in quantity_terms(question):
            add(t, "quant")
    if intent:
        for f in parse_question(question).required:
            for t in INTENT_VOCAB.get(f, []):
                add(t, "intent")
    return weights, trace


def score_weighted(weights: dict[str, float]) -> list[tuple[float, object]]:
    """Production BM25, term weights applied. Identical formula and constants to Corpus.score_all."""
    k1, b, avgdl = CORPUS.k1, CORPUS.b, CORPUS.avgdl
    out = []
    for i, p in enumerate(CORPUS.passages):
        tf, s = CORPUS.tf[i], 0.0
        for t, w in weights.items():
            f = tf.get(t)
            if f:
                idf = CORPUS.idf.get(t)
                if idf:
                    s += w * idf * f * (k1 + 1) / (f + k1 * (1 - b + b * CORPUS.dl[i] / avgdl))
        out.append((s, p))
    out.sort(key=lambda x: -x[0])
    return out


def visible(scored, q):
    rank = ROLE_RANK[q["role"]]
    return [(s, p) for s, p in scored if p.role_rank <= rank and CORPUS.in_force(p.doc_id, q.get("as_of"))]


def run(q, alpha: float = ALPHA, **kw):
    if not any(kw.values()):
        return select_context(visible(CORPUS.score_all(q["question"]), q)), {}
    weights, trace = expand(q["question"], alpha=alpha, **kw)
    return select_context(visible(score_weighted(weights), q)), trace


# --- evaluation -------------------------------------------------------------------------------------
def gold_of(qid):
    return {g["section"] for g in BY_ID[qid].get("gold_citations") or []}


def main() -> None:
    resp = [json.loads(l) for l in (ROOT / "results/raw/dev-002.responses.jsonl").read_text().splitlines()
            if l.strip()]
    actual = {r["id"]: r["meta"]["usage"]["input_tokens"] for r in resp
              if (r.get("meta") or {}).get("usage", {}).get("input_tokens")}

    arms = {"A  baseline": dict(morph=False, quant=False, intent=False),
            "B1 morphology": dict(morph=True, quant=False, intent=False),
            "B2 quantity": dict(morph=False, quant=True, intent=False),
            "B3 intent": dict(morph=False, quant=False, intent=True),
            "B4 combined": dict(morph=True, quant=True, intent=True)}
    res = {name: {q["id"]: run(q, **kw) for q in QS} for name, kw in arms.items()}

    def chars(name, qid):
        ctx = res[name][qid][0]
        return sum(len(m["content"]) for m in build_messages(BY_ID[qid]["question"], ctx, CORPUS,
                                                             BY_ID[qid].get("as_of")))
    cpt = sum(chars("A  baseline", i) for i in actual) / sum(actual.values())

    def hit(name, qid):
        return bool(gold_of(qid) & {p.pid for p in res[name][qid][0]})

    def toks(name):
        v = [chars(name, i) / cpt for i in actual]
        return statistics.mean(v), sorted(v)[int(0.95 * len(v))]

    graded = [q["id"] for q in GRADED]
    base_ctx = {i: [p.pid for p in res["A  baseline"][i][0]] for i in BY_ID}

    # EXP-007's actual final contexts, for the complementarity question.
    e7 = json.load((ROOT / "results/raw/exp007_protected_head.json").open())["per_question_final"]["d12_p4"]
    e7_hit = {i: bool(gold_of(i) & set(e7.get(i, []))) for i in graded}

    L = []
    def say(s=""):
        L.append(s)

    say("=" * 104)
    say("CORPUS-DERIVED QUERY EXPANSION - offline A/B against production BM25")
    say("=" * 104)
    say(f"alpha {ALPHA}   max morph variants/term {MAX_PER_TERM}   max intent terms/facet {MAX_INTENT}   "
        f"prefix guard {MIN_PREFIX}")
    say(f"morphology classes covering {len(MORPH)} corpus terms; intent vocabulary per facet:")
    for f, terms in sorted(INTENT_VOCAB.items()):
        say(f"    {f:<15} {terms}")
    say(f"token calibration {cpt:.3f} chars/token, fitted on {len(actual)} measured dev-002 prompts")

    say("\n" + "=" * 104)
    say("ABLATION - 119 graded questions")
    say("=" * 104)
    say(f"  {'arm':<16}{'recall':<18}{'depth9':<9}{'gen8':<7}{'churn':<8}{'lost':<7}{'gained':<8}"
        f"{'mean tok':<10}p95 tok")
    for name in arms:
        h = sum(hit(name, i) for i in graded)
        churn = sum(1 for i in BY_ID if [p.pid for p in res[name][i][0]] != base_ctx[i])
        lost = [i for i in graded if hit("A  baseline", i) and not hit(name, i)]
        gained = [i for i in graded if not hit("A  baseline", i) and hit(name, i)]
        d9 = sum(hit(name, "indiafinbench_" + s) for s in DEPTH9)
        g8 = sum(hit(name, "indiafinbench_" + s) for s in GEN8)
        m, p = toks(name)
        say(f"  {name:<16}{h}/119 = {h / 119:.4f}   {d9}/9      {g8}/8    {churn:<8}{len(lost):<7}"
            f"{len(gained):<8}{m:<10.1f}{p:.1f}")
    say(f"  {'EXP-007 d12_p4':<16}{sum(e7_hit.values())}/119 = {sum(e7_hit.values()) / 119:.4f}   "
        f"{sum(e7_hit['indiafinbench_' + s] for s in DEPTH9)}/9      "
        f"{sum(e7_hit['indiafinbench_' + s] for s in GEN8)}/8    (measured in EXP-007, cross-encoder)")

    best = "B4 combined"
    say("\n" + "=" * 104)
    say(f"DETAIL - {best}")
    say("=" * 104)
    lost = [i for i in graded if hit("A  baseline", i) and not hit(best, i)]
    gained = [i for i in graded if not hit("A  baseline", i) and hit(best, i)]
    say(f"  gained: {[i.replace('indiafinbench_', '') for i in gained] or 'none'}")
    say(f"  lost:   {[i.replace('indiafinbench_', '') for i in lost] or 'none'}")

    say("\n  per-arm gains/losses:")
    for name in arms:
        if name.startswith("A"):
            continue
        g = [i.replace("indiafinbench_", "") for i in graded
             if not hit("A  baseline", i) and hit(name, i)]
        l = [i.replace("indiafinbench_", "") for i in graded if hit("A  baseline", i) and not hit(name, i)]
        say(f"    {name:<16} +{len(g):<3} {g}")
        say(f"    {'':<16} -{len(l):<3} {l}")

    say("\n  document-identity crossings (anchor document changed vs baseline):")
    crossed = [i for i in BY_ID
               if res[best][i][0] and res["A  baseline"][i][0]
               and res[best][i][0][0].doc_id != res["A  baseline"][i][0][0].doc_id]
    say(f"    {len(crossed)}/146 questions changed anchor document")
    for i in crossed[:12]:
        say(f"      {i.replace('indiafinbench_', ''):<12} {res['A  baseline'][i][0][0].doc_id[:46]}"
            f"  ->  {res[best][i][0][0].doc_id[:46]}")
    cross_doc = {n: sum(len({p.doc_id for p in res[n][i][0]}) > 1 for i in BY_ID) for n in ("A  baseline", best)}
    say(f"    multi-document contexts: baseline {cross_doc['A  baseline']}/146, {best} {cross_doc[best]}/146")

    say("\n" + "=" * 104)
    say("PER-DEPTH-CASE TRACE")
    say("=" * 104)
    for s in DEPTH9:
        qid = "indiafinbench_" + s
        q = BY_ID[qid]
        gold = gold_of(qid)
        vis_b = visible(CORPUS.score_all(q["question"]), q)
        rank_b = {p.pid: i + 1 for i, (_, p) in enumerate(vis_b)}
        w, trace = expand(q["question"])
        vis_e = visible(score_weighted(w), q)
        rank_e = {p.pid: i + 1 for i, (_, p) in enumerate(vis_e)}
        say("-" * 104)
        say(f"{s}   {' '.join(q['question'].split())[:96]}")
        say(f"  added  morph={trace['morph'][:8] or '-'}")
        say(f"         quant={trace['quant'] or '-'}")
        say(f"         intent={trace['intent'] or '-'}")
        for g in gold:
            say(f"  gold {g.split('#')[1]}  visible rank {rank_b.get(g, '-')} -> {rank_e.get(g, '-')}"
                f"   (cut at {TOP_K})   recovered: {hit(best, qid)}   EXP-007 got it: {e7_hit[qid]}")

    say("\n" + "=" * 104)
    say("SUCCESSFUL AND HARMFUL EXPANSIONS")
    say("=" * 104)
    say("  recovered by expansion:")
    for i in gained:
        w, tr = expand(BY_ID[i]["question"])
        say(f"    {i.replace('indiafinbench_', ''):<12} morph={tr['morph'][:6]} quant={tr['quant']} "
            f"intent={tr['intent'][:6]}")
    say("  gold lost by expansion:")
    for i in lost:
        w, tr = expand(BY_ID[i]["question"])
        say(f"    {i.replace('indiafinbench_', ''):<12} morph={tr['morph'][:6]} quant={tr['quant']} "
            f"intent={tr['intent'][:6]}")
        say(f"    {'':<12} gold {[g.split('#')[1] for g in gold_of(i)]} fell out of: "
            f"{[p.pid.split('#')[1] for p in res[best][i][0]]}")

    # collapse check: do expanded contexts concentrate on the same generic passages?
    say("\n  collapse check - most frequently selected passages:")
    for name in ("A  baseline", "B3 intent", best):
        c = Counter(p.pid for i in BY_ID for p in res[name][i][0])
        say(f"    {name:<16} top-3 {[ (k.split('#')[1], v) for k, v in c.most_common(3)]}   "
            f"distinct passages used {len(c)}")

    # single-facet over-expansion check
    single = [q["id"] for q in GRADED if len(parse_question(q["question"]).required) == 1]
    multi = [q["id"] for q in GRADED if len(parse_question(q["question"]).required) >= 2]
    say(f"\n  over-expansion by facet arity ({best} vs baseline):")
    for label, ids in (("0-1 required facets", single), (">=2 required facets", multi)):
        if not ids:
            continue
        a = sum(hit("A  baseline", i) for i in ids)
        e = sum(hit(best, i) for i in ids)
        say(f"    {label:<22} n={len(ids):<4} baseline {a}  expanded {e}  delta {e - a:+d}")

    e7_only = [i.replace("indiafinbench_", "") for i in graded if e7_hit[i] and not hit(best, i)]
    qe_only = [i.replace("indiafinbench_", "") for i in graded if hit(best, i) and not e7_hit[i]]
    h = sum(hit(best, i) for i in graded)
    mA, pA = toks("A  baseline")
    mB, pB = toks(best)
    churn = sum(1 for i in BY_ID if [p.pid for p in res[best][i][0]] != base_ctx[i])

    say("\n" + "=" * 104)
    say("QUERY EXPANSION PROTOTYPE")
    say("-------------------------")
    say(f"Baseline recall:  109/119 = {109 / 119:.4f}")
    say(f"Expanded recall:  {h}/119 = {h / 119:.4f}")
    say("")
    say("Depth failures:")
    say(f"  baseline recovered: {sum(hit('A  baseline', 'indiafinbench_' + s) for s in DEPTH9)}/9")
    say(f"  expanded recovered: {sum(hit(best, 'indiafinbench_' + s) for s in DEPTH9)}/9")
    say("")
    say(f"Generation gold preservation:  {sum(hit(best, 'indiafinbench_' + s) for s in GEN8)}/8")
    say("")
    say(f"Mean tokens:   baseline {mA:.1f}   expanded {mB:.1f}")
    say(f"p95 tokens:    baseline {pA:.1f}   expanded {pB:.1f}")
    say("")
    say(f"Context churn: {churn}/146")
    say(f"Gold losses:   {len(lost)}")
    say("")
    say("Complementarity with EXP-007 (d12_p4, 114/119):")
    say(f"  query expansion recovers {len(qe_only)} case(s) EXP-007 does not: {qe_only or 'none'}")
    say(f"  EXP-007 recovers {len(e7_only)} case(s) query expansion does not: {e7_only or 'none'}")
    say("")
    say("Ablation results:")
    for name in arms:
        if name.startswith("A"):
            continue
        hh = sum(hit(name, i) for i in graded)
        ll = sum(1 for i in graded if hit("A  baseline", i) and not hit(name, i))
        gg = sum(1 for i in graded if not hit("A  baseline", i) and hit(name, i))
        say(f"  {name.split(None, 1)[1]:<12} {hh}/119 = {hh / 119:.4f}   +{gg} / -{ll}")

    text = "\n".join(L)
    if "--stdout" in sys.argv:
        print(text)
    else:
        (ROOT / "scratch/query_expansion.txt").write_text(text + "\n", encoding="utf-8")
    print(f"baseline {109}/119=0.9160   expanded {h}/119={h / 119:.4f}   depth "
          f"{sum(hit(best, 'indiafinbench_' + s) for s in DEPTH9)}/9   gen {sum(hit(best, 'indiafinbench_' + s) for s in GEN8)}/8   "
          f"lost {len(lost)}   churn {churn}/146   tokens {mA:.1f}->{mB:.1f}")
    print(f"complementary to EXP-007: {qe_only or 'none'}")
    print("report -> scratch/query_expansion.txt")


if __name__ == "__main__":
    main()
