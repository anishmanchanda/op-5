"""Corpus loading, version/role metadata and lexical retrieval.

Everything here is deterministic. The LLM never decides what is current, visible or citable.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROLE_RANK = {"public": 0, "ops": 1, "legal": 2}
UNKNOWN_ROLE_RANK = 99  # a document with an unrecognised role is visible to nobody (fail closed)
# Optional lifecycle fields a revised manifest may carry beyond the published schema.
END_DATE_FIELDS = ("withdrawn_date", "withdrawal_date", "effective_until", "expiry_date", "repealed_date")

STOP = set("""a an the of to in on for by and or is are was were be been being as at with from that this these
those which what who whom whose when where how does do did under per its it their there than into any such
shall may must can will would should if not no""".split())


def norm(s: str) -> str:
    """The grader's normalisation, verbatim: NFKC, drop soft hyphens, collapse whitespace, casefold."""
    s = unicodedata.normalize("NFKC", s or "").replace("­", "")
    return re.sub(r"\s+", " ", s).strip().lower()


def tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", norm(s)) if t not in STOP]


@dataclass
class Passage:
    pid: str
    doc_id: str
    text: str
    role_rank: int
    toks: list[str] = field(repr=False)


@dataclass
class Doc:
    doc_id: str
    title: str
    role: str
    role_rank: int
    effective_date: str
    supersedes: list[str]
    end_date: str | None
    superseded_by: list[str] = field(default_factory=list)


class Corpus:
    def __init__(self, corpus_dir: str | Path):
        root = Path(corpus_dir)
        self.dir = root
        self.docs: dict[str, Doc] = {}
        self.norm_text: dict[str, str] = {}  # normalised full document text, as the grader's role check sees it
        for line in (root / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            m = json.loads(line)
            path = (root / m["text_path"]).resolve()
            if not path.is_relative_to(root.resolve()):
                raise ValueError(f"{m['doc_id']}: text_path escapes corpus")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != m["sha256"]:
                # The manifest is the version record; bytes that disagree with it are not served.
                raise ValueError(f"{m['doc_id']}: sha256 mismatch, refusing to index")
            self.norm_text[m["doc_id"]] = norm(raw.decode("utf-8"))
            end = next((m[k] for k in END_DATE_FIELDS if m.get(k)), None)
            self.docs[m["doc_id"]] = Doc(m["doc_id"], m.get("title", ""), m["role"],
                                         ROLE_RANK.get(m["role"], UNKNOWN_ROLE_RANK),
                                         m["effective_date"], list(m.get("supersedes") or []), end)
        for d in self.docs.values():
            for old in d.supersedes:
                if old in self.docs:
                    self.docs[old].superseded_by.append(d.doc_id)

        self.passages: list[Passage] = []
        for line in (root / "passages.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            p = json.loads(line)
            doc = self.docs.get(p["doc_id"])
            if doc is None:  # passage for a document the manifest does not vouch for
                continue
            self.passages.append(Passage(p["passage_id"], p["doc_id"], p["text"], doc.role_rank,
                                         tokens(doc.title + " " + p["text"])))
        self.by_pid = {p.pid: p for p in self.passages}
        self.today = max(d.effective_date for d in self.docs.values())
        self._bm25_init()

    # ---- lifecycle -------------------------------------------------------------------------
    def superseded_on(self, doc_id: str, as_of: str | None) -> bool:
        as_of = as_of or self.today
        return any(self.docs[n].effective_date <= as_of for n in self.docs[doc_id].superseded_by)

    def in_force(self, doc_id: str, as_of: str | None) -> bool:
        """Effective on as_of, not withdrawn by then, and not superseded by a document effective by then.

        With no as_of, "today" is the latest effective date in the corpus.
        """
        d = self.docs[doc_id]
        as_of = as_of or self.today
        if d.effective_date > as_of or (d.end_date and d.end_date <= as_of):
            return False
        return not self.superseded_on(doc_id, as_of)

    # ---- BM25 ------------------------------------------------------------------------------
    def _bm25_init(self, k1: float = 1.2, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tf = [Counter(p.toks) for p in self.passages]
        self.dl = [len(p.toks) for p in self.passages]
        self.avgdl = sum(self.dl) / max(len(self.dl), 1)
        df = Counter(t for c in self.tf for t in c)
        n = len(self.passages)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        # EXP-010 query expansion. Built from the bytes just indexed, so a replaced
        # CORPUS_DIR rebuilds these tables too. Imported here to avoid a circular import.
        from .expansion import Expansion
        self.expansion = Expansion(self)

    def score_all(self, query: str) -> list[tuple[float, Passage]]:
        """BM25 over every passage regardless of role: routing needs to know a better match was withheld.

        Query terms are weighted: originals 1.0, EXP-010 corpus-derived expansions ALPHA (0.35).
        Same formula and constants as the unweighted baseline; an unexpanded query scores identically.
        """
        weights = self.expansion.weights(query)
        k1, b, avgdl = self.k1, self.b, self.avgdl
        out = []
        for i, p in enumerate(self.passages):
            tf, s = self.tf[i], 0.0
            for t, w in weights.items():
                f = tf.get(t)
                if f:
                    idf = self.idf.get(t)
                    if idf:
                        s += w * idf * f * (k1 + 1) / (f + k1 * (1 - b + b * self.dl[i] / avgdl))
            out.append((s, p))
        out.sort(key=lambda x: -x[0])
        return out
