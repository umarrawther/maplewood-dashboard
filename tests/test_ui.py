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
    # Each class's term mark moved in the last refresh; Biology also got a new lab
    # and English a newly marked essay.
    assert tab_labels(window) == ["Functions (1 updated)", "Biology (2 updated)", "English (2 updated)"]
    assert "Alex Example" in window.title.text()
    assert f"{demo.HISTORY_LENGTH} saved refreshes" in window.status.text()


def test_lists_changes_since_previous_refresh(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    items = [window.changes.item(i).text() for i in range(window.changes.count())]
    assert "New mark in SBI3U1 - Biology: Lab 2: Enzymes: 17" in items
    assert "Changed in ENG3U1 - English: Essay Outline: (blank) -> 16" in items


def test_new_and_changed_rows_are_highlighted(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    biology = window.tabs.widget(1).table
    new_row = biology.rowCount() - 1
    assert biology.item(new_row, 0).text() == "Lab 2: Enzymes"
    assert biology.item(new_row, 0).background().color() == ROW_COLORS["new"]
    assert biology.item(0, 0).background().color() != ROW_COLORS["new"]
    english = window.tabs.widget(2).table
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
    assert storage.snapshot_count(conn, demo.STUDENT) == demo.HISTORY_LENGTH + 1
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
    functions = window.tabs.widget(0).table
    bold = {functions.item(r, 0).text(): functions.item(r, 0).font().bold() for r in range(functions.rowCount())}
    assert bold["Term 1"] is True
    assert bold["Unit 1 Test"] is False  # a real test, not a heading (old dashboard got this wrong)


def test_highlighted_rows_use_dark_text(qtbot, demo_db):
    from maplewood.ui import HIGHLIGHT_TEXT
    window = make_window(qtbot, demo_db)
    biology = window.tabs.widget(1).table
    assert biology.item(biology.rowCount() - 1, 0).foreground().color() == HIGHLIGHT_TEXT


# ---------- Step 7: auto-refresh, tray, notifications ----------

from maplewood import credentials  # noqa: E402
from maplewood.ui import notification_text  # noqa: E402


class FakeTray:
    """Stands in for the system tray (there isn't one on a test machine)."""
    def __init__(self):
        self.messages = []
    def isVisible(self):
        return True
    def showMessage(self, title, body, *args):
        self.messages.append((title, body))
    def setToolTip(self, text):
        pass
    def hide(self):
        pass


def test_auto_refresh_interval_comes_from_settings(qtbot, demo_db):
    credentials.set_setting("refresh_minutes", 15)
    window = make_window(qtbot, demo_db)
    assert window.timer.isActive() and window.timer.interval() == 15 * 60_000


def test_changing_interval_saves_it_and_zero_turns_it_off(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    window.auto_minutes.setValue(45)
    assert credentials.get_setting("refresh_minutes") == 45 and window.timer.interval() == 45 * 60_000
    window.auto_minutes.setValue(0)
    assert not window.timer.isActive() and window.auto_minutes.text() == "off"


def test_timer_tick_starts_an_automatic_refresh(qtbot, demo_db):
    window = make_window(qtbot, demo_db, demo.make_demo_refresh(demo_db))
    window.timer.timeout.emit()
    assert window.is_refreshing() and window._refresh_is_auto
    qtbot.waitUntil(lambda: not window.is_refreshing(), timeout=10_000)


def test_automatic_refresh_failure_never_pops_up(qtbot, demo_db, monkeypatch):
    shown = []
    monkeypatch.setattr("maplewood.ui.QMessageBox.warning", lambda *a: shown.append(a))

    def broken():
        raise scraper.NetworkError("Couldn't reach Maplewood.")

    window = make_window(qtbot, demo_db, broken)
    window.start_refresh(auto=True)
    qtbot.waitUntil(lambda: not window.is_refreshing(), timeout=5_000)
    assert shown == []
    assert "auto-refresh failed: Couldn't reach Maplewood." in window.status.text()


def test_automatic_refresh_without_login_skips_quietly(qtbot, demo_db, monkeypatch):
    opened = []
    monkeypatch.setattr("maplewood.ui.LoginDialog.exec", lambda self: opened.append(1) or 0)
    window = MainWindow(lambda: None, db_path=demo_db, student=demo.STUDENT, needs_login=True)
    qtbot.addWidget(window)
    window.start_refresh(auto=True)
    assert opened == [] and not window.is_refreshing()
    assert "no login saved" in window.status.text()


def test_new_mark_sends_a_notification(qtbot, demo_db):
    window = make_window(qtbot, demo_db, demo.make_demo_refresh(demo_db))
    window.tray = FakeTray()
    window.start_refresh(auto=True)
    qtbot.waitUntil(lambda: not window.is_refreshing(), timeout=10_000)
    assert len(window.tray.messages) == 1
    title, body = window.tray.messages[0]
    assert title == "New mark posted" and body.startswith("New mark in ")


def test_notifications_can_be_turned_off(qtbot, demo_db):
    window = make_window(qtbot, demo_db, demo.make_demo_refresh(demo_db))
    window.tray = FakeTray()
    window.notify_box.setChecked(False)
    assert credentials.get_setting("notifications") is False
    window.start_refresh()
    qtbot.waitUntil(lambda: not window.is_refreshing(), timeout=10_000)
    assert window.tray.messages == []


def test_notification_text_summarises_many_changes():
    changes = [storage.Change("new", "Math", f"Quiz {i}", new_mark="9") for i in range(5)]
    title, body = notification_text(changes)
    assert title == "5 marks updated"
    assert body.splitlines() == ["New mark in Math: Quiz 0: 9", "New mark in Math: Quiz 1: 9",
                                 "New mark in Math: Quiz 2: 9", "and 2 more"]


def test_closing_hides_to_tray_and_quit_really_quits(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    window.tray = FakeTray()
    window.show()
    window.close()
    assert window.isHidden() and window._told_about_tray  # still running in the tray
    assert window.tray.messages[0][0] == "Still checking"
    window._quitting = True
    assert window.close()


# ---------- Step 8: trend chart and final calculator ----------

def test_each_tab_has_a_trend_chart_from_history(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    functions = window.tabs.widget(0)
    assert len(functions.points) == demo.HISTORY_LENGTH
    marks = [v for _, v in functions.points]
    assert marks[0] != marks[-1]  # the demo mark moves over time
    assert functions.chart.plotItem.listDataItems()  # something was drawn


def test_calculator_starts_from_the_course_mark(qtbot, demo_db):
    window = make_window(qtbot, demo_db)
    tab = window.tabs.widget(0)
    assert tab.current.value() == pytest.approx(tab.average, abs=0.05)
    tab.current.setValue(84)
    tab.weight.setValue(30)
    tab.target.setValue(80)
    assert tab.result.text() == "You need 70.7% on the final to finish with 80%."
    tab.target.setValue(95)
    assert "isn't reachable" in tab.result.text()
