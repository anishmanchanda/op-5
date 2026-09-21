"""Quantity-expansion guard. Offline, no API, no corpus mutation.

    .venv/bin/python scratch/test_query_expansion.py

Deliberately outside tests/ - this is experiment scaffolding, not part of the committed suite.
Asserts the false positive is gone AND that real quantities still expand both ways.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scratch.query_expansion import quantity_terms  # noqa: E402


def check(question, must_have=(), must_not=()):
    got = quantity_terms(question)
    for t in must_have:
        assert t in got, f"{question!r}: expected {t!r} in {got}"
    for t in must_not:
        assert t not in got, f"{question!r}: {t!r} should not be expanded, got {got}"
    return got


CASES = [
    # --- the bug: a year naming a document is not a quantity ---------------------------------------
    ("Under SEBI (CRA) Regulations, 1999, what records must be kept?",
     (), ("one", "thousand", "nine", "hundred", "ninety")),
    ("Under the RBI SFB Dividend Directions 2026, what is the maximum dividend?",
     (), ("two", "thousand", "twenty", "six")),
    ("Under SEBI LODR Regulations 2015, by what date must the second board meeting be held?",
     (), ("two", "thousand", "fifteen")),
    # a year-shaped number that IS used as a quantity still expands
    ("A penalty accrues for 1999 days after default.", ("one", "thousand", "nine", "hundred", "ninety"), ()),
    ("a sum of 2015 rupees", ("two", "thousand", "fifteen"), ()),

    # --- durations, both directions ----------------------------------------------------------------
    ("what is the 120 days limit", ("one", "hundred", "twenty"), ("zero",)),
    ("a maximum time gap of one hundred and twenty days", ("120",), ()),
    ("records preserved for 5 years", ("five",), ()),
    ("preserved for a minimum period of five years", ("5",), ()),
    ("within 3 months of closure", ("three",), ()),

    # --- money and percentages ---------------------------------------------------------------------
    ("not exceeding 75% of the PAT", ("seventy", "five"), ()),
    ("holds 10 per cent or more shareholding", ("ten",), ()),
    ("an investment of one crore rupees", ("10000000",), ()),
    ("more than 300 clients", ("three", "hundred"), ("zero",)),

    # --- mixed: the year is skipped, the real quantity is not ---------------------------------------
    ("Under SEBI IA Regulations, 2013, records are kept for 5 years",
     ("five",), ("two", "thirteen")),
]

if __name__ == "__main__":
    for q, have, nope in CASES:
        got = check(q, have, nope)
        print(f"  ok  {q[:62]:<64} -> {got}")
    print(f"\n{len(CASES)} quantity-expansion cases pass")
