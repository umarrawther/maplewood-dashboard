"""Saving refresh results: an SQLite database of every change.

Why SQLite: it's a whole database in one file, built into Python (no server,
nothing to install), and it can answer questions like "what was my Biology
mark two weeks ago?" that a single JSON file can't.

Where: grades.db sits next to the login settings in your user folder
(%APPDATA%\\maplewood-dashboard on Windows), not in the project, so grades
can never be committed to git by accident.

Tables:
    snapshots    one row per refresh that found something different
                 (taken_at, last_checked, student)
    assessments  every markbook row of that snapshot
                 (snapshot_id, course, item, mark, date, weight, out_of)

A refresh that finds nothing new doesn't add a snapshot; it only updates
last_checked on the latest one. So the table is a history of changes, and it
stays small even with auto-refresh every 30 minutes.

The window (ui.py) reads everything from here.
"""

import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .credentials import config_dir
from .models import Assessment, Course, Snapshot

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id           INTEGER PRIMARY KEY,
    taken_at     TEXT NOT NULL,        -- ISO time of the refresh that found this state
    last_checked TEXT NOT NULL,        -- last refresh that found the same state
    student      TEXT NOT NULL DEFAULT ''   -- '' for accounts with no student picker
);
CREATE TABLE IF NOT EXISTS assessments (
    id          INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    course      TEXT NOT NULL,
    position    INTEGER NOT NULL,      -- row order within the course's markbook
    item        TEXT NOT NULL,
    mark        TEXT NOT NULL,
    date        TEXT NOT NULL,
    weight      TEXT NOT NULL,
    out_of      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assessments_snapshot ON assessments(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_student ON snapshots(student, taken_at);
"""


def default_db_path() -> Path:
    return config_dir() / "grades.db"


def open_db(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path) if path else default_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    # user_version is a number SQLite keeps in the file for us. Checking it
    # lets a future version of the app upgrade an older database safely.
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    elif version > SCHEMA_VERSION:
        raise RuntimeError(f"{path} was made by a newer version of this app.")
    conn.commit()
    return conn


# ---------- Comparing two refreshes ----------

@dataclass
class Change:
    kind: str          # "new", "changed" or "removed"
    course: str
    item: str
    old_mark: str = ""
    new_mark: str = ""

    def __str__(self) -> str:
        if self.kind == "new":
            return f"New mark in {self.course}: {self.item}: {self.new_mark or '(blank)'}"
        if self.kind == "changed":
            return f"Changed in {self.course}: {self.item}: {self.old_mark or '(blank)'} -> {self.new_mark or '(blank)'}"
        return f"Removed from {self.course}: {self.item}"


def _keyed_rows(snapshot: Snapshot) -> dict[tuple, Assessment]:
    """Give every row a key that stays the same between refreshes.

    The key is (course, item, date, n), where n counts repeats: a markbook can
    list two rows with the same name and date (e.g. category headings), and
    without n the second would overwrite the first.
    """
    keyed, seen = {}, Counter()
    for course in snapshot.courses:
        for a in course.assessments:
            base = (course.name, a.item, a.date)
            keyed[base + (seen[base],)] = a
            seen[base] += 1
    return keyed


def diff(old: Snapshot | None, new: Snapshot) -> list[Change]:
    """What changed between two refreshes. With no previous refresh, nothing is 'new'."""
    if old is None:
        return []
    before, after = _keyed_rows(old), _keyed_rows(new)
    changes = []
    for key, a in after.items():
        course = key[0]
        if key not in before:
            changes.append(Change("new", course, a.item, new_mark=a.mark))
        elif before[key].mark != a.mark:
            changes.append(Change("changed", course, a.item, before[key].mark, a.mark))
    for key, a in before.items():
        if key not in after:
            changes.append(Change("removed", key[0], a.item, old_mark=a.mark))
    return changes


def row_status(old: Snapshot | None, new: Snapshot) -> dict[tuple[str, int], str]:
    """For highlighting: {(course name, row index in new): "new" or "changed"}."""
    if old is None:
        return {}
    before = _keyed_rows(old)
    status, seen = {}, Counter()
    for course in new.courses:
        for i, a in enumerate(course.assessments):
            base = (course.name, a.item, a.date)
            key = base + (seen[base],)
            seen[base] += 1
            if key not in before:
                status[(course.name, i)] = "new"
            elif before[key].mark != a.mark:
                status[(course.name, i)] = "changed"
    return status


def _same_content(a: Snapshot, b: Snapshot) -> bool:
    rows = lambda s: [(c.name, [tuple(vars(x).values()) for x in c.assessments]) for c in s.courses]
    return rows(a) == rows(b)


# ---------- Reading and writing ----------

def latest_snapshot(conn: sqlite3.Connection, student: str | None = None) -> Snapshot | None:
    row = conn.execute(
        "SELECT id, taken_at FROM snapshots WHERE student = ? ORDER BY taken_at DESC, id DESC LIMIT 1",
        (student or "",),
    ).fetchone()
    if row is None:
        return None
    return _load_snapshot(conn, row[0], row[1], student)


@dataclass
class History:
    """What the window needs: the latest state, the one before it, and when it was last checked."""
    latest: Snapshot | None
    previous: Snapshot | None
    last_checked: datetime | None
    count: int


def load_history(conn: sqlite3.Connection, student: str | None = None) -> History:
    rows = conn.execute(
        "SELECT id, taken_at, last_checked FROM snapshots WHERE student = ? "
        "ORDER BY taken_at DESC, id DESC LIMIT 2", (student or "",)
    ).fetchall()
    latest = _load_snapshot(conn, rows[0][0], rows[0][1], student) if rows else None
    previous = _load_snapshot(conn, rows[1][0], rows[1][1], student) if len(rows) > 1 else None
    last_checked = datetime.fromisoformat(rows[0][2]) if rows else None
    return History(latest, previous, last_checked, snapshot_count(conn, student))


def all_snapshots(conn: sqlite3.Connection, student: str | None = None) -> list[Snapshot]:
    """Every saved snapshot for this student, oldest first (for trend charts)."""
    rows = conn.execute(
        "SELECT id, taken_at FROM snapshots WHERE student = ? ORDER BY taken_at, id", (student or "",)
    ).fetchall()
    return [_load_snapshot(conn, sid, taken, student) for sid, taken in rows]


def students_with_history(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT DISTINCT student FROM snapshots ORDER BY student")]


def _load_snapshot(conn, snapshot_id: int, taken_at: str, student: str | None) -> Snapshot:
    courses: dict[str, Course] = {}
    for course, item, mark, date, weight, out_of in conn.execute(
        "SELECT course, item, mark, date, weight, out_of FROM assessments "
        "WHERE snapshot_id = ? ORDER BY id", (snapshot_id,)
    ):
        courses.setdefault(course, Course(name=course, link_text=""))
        courses[course].assessments.append(Assessment(item, mark, date, weight, out_of))
    return Snapshot(taken_at=datetime.fromisoformat(taken_at), courses=list(courses.values()),
                    student=student or None)


def save_snapshot(conn: sqlite3.Connection, snapshot: Snapshot) -> tuple[list[Change], bool]:
    """Record a refresh. Returns (changes since last time, whether a new snapshot was stored)."""
    previous = latest_snapshot(conn, snapshot.student)
    now = snapshot.taken_at.isoformat(timespec="seconds")
    changes = diff(previous, snapshot)

    with conn:  # one transaction: either all of this is saved, or none of it
        if previous is not None and _same_content(previous, snapshot):
            conn.execute(
                "UPDATE snapshots SET last_checked = ? WHERE id = "
                "(SELECT id FROM snapshots WHERE student = ? ORDER BY taken_at DESC, id DESC LIMIT 1)",
                (now, snapshot.student or ""),
            )
            return changes, False

        cur = conn.execute(
            "INSERT INTO snapshots (taken_at, last_checked, student) VALUES (?, ?, ?)",
            (now, now, snapshot.student or ""),
        )
        conn.executemany(
            "INSERT INTO assessments (snapshot_id, course, position, item, mark, date, weight, out_of) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (cur.lastrowid, c.name, i, a.item, a.mark, a.date, a.weight, a.out_of)
                for c in snapshot.courses
                for i, a in enumerate(c.assessments)
            ],
        )
    return changes, True


def snapshot_count(conn: sqlite3.Connection, student: str | None = None) -> int:
    return conn.execute("SELECT COUNT(*) FROM snapshots WHERE student = ?", (student or "",)).fetchone()[0]
