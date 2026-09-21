"""Deterministic 20-question benchmark subset. No gold text is used to choose - only tags,
expected_status, role and citation count, all of which are structural metadata, plus the six
question ids the brief names. Sorting by id makes the result reproducible."""
import json, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
ROWS = {r["id"]: r for r in map(json.loads, open(ROOT / "vendor/OP-05/questions_dev.jsonl"))}

MANDATED = ["NUM_009", "NUM_010", "NUM_108", "NUM_132", "REG_120", "TMP_049"]
PICK = [f"indiafinbench_{s}" for s in MANDATED]
missing = [i for i in PICK if i not in ROWS]
assert not missing, f"mandated ids absent: {missing}"

def take(n, pred):
    for qid in sorted(ROWS):
        if len(PICK) >= 20 or n <= 0:
            return
        if qid in PICK:
            continue
        if pred(ROWS[qid]):
            PICK.append(qid); n -= 1

tag = lambda r, t: t in r["tags"]
# order matters: scarce strata first, so a 20-slot budget cannot starve them
take(2, lambda r: r["expected_status"] == "not_in_corpus")                       # OOC refusal
take(2, lambda r: r["expected_status"] == "not_permitted" and r["role"] == "public")  # RBAC
take(1, lambda r: r["expected_status"] == "not_permitted" and r["role"] == "ops")
take(2, lambda r: tag(r, "contradiction_detection"))
take(2, lambda r: tag(r, "temporal_reasoning"))
take(2, lambda r: tag(r, "numerical_reasoning"))
# No "citation-heavy" stratum exists to sample: every answerable dev question has exactly one
# gold citation (119 with 1, 27 with 0). Citation adherence is therefore measured on all answered items.
take(1, lambda r: tag(r, "internal_policy"))
take(11, lambda r: r["expected_status"] == "answered" and tag(r, "regulatory_interpretation"))
assert len(PICK) == 20, len(PICK)

if __name__ == "__main__":
    out = ROOT / "results/raw/model-benchmark/bench20.jsonl"
    out.write_text("".join(json.dumps(ROWS[q]) + "\n" for q in PICK))
    print(f"{len(PICK)} questions -> {out.relative_to(ROOT)}\n")
    for q in PICK:
        r = ROWS[q]
        print(f"  {q:34} {r['role']:6} {r['expected_status']:14} cites={len(r.get('gold_citations') or []):1} {','.join(r['tags'])}")
