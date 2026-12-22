"""Tests for the SQLite history in storage.py, using made-up marks and a temp database."""

from datetime import datetime, timedelta

import pytest

from maplewood import storage
from maplewood.models import Assessment, Course, Snapshot

T0 = datetime(2027, 1, 5, 9, 0)


def snap(marks: dict[str, list[tuple]], minutes=0, student=None) -> Snapshot:
    """Build a Snapshot from {course: [(item, mark, date), ...]}."""
    courses = [
        Course(name=c, link_text="Jan 5", assessments=[Assessment(i, m, d, "1", "10") for i, m, d in rows])
        for c, rows in marks.items()
    ]
    return Snapshot(taken_at=T0 + timedelta(minutes=minutes), courses=courses, student=student)


@pytest.fixture
def conn(tmp_path):
    c = storage.open_db(tmp_path / "grades.db")
    yield c
    c.close()


BASE = {"Math": [("Quiz 1", "8", "Jan 2")], "Art": [("Sketch", "9", "Jan 3")]}


def test_round_trip(conn):
    storage.save_snapshot(conn, snap(BASE))
    loaded = storage.latest_snapshot(conn)
    assert [(c.name, [(a.item, a.mark) for a in c.assessments]) for c in loaded.courses] == [
        ("Math", [("Quiz 1", "8")]), ("Art", [("Sketch", "9")])]
    assert loaded.taken_at == T0


def test_first_refresh_has_no_changes_but_is_stored(conn):
    changes, stored = storage.save_snapshot(conn, snap(BASE))
    assert (changes, stored) == ([], True)


def test_identical_refresh_only_updates_last_checked(conn):
    storage.save_snapshot(conn, snap(BASE))
    changes, stored = storage.save_snapshot(conn, snap(BASE, minutes=30))
    assert (changes, stored) == ([], False)
    assert storage.snapshot_count(conn) == 1
    last_checked = conn.execute("SELECT last_checked FROM snapshots").fetchone()[0]
    assert last_checked == (T0 + timedelta(minutes=30)).isoformat(timespec="seconds")


def test_new_changed_and_removed_marks(conn):
    storage.save_snapshot(conn, snap(BASE))
    later = {"Math": [("Quiz 1", "9", "Jan 2"), ("Quiz 2", "7", "Jan 9")], "Art": []}
    changes, stored = storage.save_snapshot(conn, snap(later, minutes=30))
    assert stored and storage.snapshot_count(conn) == 2
    assert {(c.kind, c.course, c.item, c.old_mark, c.new_mark) for c in changes} == {
        ("changed", "Math", "Quiz 1", "8", "9"),
        ("new", "Math", "Quiz 2", "", "7"),
        ("removed", "Art", "Sketch", "9", ""),
    }


def test_repeated_row_names_are_tracked_separately(conn):
    # Two rows with the same name and date (e.g. category headings) must not collide.
    storage.save_snapshot(conn, snap({"Bio": [("Term 1", "80%", ""), ("Term 1", "85%", "")]}))
    changes, _ = storage.save_snapshot(conn, snap({"Bio": [("Term 1", "80%", ""), ("Term 1", "90%", "")]}, 30))
    assert [(c.kind, c.old_mark, c.new_mark) for c in changes] == [("changed", "85%", "90%")]


def test_students_have_separate_histories(conn):
    storage.save_snapshot(conn, snap(BASE, student="Alex"))
    storage.save_snapshot(conn, snap({"Bio": [("Lab", "5", "Jan 4")]}, student="Sam"))
    assert storage.latest_snapshot(conn, "Alex").courses[0].name == "Math"
    assert storage.latest_snapshot(conn, "Sam").courses[0].name == "Bio"
    assert storage.latest_snapshot(conn) is None  # no-picker history is its own


def test_change_messages_are_readable():
    c = storage.Change("changed", "Math", "Quiz 1", "8", "9")
    assert str(c) == "Changed in Math: Quiz 1: 8 -> 9"


def test_schema_version_is_recorded(tmp_path):
    c = storage.open_db(tmp_path / "v.db")
    assert c.execute("PRAGMA user_version").fetchone()[0] == storage.SCHEMA_VERSION
    c.close()
    storage.open_db(tmp_path / "v.db").close()  # reopening an existing db works


def test_newer_database_is_refused(tmp_path):
    c = storage.open_db(tmp_path / "v.db")
    c.execute(f"PRAGMA user_version = {storage.SCHEMA_VERSION + 1}")
    c.commit()
    c.close()
    with pytest.raises(RuntimeError, match="newer version"):
        storage.open_db(tmp_path / "v.db")
