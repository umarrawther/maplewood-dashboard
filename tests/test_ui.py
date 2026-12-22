"""Tests for the window (ui.py) with made-up data and fake refresh functions.

Uses pytest-qt's `qtbot` to drive the window. Nothing here logs in or scrapes.
On a computer with no screen (like GitHub Actions) set QT_QPA_PLATFORM=offscreen.
"""

from datetime import datetime

import pytest

pytest.importorskip("pytestqt")

from maplewood import demo, scraper, storage  # noqa: E402
from maplewood.models import Assessment, Course, Snapshot  # noqa: E402
from maplewood.ui import ROW_COLORS, MainWindow  # noqa: E402


@pytest.fixture
def demo_db():
    return demo.make_demo_db()


def make_window(qtbot, db, refresh_fn=None, student=demo.STUDENT):
    window = MainWindow(refresh_fn or (lambda: None), db_path=db, student=student, needs_login=False)
    qtbot.addWidget(window)
    return window


def tab_labels(window):
    return [window.tabs.tabText(i) for i in range(window.tabs.count())]


def test_opens_with_saved_history(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    assert tab_labels(window) == ["Functions", "Biology (1 new)", "English (1 new)"]
    assert "Alex Example" in window.title.text()
    assert "2 saved refreshes" in window.status.text()


def test_lists_changes_since_previous_refresh(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    items = [window.changes.item(i).text() for i in range(window.changes.count())]
    assert "New mark in SBI3U1 - Biology: Lab 2: Enzymes: 17" in items
    assert "Changed in ENG3U1 - English: Essay Outline: (blank) -> 16" in items


def test_new_and_changed_rows_are_highlighted(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    biology = window.tabs.widget(1)
    new_row = biology.rowCount() - 1
    assert biology.item(new_row, 0).text() == "Lab 2: Enzymes"
    assert biology.item(new_row, 0).background().color() == ROW_COLORS["new"]
    assert biology.item(0, 0).background().color() != ROW_COLORS["new"]
    english = window.tabs.widget(2)
    assert english.item(2, 1).background().color() == ROW_COLORS["changed"]


def test_empty_database_says_so(qtbot, tmp_path):
    window = make_window(qtbot, tmp_path / "empty.db")
    assert window.tabs.count() == 0
    assert "No grades saved yet" in window.changes.item(0).text()


def test_refresh_runs_in_background_and_saves(qtbot, demo_db):
    window = make_window(qtbot, demo_db, demo.make_demo_refresh(demo_db))
    window.start_refresh()
    assert window.is_refreshing()
    assert not window.refresh_button.isEnabled()  # can't start a second one
    qtbot.waitUntil(lambda: not window.is_refreshing(), timeout=10_000)
    assert window.refresh_button.isEnabled()
    assert len(window.last_changes) == 1 and window.last_changes[0].kind == "new"
    conn = storage.open_db(demo_db)
    assert storage.snapshot_count(conn, demo.STUDENT) == 3
    conn.close()


def test_failed_refresh_shows_message_and_recovers(qtbot, demo_db, monkeypatch):
    shown = []
    monkeypatch.setattr("maplewood.ui.QMessageBox.warning", lambda *a: shown.append(a[2]))

    def broken():
        raise scraper.NetworkError("Couldn't reach Maplewood.")

    window = make_window(qtbot, demo_db, broken)
    window.start_refresh()
    qtbot.waitUntil(lambda: not window.is_refreshing(), timeout=5_000)
    assert shown == ["Couldn't reach Maplewood."]
    assert "refresh failed" in window.status.text()
    assert window.tabs.count() == 3  # old data still shown


def test_unexpected_error_does_not_crash_window(qtbot, demo_db, monkeypatch):
    shown = []
    monkeypatch.setattr("maplewood.ui.QMessageBox.warning", lambda *a: shown.append(a[2]))
    window = make_window(qtbot, demo_db, lambda: 1 / 0)
    window.start_refresh()
    qtbot.waitUntil(lambda: not window.is_refreshing(), timeout=5_000)
    assert shown and "ZeroDivisionError" in shown[0]


def test_first_refresh_into_empty_database(qtbot, tmp_path):
    snap = Snapshot(datetime(2027, 1, 5), [Course("ABC - Math", "", [Assessment("Quiz", "9", "Jan 4", "1", "10")])])
    window = make_window(qtbot, tmp_path / "new.db", lambda: snap, student=None)
    window.start_refresh()
    qtbot.waitUntil(lambda: not window.is_refreshing(), timeout=5_000)
    assert tab_labels(window) == ["Math"]
    assert "first saved refresh" in window.changes.item(0).text()


def test_only_summary_rows_are_bold(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    functions = window.tabs.widget(0)
    bold = {functions.item(r, 0).text(): functions.item(r, 0).font().bold() for r in range(functions.rowCount())}
    assert bold["Term 1"] is True
    assert bold["Unit 1 Test"] is False  # a real test, not a heading (old dashboard got this wrong)


def test_highlighted_rows_use_dark_text(qtbot, demo_db):
    from maplewood.ui import HIGHLIGHT_TEXT
    window = make_window(qtbot, demo_db)
    biology = window.tabs.widget(1)
    assert biology.item(biology.rowCount() - 1, 0).foreground().color() == HIGHLIGHT_TEXT
