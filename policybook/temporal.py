"""Deterministic version-segment annotation for composite passages. Isolated and revertible.

A shipped passage often carries two versions of the same rule in one citation unit, e.g.

    Regulation 13(e) (as amended w.e.f. 25-11-2025 ...): <new text>
    [Prior to this amendment, per the 2020 version]: <old text>

The passage stays the citation unit and is never split, re-chunked or filtered out on a date - a
question that asks about the historical version needs that same passage. What this module does is
narrow: when a passage names an amendment date LATER than the request's as_of, it produces one
short factual line telling the model which part of that passage is not yet in force on that date.

Nothing here invents a date or a relationship. If the boundary or its orientation cannot be read
directly from the text, no annotation is produced.

STATUS: REJECTED EXPERIMENT, OFF BY DEFAULT. The A/B on the full dev split (dev-002 baseline vs
dev-003 experiment, 2026-09-19) fixed neither targeted failure, left pooled correctness unchanged at
0.8235, and cost 0.027 of citation support. Kept as evidence, not as production behaviour. See
EXPERIMENT_LOG.md (EXP-003). Enable only to reproduce that run: TEMPORAL_ANNOTATION=1.
"""
from __future__ import annotations

import os
import re

# Each marker also fixes which SIDE of the boundary is the later version. This is not cosmetic:
# "[Prior to this amendment]:" puts the newer text FIRST, while "[Substituted ... w.e.f. X]:" and
# "Passage B:" put it SECOND. Encoding it backwards would mislead the model about which rule applies.
MARKERS = [
    (re.compile(r"\[Prior to this amendment[^\]]*\]:"), "before"),
    (re.compile(r"\[(?:Substituted|Amended|Inserted)[^\]]*w\.?e\.?f\.?\s*\d{1,2}[-/]\d{1,2}[-/]\d{4}[^\]]*\]:"), "after"),
    (re.compile(r"\n\nPassage B:\s*\n"), "after"),
]
WEF = re.compile(r"w\.?e\.?f\.?\s*(\d{1,2})[-/](\d{1,2})[-/](\d{4})")  # keyword-anchored only


def wef_dates(text: str) -> list[str]:
    """ISO dates introduced by 'w.e.f.'. A bare date-shaped number is never treated as a date:
    reference numbers such as 'R.ACC.REC.118/21-02-067/2025-26' would otherwise parse as one."""
    out = []
    for d, m, y in WEF.findall(text):
        if 1 <= int(d) <= 31 and 1 <= int(m) <= 12:
            out.append(f"{y}-{int(m):02d}-{int(d):02d}")
    return out


def segment(text: str) -> tuple[str, str] | None:
    """(iso_date, later_side) for a readable two-version passage, else None."""
    dates = wef_dates(text)
    if len(dates) != 1:
        return None  # no date, or chained amendments - too ambiguous to describe in one line
    for pattern, later_side in MARKERS:
        if pattern.search(text):
            return dates[0], later_side
    return None


def annotate(text: str, as_of: str | None) -> str | None:
    """One deterministic line when part of this passage takes effect after as_of, else None."""
    if not as_of or os.environ.get("TEMPORAL_ANNOTATION", "0") != "1":
        return None
    seg = segment(text)
    if not seg:
        return None
    date, later_side = seg
    if date <= as_of:
        return None  # already in force on the question date - nothing to warn about
    where = "The first part of this passage" if later_side == "before" else "The later part of this passage"
    return (f"[Version note: {where} states the rule as amended with effect from {date}, "
            f"which is after the question date {as_of}. The other part states the rule in force on {as_of}.]")
