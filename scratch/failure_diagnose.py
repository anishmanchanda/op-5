"""Forensic trace of the 21 dev-002 correctness failures. Offline, read-only, no API calls.

    .venv/bin/python scratch/failure_diagnose.py            # full 21-case report
    .venv/bin/python scratch/failure_diagnose.py --summary   # counts only

Reads only existing artifacts: vendor/OP-05/questions_dev.jsonl (gold), results/raw/dev-002.*,
and the shipped corpus. Retrieval and selection are recomputed with the CURRENT PRODUCTION code
(policybook.corpus / policybook.pipeline.select_context), unpatched, so what is printed is what the
production path does today. Nothing here diagnoses beyond what those artifacts state; where the
artifacts do not settle a cause, the case is marked OTHER/AMBIGUOUS and the evidence is shown.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from policybook.corpus import ROLE_RANK, Corpus              # noqa: E402
from policybook.pipeline import ANCHOR_K, TOP_K, select_context  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = ROOT / "vendor/OP-05/corpus"
QUESTIONS = ROOT / "vendor/OP-05/questions_dev.jsonl"
ANSWERS = ROOT / "results/raw/dev-002.answers.jsonl"
FAILURES = ROOT / "results/raw/dev-002.failure_analysis.json"

STATUSES = ["GOLD_NOT_RETRIEVED", "GOLD_RETRIEVED_NOT_SELECTED", "GOLD_SELECTED_GENERATION_FAILURE",
            "NUMERICAL_REASONING_FAILURE", "TEMPORAL_FAILURE", "OTHER/AMBIGUOUS"]

# Precedence is fixed and mechanical - first rule that fires wins. Retrieval outranks tags, because a
# numerical question whose evidence never reached the prompt failed at retrieval, not at arithmetic.
RULES = """  1. no gold citation in the question record                     -> OTHER/AMBIGUOUS
  2. a gold passage is absent from the visible in-force ranking   -> GOLD_NOT_RETRIEVED
     (filtered by role/temporal, or BM25 score 0 - no query term)
  3. gold visible but no gold passage in the selected context     -> GOLD_RETRIEVED_NOT_SELECTED
  4. gold in context, dev-002 refused anyway                      -> GOLD_SELECTED_GENERATION_FAILURE
  5. gold in context, answered, tagged numerical_reasoning        -> NUMERICAL_REASONING_FAILURE
  6. gold in context, answered, tagged temporal_reasoning         -> TEMPORAL_FAILURE
  7. gold in context, answered, otherwise                         -> GOLD_SELECTED_GENERATION_FAILURE"""

NUMERIC = re.compile(r"(?:(?:rs\.?|inr|₹|\$)\s*)?\d[\d,]*(?:\.\d+)?\s*(?:%|per cent|percent|crore|lakh|"
                     r"days?|months?|years?|times|bps)?", re.I)


def wrap(text: str, width: int = 100, indent: str = " " * 6) -> str:
    out, line = [], ""
    for word in (text or "").split():
        if len(line) + len(word) + 1 > width:
            out.append(indent + line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        out.append(indent + line)
    return "\n".join(out) or indent + "(empty)"


def operands(text: str) -> list[str]:
    """Numeric spans as they literally appear. No arithmetic is performed and no model is consulted."""
    seen = []
    for m in NUMERIC.finditer(text or ""):
        s = " ".join(m.group(0).split())
        if any(ch.isdigit() for ch in s) and s not in seen:
            seen.append(s)
    return seen


def main(summary_only: bool = False) -> None:
    corpus = Corpus(CORPUS_DIR)
    questions = {q["id"]: q for q in map(json.loads, filter(str.strip, QUESTIONS.read_text().splitlines()))}
    answers = {a["id"]: a for a in map(json.loads, filter(str.strip, ANSWERS.read_text().splitlines()))}
    failures = json.loads(FAILURES.read_text())

    counts = dict.fromkeys(STATUSES, 0)
    disagreements = []

    if not summary_only:
        print("=" * 110)
        print("dev-002 CORRECTNESS FAILURES - FORENSIC TRACE")
        print(f"corpus: {CORPUS_DIR.relative_to(ROOT)}   production TOP_K={TOP_K} ANCHOR_K={ANCHOR_K}"
              "   (no API calls, no production code modified)")
        print("classification precedence:")
        print(RULES)
        print("=" * 110)

    for n, fail in enumerate(failures, 1):
        qid = fail["id"]
        q = questions[qid]
        ans = answers.get(qid, {})
        role, as_of = q["role"], q.get("as_of")
        rank = ROLE_RANK[role]

        # --- recompute retrieval exactly as production does ------------------------------------
        scored = corpus.score_all(q["question"])
        global_rank = {p.pid: (i + 1, s) for i, (s, p) in enumerate(scored)}
        visible = [(s, p) for s, p in scored if p.role_rank <= rank and corpus.in_force(p.doc_id, as_of)]
        visible_rank = {p.pid: (i + 1, s) for i, (s, p) in enumerate(visible)}
        context = select_context(visible)
        context_pids = [p.pid for p in context]

        # anchor ranking = documents ordered by their best-scoring visible passage
        doc_order, seen_docs = [], set()
        for _, p in visible:
            if p.doc_id not in seen_docs:
                seen_docs.add(p.doc_id)
                doc_order.append(p.doc_id)
        anchor_doc = doc_order[0] if doc_order else None

        gold = q.get("gold_citations") or []
        gold_pids = [g["section"] for g in gold]
        gold_in_context = [pid for pid in gold_pids if pid in context_pids]
        gold_not_visible = [pid for pid in gold_pids if pid not in visible_rank
                            or visible_rank[pid][1] == 0.0]

        # --- mechanical status ------------------------------------------------------------------
        tags = q.get("tags", [])
        if not gold_pids:
            status = "OTHER/AMBIGUOUS"
        elif gold_not_visible:
            status = "GOLD_NOT_RETRIEVED"
        elif not gold_in_context:
            status = "GOLD_RETRIEVED_NOT_SELECTED"
        elif ans.get("status") != "answered":
            status = "GOLD_SELECTED_GENERATION_FAILURE"
        elif "numerical_reasoning" in tags:
            status = "NUMERICAL_REASONING_FAILURE"
        elif "temporal_reasoning" in tags:
            status = "TEMPORAL_FAILURE"
        else:
            status = "GOLD_SELECTED_GENERATION_FAILURE"
        counts[status] += 1

        if bool(gold_in_context) != bool(fail.get("gold_in_context")):
            disagreements.append((qid, bool(gold_in_context), bool(fail.get("gold_in_context"))))

        if summary_only:
            continue

        # --- report -----------------------------------------------------------------------------
        print(f"\n{'=' * 110}\n[{n}/21] {qid}    role={role}  as_of={as_of}  tags={','.join(tags)}")
        print(f"        expected={q['expected_status']}  dev-002={ans.get('status')}  route={fail.get('route')}")
        print("-" * 110)

        print("  QUESTION")
        print(wrap(q["question"]))
        print("\n  GOLD ANSWER")
        print(wrap(str(q.get("gold_answer", "(none recorded)"))))
        print("\n  dev-002 ANSWER")
        print(wrap(ans.get("answer", "(missing)")))
        cited = [f"{c['section']}" for c in ans.get("citations", [])]
        print(f"      cited: {', '.join(cited) if cited else '(none)'}")

        print("\n  GOLD EVIDENCE")
        for g in gold:
            pid, did = g["section"], g["doc_id"]
            gr = global_rank.get(pid)
            vr = visible_rank.get(pid)
            doc_rank = doc_order.index(did) + 1 if did in doc_order else None
            print(f"      passage {pid}")
            print(f"        doc          {did}")
            print(f"        BM25         global rank {gr[0]} / {len(scored)}, score {gr[1]:.4f}"
                  if gr else "        BM25         not scored")
            if vr:
                print(f"        visible rank {vr[0]} / {len(visible)} (after role+in-force filter), "
                      f"score {vr[1]:.4f}")
            else:
                why = []
                p = corpus.by_pid.get(pid)
                if p is None:
                    why.append("passage id not in corpus")
                else:
                    if p.role_rank > rank:
                        why.append(f"role {p.role_rank} > requester {rank}")
                    if not corpus.in_force(p.doc_id, as_of):
                        why.append(f"not in force on {as_of}")
                print(f"        visible rank ABSENT ({'; '.join(why) or 'unknown'})")
            print(f"        anchor rank  document ranks {doc_rank if doc_rank else 'n/a'} of "
                  f"{len(doc_order)} visible documents"
                  f"{'  <-- ANCHOR DOCUMENT' if doc_rank == 1 else ''}")
            print(f"        selected?    {'YES' if pid in context_pids else 'NO'}")

        print(f"\n  SELECTED CONTEXT ({len(context_pids)} passages, anchor doc = {anchor_doc})")
        for i, p in enumerate(context, 1):
            vr = visible_rank[p.pid]
            marks = []
            if p.pid in gold_pids:
                marks.append("GOLD")
            if p.doc_id == anchor_doc:
                marks.append("anchor")
            print(f"      [{i}] vis-rank {vr[0]:>3}  score {vr[1]:7.4f}  {p.pid}"
                  f"{'  <' + '/'.join(marks) + '>' if marks else ''}")

        if status == "GOLD_RETRIEVED_NOT_SELECTED":
            best_gold = min(visible_rank[pid][0] for pid in gold_pids if pid in visible_rank)
            displacers = [(i, p) for i, p in enumerate(context, 1) if visible_rank[p.pid][0] > best_gold]
            print(f"\n  WHAT DISPLACED THE GOLD (best gold visible rank = {best_gold}, "
                  f"context cut at {len(context)})")
            if displacers:
                for i, p in displacers:
                    print(f"      slot [{i}] vis-rank {visible_rank[p.pid][0]} (worse than gold) "
                          f"{p.pid}  doc={p.doc_id}"
                          f"{'  taken by the anchor rule' if p.doc_id == anchor_doc else ''}")
                    print(wrap(p.text[:400], indent=" " * 10))
            else:
                print(f"      No lower-ranked passage was promoted. The gold sits at visible rank "
                      f"{best_gold}, below the k={TOP_K} cut; every selected passage outranks it.")

        if gold_in_context:
            print("\n  GOLD EVIDENCE TEXT AS SUPPLIED TO THE MODEL")
            for pid in gold_in_context:
                print(f"      [{context_pids.index(pid) + 1}] {pid}")
                print(wrap(corpus.by_pid[pid].text, indent=" " * 10))

        if status == "NUMERICAL_REASONING_FAILURE":
            print("\n  NUMERIC SPANS (literal, from the reference data - no arithmetic performed)")
            print(f"      gold answer : {operands(str(q.get('gold_answer', ''))) or '(none)'}")
            for pid in gold_pids:
                p = corpus.by_pid.get(pid)
                if p:
                    print(f"      {pid}: {operands(p.text) or '(none)'}")
            print(f"      dev-002     : {operands(ans.get('answer', '')) or '(none)'}")

        print("\n  RECORDED FAILURE REASON (verbatim from dev-002.failure_analysis.json)")
        print(wrap(fail.get("reason", "(none)")))
        print(f"\n  MECHANICAL STATUS: {status}")

    if not summary_only:
        print("\n" + "=" * 110)

    print("\n21-CASE SUMMARY")
    print("----------------")
    print(f"GOLD_NOT_RETRIEVED:          {counts['GOLD_NOT_RETRIEVED']}")
    print(f"GOLD_RETRIEVED_NOT_SELECTED: {counts['GOLD_RETRIEVED_NOT_SELECTED']}")
    print(f"GOLD_SELECTED_GENERATION:    {counts['GOLD_SELECTED_GENERATION_FAILURE']}")
    print(f"NUMERICAL:                   {counts['NUMERICAL_REASONING_FAILURE']}")
    print(f"TEMPORAL:                    {counts['TEMPORAL_FAILURE']}")
    print(f"OTHER/AMBIGUOUS:             {counts['OTHER/AMBIGUOUS']}")
    print(f"                             {sum(counts.values())} total")

    if disagreements:
        print("\nWARNING - recomputed gold_in_context disagrees with the recorded artifact:")
        for qid, got, rec in disagreements:
            print(f"  {qid}: recomputed {got}, dev-002.failure_analysis.json says {rec}")
    else:
        print("\nRecomputed gold_in_context matches dev-002.failure_analysis.json for all 21 cases.")


if __name__ == "__main__":
    main(summary_only="--summary" in sys.argv)
