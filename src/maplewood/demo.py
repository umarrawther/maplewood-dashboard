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


def make_demo_db() -> Path:
    """A temp database with two refreshes, so the window shows some highlighted changes."""
    path = Path(tempfile.mkdtemp(prefix="maplewood-demo-")) / "grades.db"
    conn = storage.open_db(path)
    t0 = datetime.now() - timedelta(days=2)
    storage.save_snapshot(conn, Snapshot(t0, _base_courses(), STUDENT))
    later = _base_courses()
    later[1].assessments.append(Assessment("Lab 2: Enzymes", "17", "Dec 15", "5", "20"))
    later[2].assessments[2] = Assessment("Essay Outline", "16", "Nov 2", "3", "20")
    storage.save_snapshot(conn, Snapshot(t0 + timedelta(days=1), later, STUDENT))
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
