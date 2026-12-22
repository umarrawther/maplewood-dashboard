"""Tests for grades.py: parsing marks, course averages, trends and the final-exam calculator."""

from datetime import datetime

import pytest

from maplewood.grades import course_average, needed_on_final, parse_percent, trend
from maplewood.models import Assessment, Course, Snapshot


@pytest.mark.parametrize("mark,out_of,expected", [
    ("41", "50", 82.0),
    ("18.5", "20", 92.5),
    ("18/20", "", 90.0),
    ("84%", "", 84.0),
    ("84.2 %", "", 84.2),
    ("84,5%", "", 84.5),       # comma decimal
    ("84", "", 84.0),          # bare number on a summary row
    ("", "20", None),          # not marked yet
    ("EXC", "20", None),       # excused
    ("INC", "", None),
    ("4-", "", None),          # Ontario level, not a percentage
    ("9", "0", None),          # bad "out of"
    ("150", "", None),         # bare number over 100 isn't a percentage
])
def test_parse_percent(mark, out_of, expected):
    result = parse_percent(mark, out_of)
    assert result == pytest.approx(expected) if expected is not None else result is None


def A(item, mark, date="Jan 1", weight="1", out_of="10"):
    return Assessment(item, mark, date, weight, out_of)


def test_average_uses_portal_summary_row_when_there_is_one():
    course = Course("Math", "", [A("Term 1", "84%", date="", weight="70", out_of=""), A("Quiz", "5")])
    assert course_average(course) == 84.0


def test_average_falls_back_to_weighted_items():
    course = Course("Math", "", [A("Quiz", "8", weight="1"), A("Test", "40", weight="3", out_of="50"),
                                 A("Excused", "EXC", weight="5"), A("Not marked", "", weight="5")])
    # (80*1 + 80*3) / 4 = 80; codes and blanks are skipped, not counted as 0
    assert course_average(course) == pytest.approx(80.0)


def test_average_is_none_with_nothing_marked():
    assert course_average(Course("Math", "", [A("Quiz", "")])) is None


def test_trend_is_oldest_first_and_skips_missing():
    def snap(day, pct):
        rows = [A("Term 1", pct, date="", out_of="")] if pct else []
        return Snapshot(datetime(2027, 1, day), [Course("Math", "", rows)])
    points = trend([snap(3, "85%"), snap(1, "80%"), snap(2, None)], "Math")
    assert points == [(datetime(2027, 1, 1), 80.0), (datetime(2027, 1, 3), 85.0)]


def test_needed_on_final_formula():
    # 84 now, final worth 30%, want 90: (90 - 84*0.7) / 0.3 = 104 -> not reachable
    r = needed_on_final(84, 30, 90)
    assert r.needed == pytest.approx(104.0) and not r.reachable and not r.already_safe
    r = needed_on_final(84, 30, 80)
    assert r.needed == pytest.approx(70.6667, abs=1e-3) and r.reachable
    assert "70.7%" in r.message(80)


def test_already_safe_when_target_is_low():
    r = needed_on_final(95, 30, 60)
    assert r.already_safe and "even with 0" in r.message(60)


@pytest.mark.parametrize("weight", [0, -5, 120])
def test_bad_final_weight(weight):
    with pytest.raises(ValueError):
        needed_on_final(80, weight, 90)
