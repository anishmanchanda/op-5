"""Experiment 1: deterministic structural metadata extraction from the 391 shipped passages.

READ-ONLY. Never writes to vendor/OP-05/corpus/. Output is a sidecar file only
(scratch/passage_metadata.json), keyed by passage_id, never merged into or replacing passages.jsonl.

Grounded in manual inspection of the raw text files first (see conversation), not assumed. Two
composite formats exist in this corpus:
  1. Explicit "Passage A:\n...\n\nPassage B:\n..." blocks (max 2 - no Passage C/D exists, checked).
  2. A single block with an inline bracketed/parenthetical amendment note, e.g.
     "Regulation 8 (pre-2024): <old text>. [Substituted by ... Regulations, 2024, w.e.f. 16-12-2024]:
     <new text>" - sometimes with 3+ chained w.e.f. dates in one passage (a regulation amended twice).
supersedes in manifest.jsonl is unused (0/34 docs) - all version relationships are passage-internal
prose, never document-level, in this dataset.
"""
import json
import re
from collections import Counter
from pathlib import Path

CORPUS = Path("vendor/OP-05/corpus")
passages = [json.loads(l) for l in (CORPUS / "passages.jsonl").read_text().splitlines() if l.strip()]
docs = {json.loads(l)["doc_id"]: json.loads(l) for l in (CORPUS / "manifest.jsonl").read_text().splitlines() if l.strip()}

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"

# Anchored on a keyword, never a freestanding number - the freestanding attempt in the first pass
# of this investigation caught a circular reference number ("21-02-067") as a false "date".
RE = {
    "regulation_refs": re.compile(r"Regulation\s+\d+[A-Z]?(?:\(\d+\))?(?:\([a-z]+\))?"),
    "paragraph_refs": re.compile(r"\bparagraph\s+\d+\b", re.I),
    "wef_date": re.compile(r"w\.?e\.?f\.?\s*(\d{1,2}[-/]\d{1,2}[-/]\d{4})"),
    "dated_date": re.compile(r"\bdated\s+(\d{1,2}\s+(?:%s)\s+\d{4})" % MONTHS),
    "version_keyword": re.compile(r"\b(substituted|inserted|omitted|amended|withdrawn|superseded)\b", re.I),
    "historical_label": re.compile(r"\(([^()]*\b(?:original|pre-\d{4})\b[^()]*)\)", re.I),
    "amendment_note_bracket": re.compile(r"\[([^\[\]]*\b(?:substitut|amend|insert|omit)[^\[\]]*)\]"),
    "amendment_note_paren": re.compile(r"\((as\s+(?:substitut|amend|insert)[^()]*)\)", re.I),
    "cross_ref": re.compile(r"\bunder\s+regulation\s+\d+[A-Z]?\b", re.I),
}


def ordinal(pid: str):
    m = re.search(r"#s(\d+)$", pid)
    return int(m.group(1)) if m else None


def doc_year(doc_id: str, title: str):
    m = re.search(r"\b(19|20)\d{2}\b", doc_id) or re.search(r"\b(19|20)\d{2}\b", title)
    return m.group(0) if m else None


results = {}
field_hits = Counter()
examples = {}
false_positive_notes = {
    "regulation_refs": "None observed in manual sampling - the format 'Regulation N(sub)(clause)' is used consistently for every SEBI-style citation.",
    "wef_dates_raw": "Clean when anchored to 'w.e.f.' - a freestanding date-shaped regex (tried first) caught a circular/reference number ('21-02-067' inside a document ID string) as a false date. Anchoring on the keyword removes this.",
    "historical_labels": "Label text varies ('original', 'original, 2013', 'pre-2020', 'pre-2024', 'Networth, pre-2024', 'pre-2020 Amendment') - the regex captures the whole parenthetical, so the caller must not assume a fixed sub-format, only that it names an amendment-year boundary.",
    "amendment_notes": "Overlaps with the historical-label regex on some passages (a passage can carry both an inline paren note on the old clause AND a bracket note introducing the new one) - not double-counted here, just noted as a coverage caveat.",
    "cross_refs": "Detects a REFERENCE to another regulation ('under regulation 23'), not a citable identifier for THIS passage - useful for a cross-reference graph, not for tagging what this passage itself is.",
}

for p in passages:
    text = p["text"]
    doc = docs.get(p["doc_id"], {})
    m = {
        "passage_id": p["passage_id"],
        "doc_id": p["doc_id"],
        "ordinal": ordinal(p["passage_id"]),
        "doc_title": doc.get("title"),
        "doc_year": doc_year(p["doc_id"], doc.get("title", "")),
        "doc_role": doc.get("role"),
        "doc_effective_date": doc.get("effective_date"),
        "regulation_refs": sorted(set(RE["regulation_refs"].findall(text))),
        "paragraph_refs": sorted(set(RE["paragraph_refs"].findall(text))),
        "wef_dates_raw": RE["wef_date"].findall(text),
        "dated_dates_raw": RE["dated_date"].findall(text),
        "version_keywords": sorted(set(k.lower() for k in RE["version_keyword"].findall(text))),
        "historical_labels": RE["historical_label"].findall(text),
        "amendment_notes": RE["amendment_note_bracket"].findall(text) + RE["amendment_note_paren"].findall(text),
        "has_passage_ab_split": "Passage A:" in text and "Passage B:" in text,
        "cross_refs": sorted(set(RE["cross_ref"].findall(text))),
    }
    results[p["passage_id"]] = m
    for field in ("regulation_refs", "paragraph_refs", "wef_dates_raw", "dated_dates_raw", "version_keywords",
                  "historical_labels", "amendment_notes", "cross_refs"):
        if m[field]:
            field_hits[field] += 1
            examples.setdefault(field, (p["passage_id"], m[field][0]))
    if m["has_passage_ab_split"]:
        field_hits["has_passage_ab_split"] += 1
        examples.setdefault("has_passage_ab_split", (p["passage_id"], "Passage A:/Passage B: both present"))

n = len(passages)
print(f"total passages: {n}\n")
print(f"{'field':22s} {'coverage':>14s}  example")
for field in ("regulation_refs", "paragraph_refs", "wef_dates_raw", "dated_dates_raw", "version_keywords",
              "historical_labels", "amendment_notes", "has_passage_ab_split", "cross_refs"):
    c = field_hits[field]
    ex = examples.get(field)
    print(f"{field:22s} {c:4d}/{n} ({c/n*100:5.1f}%)  [{ex[0] if ex else '-'}] {ex[1] if ex else ''!r}")

print("\nfree fields (from manifest/passage_id alone, 100% coverage, no regex needed):")
print("  passage_id, doc_id, ordinal, doc_title, doc_role, doc_effective_date")
print(f"\ndoc_year extractable for {sum(1 for m in results.values() if m['doc_year'])}/{n} passages "
      "(SEBI doc_ids embed a year; RBI doc_ids mostly do not - RBI relies on manifest effective_date instead)")

both_ab_and_inline = sum(1 for m in results.values() if m["has_passage_ab_split"] and m["amendment_notes"])
print(f"\npassages with BOTH an explicit Passage A/B split AND an inline amendment note: {both_ab_and_inline} "
      "(the two composite formats can co-occur in one passage)")

multi_wef = [m["passage_id"] for m in results.values() if len(m["wef_dates_raw"]) >= 2]
print(f"passages with 2+ w.e.f. dates (chained amendments, e.g. 2020 then 2025 on the same clause): {len(multi_wef)}")
print("  e.g.", multi_wef[:3])

print("\nfalse-positive / caveat notes:")
for k, v in false_positive_notes.items():
    print(f"  {k}: {v}")

Path("scratch/passage_metadata.json").write_text(json.dumps(results, indent=1))
print("\nsidecar written to scratch/passage_metadata.json (391 entries, never touches passages.jsonl)")
