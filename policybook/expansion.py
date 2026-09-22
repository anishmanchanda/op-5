"""EXP-010 corpus-derived query expansion, alpha=0.35.

Promoted verbatim from scratch/query_expansion.py. The experiment's evaluation harness, its
dev-question and failure-analysis loads and its module-level Corpus are removed: none of them is
reachable from expand(). The two lookup tables are built from the corpus the service actually
indexed, so replacing CORPUS_DIR rebuilds them (the freshness contract requires the index to be
rebuilt from the supplied bytes at every start).

Derived from corpus bytes only - no question ids, gold citations, grader labels or answers.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from .corpus import tokens
from .facets import SCALES, UNITS, build, parse_question, words_to_number


ALPHA = 0.35          # weight of an added term relative to an original question term
MAX_PER_TERM = 3      # morphology variants added per original token
MAX_INTENT = 5        # intent terms added per required facet
MIN_PREFIX = 5        # shared prefix required before two words count as the same morphological class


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


def morphology_classes(corpus) -> dict[str, list[str]]:
    """corpus word -> other corpus words in its morphological class. Purely a property of the corpus."""
    vocab: Counter = Counter()
    for p in corpus.passages:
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
def intent_vocab(corpus, MAP) -> dict[str, list[str]]:
    """Per facet, the terms most over-represented in facet-bearing passages. Corpus-derived, no labels."""
    facets = sorted({f for e in MAP.values() for f in e.facets})
    inside: dict[str, Counter] = {f: Counter() for f in facets}
    outside: dict[str, Counter] = {f: Counter() for f in facets}
    for pid, e in MAP.items():
        toks = set(corpus.by_pid[pid].toks)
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




# --- expansion + weighted BM25 ---------------------------------------------------------------------
def expand(question: str, MORPH, INTENT_VOCAB, morph=True, quant=True, intent=True,
           alpha: float = ALPHA) -> tuple[dict[str, float], dict]:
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


class Expansion:
    """The corpus-derived tables, built once per indexed corpus."""

    def __init__(self, corpus) -> None:
        self.morph = morphology_classes(corpus)
        self.intent = intent_vocab(corpus, build(corpus.dir))

    def weights(self, question: str, alpha: float = ALPHA) -> dict[str, float]:
        w, _ = expand(question, self.morph, self.intent, alpha=alpha)
        return w
