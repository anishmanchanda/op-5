"""Experiments 4 & 5: passage-level temporal validity, tested against REG_137 and REG_156 specifically.

READ-ONLY, OFFLINE, NO LLM CALLS. Does not modify passages.jsonl, does not re-chunk, does not touch
the citation unit (a full shipped passage stays the citation unit regardless of what this finds).

Two distinct signals are tested and reported separately, because they answer different questions:
  1. version_segment_boundary: can we locate WHERE inside a composite passage the old text ends and
     the new text begins? (the safe, segment-aware representation the task asked for)
  2. crude_whole_passage_exclusion: what happens if we (wrongly, deliberately, as a probe) suppress
     an ENTIRE passage when its only w.e.f. date postdates as_of? This is explicitly NOT the
     recommended design - a composite passage can carry valid pre-date text alongside the future
     note - but quantifying it tells us the ceiling/floor of a naive approach before rejecting it.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from policybook.corpus import ROLE_RANK, Corpus  # noqa: E402
from policybook.pipeline import select_context  # noqa: E402

corpus = Corpus("vendor/OP-05/corpus")
meta = json.load(open("scratch/passage_metadata.json"))
dev = [json.loads(l) for l in open("vendor/OP-05/questions_dev.jsonl") if l.strip()]
gold_of = {q["id"]: q for q in dev}

BOUNDARY_MARKERS = [
    re.compile(r"\[Prior to this amendment[^\]]*\]:"),
    re.compile(r"\[(?:Substituted|Amended|Inserted)[^\]]*w\.e\.f\.\s*\d{1,2}[-/]\d{1,2}[-/]\d{4}[^\]]*\]:"),
    re.compile(r"\n\nPassage B:\n"),
]


def find_boundary(text: str):
    """Character offset where the OLD segment ends / the NEW segment begins, if locatable."""
    for pat in BOUNDARY_MARKERS:
        m = pat.search(text)
        if m:
            return m.start(), m.group(0).strip()
    return None, None


def wef_iso(raw: str) -> str:
    d, m, y = re.split(r"[-/]", raw)
    return f"{y}-{int(m):02d}-{int(d):02d}"


print("=" * 100)
print("Experiment 4a: locating the version-segment boundary inside composite passages (never splitting the citation unit)")
print("=" * 100)
composite = [pid for pid, m in meta.items() if m["has_passage_ab_split"] or m["amendment_notes"]]
located = 0
for pid in composite:
    text = next(p.text for p in corpus.passages if p.pid == pid)
    offset, marker = find_boundary(text)
    if offset is not None:
        located += 1
print(f"boundary locatable via text marker: {located}/{len(composite)} composite passages")
print("(the remaining ones either have no clean marker phrase, or the amendment note is embedded")
print(" mid-sentence rather than at a clean split point - those need a human/LLM check, not regex)")

print("\nexample - REG_137's cited passage, boundary-located, NEVER re-chunked, citation unit unchanged:")
pid = "SEBI_2013_securities_and_exchange_board_of_india_investment_advis_071#s59639"
text = next(p.text for p in corpus.passages if p.pid == pid)
offset, marker = find_boundary(text)
print(f"  passage_id: {pid}")
print(f"  full text is still ONE citation unit (len={len(text)} chars) - unchanged")
print(f"  boundary marker found: {marker!r} at offset {offset}")
print(f"  segment A (up to boundary): {text[:offset].strip()[:150]}...")
print(f"  segment B (from boundary):  {text[offset:].strip()[:150]}...")
wef = meta[pid]["wef_dates_raw"]
print(f"  wef_dates_raw on this passage: {wef} -> segment B effective_from = {wef_iso(wef[0]) if wef else None}")
print("  --> proposed metadata (sidecar, passage NOT split):")
print(json.dumps({
    "passage_id": pid, "citation_unit": "unchanged - full passage text", "version_segments": [
        {"span": "text before boundary", "effective_until": wef_iso(wef[0]) if wef else None, "note": "pre-amendment text"},
        {"span": "text from boundary", "effective_from": wef_iso(wef[0]) if wef else None, "note": "as amended"}]}, indent=2))

print("\n" + "=" * 100)
print("Experiment 4b (probe, NOT the recommendation): crude whole-passage exclusion when wef_date > as_of")
print("=" * 100)


def crude_temporal_ok(pid: str, as_of: str) -> bool:
    m = meta.get(pid, {})
    wefs = [wef_iso(d) for d in m.get("wef_dates_raw", [])]
    if not wefs:
        return True  # no detected date -> nothing to suppress, matches current in_force() behaviour
    return not all(w > (as_of or "9999-99-99") for w in wefs)


ans_qs = [q for q in dev if q["expected_status"] == "answered"]
regressions = []
fixed = []
for q in ans_qs:
    role_rank = ROLE_RANK[q["role"]]
    scored = corpus.score_all(q["question"])
    visible = [(s, p) for s, p in scored if p.role_rank <= role_rank and corpus.in_force(p.doc_id, q.get("as_of"))]
    baseline_ctx = {p.pid for p in select_context(visible)}
    filtered = [(s, p) for s, p in visible if crude_temporal_ok(p.pid, q.get("as_of"))]
    new_ctx = {p.pid for p in select_context(filtered)}
    gold_secs = {c["section"] for c in q.get("gold_citations", [])}
    was_in, now_in = bool(gold_secs & baseline_ctx), bool(gold_secs & new_ctx)
    if was_in and not now_in:
        regressions.append(q["id"])
    if not was_in and now_in:
        fixed.append(q["id"])

print(f"questions where crude exclusion HELPS (gold now in context, wasn't before): {fixed}")
print(f"questions where crude exclusion HURTS (gold was in context, now excluded - a regression): {regressions}")

print("\n" + "=" * 100)
print("Experiment 5: REG_137 and REG_156 specifically")
print("=" * 100)
for qid, cited_pid in [("indiafinbench_REG_137", "SEBI_2013_securities_and_exchange_board_of_india_investment_advis_071#s59639"),
                        ("indiafinbench_REG_156", "SEBI_2012_securities_and_exchange_board_of_india_alternative_inve_072#s85569")]:
    q = gold_of[qid]
    print(f"\n{qid} | as_of={q['as_of']}")
    print("  GOLD:", q["gold_answer"][:200])
    m = meta[cited_pid]
    ok = crude_temporal_ok(cited_pid, q["as_of"])
    print(f"  cited passage wef_dates: {m['wef_dates_raw']}")
    print(f"  crude rule verdict: {'would SUPPRESS this passage' if not ok else 'would NOT suppress'}")
    same_doc_undated = [pid for pid, mm in meta.items() if mm["doc_id"] == m["doc_id"]
                        and not mm["wef_dates_raw"] and not mm["amendment_notes"]]
    print(f"  undated duplicate passages in same doc (fallback candidates): {len(same_doc_undated)}")
