"""Corpus-derived structured evidence map over all 391 shipped passages. Offline, no API calls.

    .venv/bin/python scratch/evidence_map.py          # build + print coverage stats
    .venv/bin/python scratch/evidence_map.py --dump   # also write scratch/evidence_map.json

READ-ONLY over vendor/OP-05/corpus. Nothing is written into the corpus; the map is a sidecar and is
rebuilt from passage text on every run, so it cannot drift from the shipped bytes.

WHAT THIS IS NOT
    Not a question->answer or question->gold-passage table. No dev question, question id, gold
    citation or grader output is read by this module. Every facet is a function of one passage's own
    text plus its manifest row, so the same code produces the same map for a corpus nobody has seen.
    Not metadata boosting either: EXP-002 added document metadata into the BM25 index and moved
    recall by nothing. This extracts a different KIND of signal and matches it against the question's
    own intent rather than adding weight to the same lexical channel.

WHY THESE FACETS
    Read from the nine depth failures, three defects recur, and none of them is a vocabulary problem
    BM25 could fix with more weight:
      1. morphology - the question says "promoters"/"activities"/"restrictions", the passage says
         "promoted"/"activity"/"shall not". BM25 tokenises exact surface forms, so these never match.
      2. spelled-out quantities - NUM_010 asks for a date, the passage says "one hundred and twenty
         days". No digit appears in the gold at all.
      3. question intent - "for how long must records be kept", "are there any exceptions". The
         passage that carries a DURATION or a PROVISO is the answer; BM25 cannot tell a passage that
         states a period from one that merely mentions the same nouns.
    So a passage gets modality, duration, threshold, exception and eligibility facets, and a question
    gets the same facet vocabulary as REQUIREMENTS. Matching happens facet-to-facet.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "vendor/OP-05/corpus"

# --- number words ---------------------------------------------------------------------------------
UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
         "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
         "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
         "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100_000, "lakhs": 100_000,
          "crore": 10_000_000, "crores": 10_000_000, "million": 1_000_000, "billion": 1_000_000_000}
NUMWORD = set(UNITS) | set(SCALES) | {"and"}
PERIOD_UNITS = ("day", "month", "year", "week", "hour")


def words_to_number(words: list[str]) -> int | None:
    """'one hundred and twenty' -> 120. Returns None if the phrase carries no value."""
    total, current, seen = 0, 0, False
    for w in words:
        if w == "and":
            continue
        if w in UNITS:
            current += UNITS[w]
            seen = True
        elif w in SCALES:
            scale = SCALES[w]
            current = (current or 1) * scale
            if scale >= 1000:
                total += current
                current = 0
            seen = True
        else:
            return None
    return (total + current) if seen else None


# A period is a run of number words or digits immediately followed by a time unit. Anchored on the
# unit, never on a bare number, so a clause reference like "21(1)" is never read as a quantity.
RE_PERIOD = re.compile(
    r"\b((?:\d[\d,]*)|(?:(?:%s)(?:[\s-]+(?:%s))*))\s+(%s)s?\b"
    % ("|".join(NUMWORD), "|".join(NUMWORD), "|".join(PERIOD_UNITS)), re.I)
RE_PERCENT = re.compile(r"\b((?:\d+(?:\.\d+)?)|(?:%s)(?:[\s-]+(?:%s))*)\s*(?:%%|per\s*cent|percent)\b"
                        % ("|".join(NUMWORD), "|".join(NUMWORD)), re.I)
RE_MONEY = re.compile(r"\b((?:\d[\d,]*(?:\.\d+)?)|(?:%s)(?:[\s-]+(?:%s))*)\s*(crores?|lakhs?|thousand)\b"
                      % ("|".join(NUMWORD), "|".join(NUMWORD)), re.I)
RE_COUNT = re.compile(r"\b(?:more than|less than|exceed(?:s|ing)?|at least|not exceeding|up to|minimum of|"
                      r"maximum of)\s+((?:\d[\d,]*)|(?:%s)(?:[\s-]+(?:%s))*)"
                      % ("|".join(NUMWORD), "|".join(NUMWORD)), re.I)
RE_SECTION = re.compile(r"\b(?:Regulation|Reg\.|Rule|Clause|Paragraph|Para\.?|Section|Table)\s+"
                        r"\d+[A-Z]?(?:\s*\(\s*[0-9a-zA-Z]+\s*\))*", re.I)
RE_HEADING = re.compile(r"^\s*(?:#+\s*(?P<md>.+)|(?P<lettered>[A-Z]\.\s+[^.]{3,60})\.)", re.M)
RE_CLAUSE_LIST = re.compile(r"\(\s*[a-z]\s*\)")

# --- facet lexicons -------------------------------------------------------------------------------
# Passage-side cues. Every one of these is language the drafter used; nothing is inferred.
PASSAGE_CUES = {
    "prohibition": (r"shall not\b", r"\bno\s+\w+(?:\s+\w+){0,3}\s+shall\b", r"\bmay not\b", r"\bcannot\b",
                    r"\bprohibit", r"\bprecluded\b", r"\bdebarred\b", r"\bineligible\b",
                    r"\bnot be available\b", r"\bnot be eligible\b", r"\bshall not consider\b"),
    "obligation": (r"\bshall\b", r"\bmust\b", r"\bis required to\b", r"\bshall be required\b"),
    "permission": (r"\bmay\b", r"\bis permitted\b", r"\bis entitled\b", r"\bis allowed\b", r"\ballowed as\b"),
    "exception": (r"provided that\b", r"provided further\b", r"\bexcept\b", r"\bshall not apply\b",
                  r"nothing contained\b", r"\bexempt", r"\bexclud", r"\bunless\b", r"\bother than\b",
                  r"\bsave (?:as|that)\b", r"\bnotwithstanding\b"),
    "eligibility": (r"\beligib", r"\bqualif", r"\bcriteria\b", r"\bfollowing categories\b",
                    r"\bpromoted by\b", r"\bapplicant\b", r"\bregistration\b"),
    "recordkeeping": (r"\brecords?\b", r"\bbooks of account", r"\bpreserv", r"\bmaintain", r"\bretention\b",
                      r"\bdocuments\b"),
    "amendment": (r"\bsubstitut", r"\binsert", r"\bomitt?ed\b", r"\bamend", r"w\.e\.f\.", r"\bsupersed",
                  r"\bpre-\d{4}\b", r"\boriginal\b", r"\bwithdraw"),
}
# Question-side cues. Each maps to the passage facet it REQUIRES, not merely prefers.
QUESTION_CUES = {
    "duration": (r"how long\b", r"\bwhat period\b", r"\bminimum period\b", r"\blatest date\b",
                 r"\bearliest date\b", r"\bby what (?:latest )?date\b", r"\btime gap\b",
                 r"\bhow many (?:days|months|years|weeks)\b", r"\bwithin (?:how|what)\b",
                 r"\bdestroyed\b", r"\bpreserv", r"\bfor how\b"),
    "threshold": (r"\bmaximum\b", r"\bminimum\b", r"\blimit\b", r"\bthreshold\b", r"\bat least\b",
                  r"\bnot exceeding\b", r"\bhow much\b", r"\bwhat percentage\b", r"\bhow many\b",
                  r"\bceiling\b", r"\bcap\b", r"\bpercentages?\b", r"\bquantum\b"),
    "exception": (r"\bexception", r"\bexemption", r"\bexempt", r"\bexclud", r"\bineligible\b",
                  r"\bcarve[- ]out\b", r"\bdoes not apply\b", r"\bany other\b"),
    "prohibition": (r"\brestrict", r"\bprohibit", r"\bnot permitted\b", r"\bmay not\b", r"\bbarred\b",
                    r"\bcannot\b", r"\bshall not\b", r"\bexcluded from\b"),
    "eligibility": (r"\beligib", r"\bcategories of\b", r"\bwho (?:are|is|may)\b", r"\bqualif",
                    r"\bpromoters?\b", r"\bcriteria\b"),
    "recordkeeping": (r"\brecords?\b", r"\bbooks of account", r"\bdocuments\b", r"\bregisters?\b"),
}
PASSAGE_RE = {k: [re.compile(p, re.I) for p in v] for k, v in PASSAGE_CUES.items()}
QUESTION_RE = {k: [re.compile(p, re.I) for p in v] for k, v in QUESTION_CUES.items()}
# Facets a question can REQUIRE of a passage. obligation/permission are descriptive only - almost
# every regulatory passage has a "shall", so requiring one would discriminate nothing.
REQUIRABLE = ("duration", "threshold", "exception", "prohibition", "eligibility", "recordkeeping")

STOP = set("""a an the of to in on for by and or is are was were be been being as at with from that this these
those which what who whom whose when where how does do did under per its it their there than into any such
shall may must can will would should if not no upon""".split())


def stem(w: str) -> str:
    """Deliberately crude suffix stripping. The three morphology gaps in the depth failures are
    plural/participle/nominalisation pairs; a full stemmer would buy nothing here and adds a dependency."""
    for suf, repl in (("ies", "y"), ("ations", "ate"), ("ation", "ate"), ("ments", "ment"),
                      ("ities", "ity"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + repl
    return w


def stems(text: str) -> set[str]:
    return {stem(t) for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if t not in STOP and len(t) > 2}


def norm_quantity(raw: str) -> int | float | None:
    raw = raw.strip().lower().replace(",", "")
    if re.fullmatch(r"\d+(?:\.\d+)?", raw):
        return float(raw) if "." in raw else int(raw)
    return words_to_number(raw.replace("-", " ").split())


@dataclass
class Entry:
    """One passage's structured facets. Every field is derived from that passage's own text."""
    passage_id: str
    doc_id: str
    doc_title: str
    role: str
    effective_date: str
    ordinal: int
    heading: str | None
    section_refs: list[str] = field(default_factory=list)
    cross_refs: list[str] = field(default_factory=list)
    facets: list[str] = field(default_factory=list)
    durations: list[str] = field(default_factory=list)      # "5 year", "120 day"
    percentages: list[float] = field(default_factory=list)
    amounts: list[float] = field(default_factory=list)
    counts: list[float] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    clause_letters: int = 0
    topic_terms: list[str] = field(default_factory=list)     # distinctive stems (low doc frequency)
    stem_set: list[str] = field(default_factory=list)


def _periods(text: str) -> list[str]:
    out = []
    for qty, unit in RE_PERIOD.findall(text):
        v = norm_quantity(qty)
        if v is not None:
            s = f"{int(v)} {unit.lower()}"
            if s not in out:
                out.append(s)
    return out


def _quantities(text: str, rx: re.Pattern) -> list[float]:
    out = []
    for m in rx.finditer(text):
        v = norm_quantity(m.group(1))
        if v is not None and float(v) not in out:
            out.append(float(v))
    return out


def _amounts(text: str) -> list[float]:
    out = []
    for qty, scale in RE_MONEY.findall(text):
        v = norm_quantity(qty)
        if v is not None:
            val = float(v) * SCALES[scale.lower()]
            if val not in out:
                out.append(val)
    return out


def build(corpus_dir: Path = CORPUS) -> dict[str, Entry]:
    docs = {}
    for line in (corpus_dir / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            m = json.loads(line)
            docs[m["doc_id"]] = m

    # Entity vocabulary is derived, not hand-listed: the multi-word actor phrases the corpus itself
    # repeats. Anything appearing in at least three passages qualifies.
    raw = [json.loads(l) for l in (corpus_dir / "passages.jsonl").read_text(encoding="utf-8").splitlines()
           if l.strip()]
    phrase_df: Counter = Counter()
    for p in raw:
        words = re.findall(r"[a-z]+", p["text"].lower())
        grams = {" ".join(words[i:i + n]) for n in (2, 3) for i in range(len(words) - n + 1)}
        phrase_df.update(g for g in grams if not any(w in STOP for w in g.split()))
    vocab = {g for g, c in phrase_df.items() if c >= 3 and len(g) > 10}

    ordinals: Counter = Counter()
    entries: dict[str, Entry] = {}
    for p in raw:
        doc = docs.get(p["doc_id"])
        if doc is None:
            continue
        text = p["text"]
        low = text.lower()
        heading_m = RE_HEADING.search(text)
        heading = None
        if heading_m:
            heading = (heading_m.group("md") or heading_m.group("lettered") or "").strip() or None

        facets = [k for k, pats in PASSAGE_RE.items() if any(r.search(text) for r in pats)]
        durations = _periods(text)
        pcts = _quantities(text, RE_PERCENT)
        amts = _amounts(text)
        cnts = _quantities(text, RE_COUNT)
        if durations:
            facets.append("duration")
        if pcts or amts or cnts:
            facets.append("threshold")

        ents = sorted({g for g in vocab if g in low}, key=lambda g: (-len(g), g))[:12]
        secs = sorted({" ".join(s.split()) for s in RE_SECTION.findall(text)})
        ordinals[p["doc_id"]] += 1
        entries[p["passage_id"]] = Entry(
            passage_id=p["passage_id"], doc_id=p["doc_id"], doc_title=doc.get("title", ""),
            role=doc["role"], effective_date=doc["effective_date"], ordinal=ordinals[p["doc_id"]] - 1,
            heading=heading, section_refs=secs,
            cross_refs=sorted({s for s in secs if re.search(r"under\s+" + re.escape(s), text, re.I)}),
            facets=sorted(set(facets)), durations=durations, percentages=pcts, amounts=amts,
            counts=cnts, entities=ents, clause_letters=len(RE_CLAUSE_LIST.findall(text)),
            stem_set=sorted(stems(doc.get("title", "") + " " + text)))

    # topic terms = stems that are distinctive within the corpus (document frequency <= 10% of passages)
    df: Counter = Counter()
    for e in entries.values():
        df.update(e.stem_set)
    cap = max(2, len(entries) // 10)
    for e in entries.values():
        e.topic_terms = sorted((s for s in e.stem_set if df[s] <= cap), key=lambda s: (df[s], s))[:25]
    return entries


# --- question side --------------------------------------------------------------------------------
@dataclass
class Intent:
    required: list[str]
    stems: set[str]
    durations: list[str]
    section_refs: list[str]


def parse_question(question: str) -> Intent:
    """The same facet vocabulary, read off the question. No question id, no gold, no dev labels."""
    required = [k for k, pats in QUESTION_RE.items() if any(r.search(question) for r in pats)]
    return Intent(required=sorted(set(required) & set(REQUIRABLE)), stems=stems(question),
                  durations=_periods(question),
                  section_refs=sorted({" ".join(s.split()) for s in RE_SECTION.findall(question)}))


def map_score(intent: Intent, e: Entry) -> tuple[int, float]:
    """(facets satisfied, stem overlap). Ordering is lexicographic: a passage that answers the KIND of
    question asked outranks one that merely shares vocabulary."""
    cover = sum(1 for f in intent.required if f in e.facets)
    if intent.section_refs and any(s.lower() in {x.lower() for x in e.section_refs}
                                   for s in intent.section_refs):
        cover += 1
    overlap = len(intent.stems & set(e.stem_set)) / max(len(intent.stems), 1)
    return cover, round(overlap, 4)


def main() -> None:
    entries = build()
    print(f"evidence map: {len(entries)} passages, {len({e.doc_id for e in entries.values()})} documents")
    facet_df = Counter(f for e in entries.values() for f in e.facets)
    for f, c in facet_df.most_common():
        print(f"  {f:<15} {c:>4} passages ({c / len(entries):.1%})")
    print(f"  with durations    {sum(1 for e in entries.values() if e.durations):>4}")
    print(f"  with thresholds   {sum(1 for e in entries.values() if e.percentages or e.amounts or e.counts):>4}")
    print(f"  with section refs {sum(1 for e in entries.values() if e.section_refs):>4}")
    print(f"  mean topic terms  {sum(len(e.topic_terms) for e in entries.values()) / len(entries):.1f}")
    if "--dump" in sys.argv:
        out = ROOT / "scratch/evidence_map.json"
        out.write_text(json.dumps({k: asdict(v) for k, v in entries.items()}, indent=1), encoding="utf-8")
        print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
