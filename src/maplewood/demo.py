"""Demo mode: the window with made-up students and marks.

    python -m maplewood --demo

Uses a throwaway database in a temp folder and never logs in, so it's safe
for screenshots, for trying the app without a Maplewood account, and for
testing the window without showing anyone's real grades. "Refresh now" posts
a new made-up mark after a short pause, so you can see highlighting work.
"""

import random
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import storage
from .models import Assessment, Course, Snapshot

STUDENT = "Alex Example"
HISTORY_LENGTH = 6  # saved refreshes in the demo database
# Term marks over the demo's six refreshes, so the trend charts have a shape.
TERM_MARKS = {"Functions": [78, 80, 79, 82, 84, 86], "Biology": [85, 86, 88, 87, 88, 90],
              "English": [74, 76, 75, 78, 79, 81]}


def _course(name, rows):
    return Course(name=name, link_text="", assessments=[Assessment(*r) for r in rows])


def _base_courses():
    return [
        _course("MCR3U1 - Functions", [
            ("Term 1", "84%", "", "70", ""),
            ("Unit 1 Test", "41", "Sep 26", "10", "50"),
            ("Quiz 1.1", "9", "Sep 15", "2", "10"),
            ("Quiz 1.2", "8", "Sep 19", "2", "10"),
            ("Unit 2 Test", "44", "Oct 24", "10", "50"),
        ]),
        _course("SBI3U1 - Biology", [
            ("Term 1", "88%", "", "70", ""),
            ("Lab 1: Microscopy", "18", "Sep 22", "5", "20"),
            ("Genetics Test", "43", "Oct 17", "10", "50"),
        ]),
        _course("ENG3U1 - English", [
            ("Term 1", "79%", "", "70", ""),
            ("Short Story", "31", "Oct 3", "5", "40"),
            ("Essay Outline", "", "Nov 2", "3", "20"),
        ]),
    ]


def _with_term_marks(courses, i):
    for course in courses:
        short = course.name.split(" - ", 1)[-1]
        course.assessments[0] = Assessment("Term 1", f"{TERM_MARKS[short][i]}%", "", "70", "")
    return courses


def make_demo_db() -> Path:
    """A temp database with six weekly refreshes, the last one adding a new mark and a changed one."""
    path = Path(tempfile.mkdtemp(prefix="maplewood-demo-")) / "grades.db"
    conn = storage.open_db(path)
    t0 = datetime.now() - timedelta(weeks=HISTORY_LENGTH)
    for i in range(HISTORY_LENGTH - 1):
        storage.save_snapshot(conn, Snapshot(t0 + timedelta(weeks=i), _with_term_marks(_base_courses(), i), STUDENT))
    last = _with_term_marks(_base_courses(), HISTORY_LENGTH - 1)
    # The last refresh also adds a Biology lab mark and marks the English essay.
    last[1].assessments.append(Assessment("Lab 2: Enzymes", "17", "Dec 15", "5", "20"))
    last[2].assessments[2] = Assessment("Essay Outline", "16", "Nov 2", "3", "20")
    storage.save_snapshot(conn, Snapshot(t0 + timedelta(weeks=HISTORY_LENGTH - 1), last, STUDENT))
    conn.close()
    return path


def make_demo_refresh(db_path: Path):
    """A refresh function that pretends to scrape and adds one new mark each time."""
    def refresh() -> Snapshot:
        time.sleep(1.5)  # long enough to see the window stay responsive
        conn = storage.open_db(db_path)
        try:
            latest = storage.latest_snapshot(conn, STUDENT)
        finally:
            conn.close()
        courses = latest.courses
        n = sum(len(c.assessments) for c in courses)
        random.choice(courses).assessments.append(
            Assessment(f"Quiz {n}", str(random.randint(6, 10)), datetime.now().strftime("%b %d"), "2", "10"))
        return Snapshot(datetime.now(), courses, STUDENT)
    return refresh
