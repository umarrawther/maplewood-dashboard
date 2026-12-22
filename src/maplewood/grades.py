"""Turning markbook text into numbers: percentages, course averages, trends,
and what you need on the final.

Maplewood shows marks as text in a few shapes:
    "41" with Out of "50"     -> 82.0
    "18/20"                   -> 90.0
    "84%" or "84.2 %"         -> 84.0 / 84.2
    ""  (not marked yet)      -> None
    "EXC", "INC", "M", "4-"   -> None (excused, incomplete, missing, levels)
Anything that isn't clearly a number is skipped rather than guessed, so a
code never turns into a fake 0 that drags an average down.
"""

import re
from dataclasses import dataclass
from datetime import datetime

from .models import Assessment, Course, Snapshot

_NUM = r"(\d+(?:\.\d+)?)"
_PERCENT = re.compile(rf"^{_NUM}\s*%$")
_FRACTION = re.compile(rf"^{_NUM}\s*/\s*{_NUM}$")
_NUMBER = re.compile(rf"^{_NUM}$")


def _number(text: str) -> float | None:
    m = _NUMBER.match(text.strip().replace(",", "."))
    return float(m.group(1)) if m else None


def parse_percent(mark: str, out_of: str = "") -> float | None:
    """A mark as a percentage, or None if it isn't a number."""
    text = mark.strip().replace(",", ".")
    if not text:
        return None
    if m := _PERCENT.match(text):
        return float(m.group(1))
    if m := _FRACTION.match(text):
        top, bottom = float(m.group(1)), float(m.group(2))
        return top / bottom * 100 if bottom > 0 else None
    if (value := _number(text)) is not None:
        total = _number(out_of)
        if total:
            return value / total * 100
        # A bare number with no "out of" is only safe to read as a percentage
        # on a summary row, where Maplewood shows the term mark.
        return value if 0 <= value <= 100 and not out_of.strip() else None
    return None


def is_summary(a: Assessment) -> bool:
    """Term and category totals: no date and no "out of"."""
    return not a.date.strip() and not a.out_of.strip()


def course_average(course: Course) -> float | None:
    """The course mark.

    If the markbook has a summary row with a percentage (like "Term 1: 84%"),
    that's the portal's own calculation, so use it. Otherwise fall back to a
    weighted average of the marked items (weight 1 when the weight is blank).
    """
    for a in course.assessments:
        if is_summary(a) and (pct := parse_percent(a.mark)) is not None:
            return pct
    total = weight_sum = 0.0
    for a in course.assessments:
        if is_summary(a):
            continue
        pct = parse_percent(a.mark, a.out_of)
        if pct is None:
            continue
        weight = _number(a.weight)
        weight = 1.0 if weight is None else weight
        total += pct * weight
        weight_sum += weight
    return total / weight_sum if weight_sum > 0 else None


def trend(snapshots: list[Snapshot], course_name: str) -> list[tuple[datetime, float]]:
    """(time, course mark) for every saved refresh that has this course, oldest first."""
    points = []
    for snap in sorted(snapshots, key=lambda s: s.taken_at):
        course = next((c for c in snap.courses if c.name == course_name), None)
        if course and (avg := course_average(course)) is not None:
            points.append((snap.taken_at, avg))
    return points


@dataclass
class FinalNeeded:
    needed: float     # percent needed on the final
    reachable: bool   # False if it's over 100
    already_safe: bool  # True if even 0 on the final reaches the target

    def message(self, target: float) -> str:
        if self.already_safe:
            return f"You'll finish at or above {target:g}% even with 0 on the final."
        if not self.reachable:
            return f"You'd need {self.needed:.1f}% on the final, so {target:g}% isn't reachable."
        return f"You need {self.needed:.1f}% on the final to finish with {target:g}%."


def needed_on_final(current: float, final_weight_pct: float, target: float) -> FinalNeeded:
    """What you need on the final to finish with `target`.

    final mark = current * (1 - w) + final * w, where w is the final's weight.
    Solving for the final exam mark:  final = (target - current * (1 - w)) / w
    """
    w = final_weight_pct / 100
    if not 0 < w <= 1:
        raise ValueError("The final's weight must be between 0 and 100%.")
    needed = (target - current * (1 - w)) / w
    return FinalNeeded(needed=needed, reachable=needed <= 100, already_safe=needed <= 0)
