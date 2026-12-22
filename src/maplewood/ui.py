"""The desktop window (PyQt6). Replaces the old dashboard.py.

Design:
  - The window reads from the SQLite history, so it opens instantly with the
    last saved marks, even offline.
  - Refreshing (logging in and scraping, about 9 s) runs on a background
    QThread. If it ran on the main thread the window would freeze: Qt can only
    redraw and respond to clicks while its main thread is free.
  - The worker thread never touches widgets. It sends its result back with a
    Qt signal, and Qt delivers that signal on the main thread, where it's safe
    to save to the database and redraw.
  - Rows that are new or changed since the previous refresh are highlighted,
    and the changes are listed at the top.
  - Auto-refresh: a QTimer starts a refresh every N minutes (30 by default).
    Automatic refreshes never pop up dialogs; a failure just shows in the
    status line, because nobody wants an error box at 3 a.m.
  - Tray icon: closing the window hides it to the system tray so it keeps
    checking. A new mark shows a Windows notification. Quit from the tray menu.
  - Each class tab has its markbook table, a chart of the course mark over
    every saved refresh (pyqtgraph), and a "what do I need on the final"
    calculator.
"""

from datetime import datetime
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox,
    QPushButton, QSpinBox, QSplitter, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
)
import pyqtgraph as pg

from . import credentials, grades, scraper, storage
from .credentials import CredentialsMissing
from .models import Snapshot

COLUMNS = ["Item", "Mark", "Date", "Weight", "Out of"]
ROW_COLORS = {"new": QColor("#d9f2e3"), "changed": QColor("#fff1c2")}
HIGHLIGHT_TEXT = QColor("#1a1a1a")  # dark text on the light highlight, in light and dark mode


# Summary rows (term or category totals) have no date and no "out of". The old
# dashboard bolded anything starting with "Term" or "Unit", which also caught
# real assessments like "Unit 1 Test".
is_heading = grades.is_summary
DEFAULT_FINAL_WEIGHT = 30   # Ontario: term work 70%, final evaluation 30%
DEFAULT_TARGET = 85

RefreshFn = Callable[[], Snapshot]
MAX_NOTIFY_LINES = 3


def make_icon() -> QIcon:
    """The app icon, drawn in code so there's no image file to ship: a blue tile with an M."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#2563eb"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)
    p.setPen(QColor("white"))
    p.setFont(QFont("Segoe UI", 30, QFont.Weight.Bold))
    p.drawText(QRectF(0, 0, 64, 62), Qt.AlignmentFlag.AlignCenter, "M")
    p.end()
    return QIcon(pix)


def notification_text(changes) -> tuple[str, str]:
    """Title and body for a new-marks notification."""
    new = [c for c in changes if c.kind != "removed"]
    title = "New mark posted" if len(new) == 1 else f"{len(new)} marks updated"
    lines = [str(c) for c in new[:MAX_NOTIFY_LINES]]
    if len(new) > MAX_NOTIFY_LINES:
        lines.append(f"and {len(new) - MAX_NOTIFY_LINES} more")
    return title, "\n".join(lines)


def _when(dt: datetime | None) -> str:
    return dt.strftime("%b %d, %I:%M %p").replace(" 0", " ") if dt else "never"


# ---------- Background refresh ----------

class RefreshWorker(QObject):
    """Runs the refresh function on a background thread and reports back by signal."""

    finished = pyqtSignal(object)    # the new Snapshot
    failed = pyqtSignal(str, bool)   # message, whether it's a login problem

    def __init__(self, refresh_fn: RefreshFn):
        super().__init__()
        self.refresh_fn = refresh_fn

    def run(self) -> None:
        try:
            self.finished.emit(self.refresh_fn())
        except (scraper.LoginError, CredentialsMissing) as e:
            self.failed.emit(str(e), True)
        except scraper.NetworkError as e:
            self.failed.emit(str(e), False)
        except scraper.ScrapeError as e:
            self.failed.emit(f"Maplewood problem: {e}", False)
        except Exception as e:  # anything unexpected: report it, don't crash the window
            self.failed.emit(f"Unexpected error: {type(e).__name__}: {e}", False)


# ---------- Login dialog ----------

class LoginDialog(QDialog):
    """Enter the portal address, username and password. Saved with credentials.save_login."""

    def __init__(self, parent=None, message: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Maplewood login")
        old = credentials.load_config() or {}
        self.url = QLineEdit(old.get("url", ""))
        self.url.setPlaceholderText("https://.../Portal/viewer/login/login.aspx?logintype=P")
        self.username = QLineEdit(old.get("username", ""))
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)

        form = QFormLayout()
        if message:
            form.addRow(QLabel(message))
        form.addRow("Portal login page", self.url)
        form.addRow("Username", self.username)
        form.addRow("Password", self.password)
        note = QLabel("The password is stored in Windows Credential Manager, never in a file.")
        note.setStyleSheet("color: palette(placeholder-text);")
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.setLayout(form)
        self.setMinimumWidth(520)

    def _save(self) -> None:
        try:
            credentials.save_login(self.url.text(), self.username.text(), self.password.text())
        except ValueError as e:
            QMessageBox.warning(self, "Can't save login", str(e))
            return
        self.accept()


# ---------- One class: table, trend chart, final calculator ----------

class CourseTab(QWidget):
    def __init__(self, course, status: dict, points: list):
        super().__init__()
        self.course = course
        self.table = _course_table(course, status)
        self.average = grades.course_average(course)

        # Trend chart: the course mark at every saved refresh.
        self.chart = pg.PlotWidget(axisItems={"bottom": pg.DateAxisItem()})
        self.chart.setBackground(None)  # follow the window's light/dark theme
        self.chart.setLabel("left", "Course mark (%)")
        self.chart.showGrid(x=True, y=True, alpha=0.25)
        self.chart.setMouseEnabled(x=False, y=False)
        self.chart.setMinimumHeight(170)
        self.points = points
        if points:
            xs = [t.timestamp() for t, _ in points]
            ys = [v for _, v in points]
            self.chart.plot(xs, ys, pen=pg.mkPen("#2563eb", width=2), symbol="o",
                            symbolBrush="#2563eb", symbolSize=7)
            low, high = min(ys), max(ys)
            self.chart.setYRange(max(0, low - 5), min(100, high + 5))
            self.chart.setTitle(f"{len(points)} saved refresh{'es' if len(points) != 1 else ''}")
        else:
            self.chart.setTitle("No numeric marks yet")

        # Calculator: what do I need on the final?
        self.current = QDoubleSpinBox()
        self.current.setRange(0, 100)
        self.current.setDecimals(1)
        self.current.setSuffix(" %")
        self.current.setValue(self.average if self.average is not None else 0)
        self.weight = QSpinBox()
        self.weight.setRange(1, 100)
        self.weight.setSuffix(" %")
        self.weight.setValue(DEFAULT_FINAL_WEIGHT)
        self.target = QSpinBox()
        self.target.setRange(1, 100)
        self.target.setSuffix(" %")
        self.target.setValue(DEFAULT_TARGET)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        for box in (self.current, self.weight, self.target):
            box.valueChanged.connect(self.update_result)

        calc_form = QFormLayout()
        calc_form.addRow("Current mark", self.current)
        calc_form.addRow("Final is worth", self.weight)
        calc_form.addRow("I want to finish with", self.target)
        calc_form.addRow(self.result)
        calc = QGroupBox("What do I need on the final?")
        calc.setLayout(calc_form)
        calc.setMaximumWidth(330)

        bottom = QHBoxLayout()
        bottom.addWidget(self.chart, 1)
        bottom.addWidget(calc)
        bottom_widget = QWidget()
        bottom_widget.setLayout(bottom)

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(bottom_widget)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(split)
        self.setLayout(layout)
        self.update_result()

    def update_result(self) -> None:
        r = grades.needed_on_final(self.current.value(), self.weight.value(), self.target.value())
        self.result.setText(r.message(self.target.value()))
        color = "#16a34a" if r.already_safe or (r.reachable and r.needed <= 80) else (
            "#d97706" if r.reachable else "#dc2626")
        self.result.setStyleSheet(f"color: {color};")


def _course_table(course, status: dict) -> QTableWidget:
    table = QTableWidget(len(course.assessments), len(COLUMNS))
    table.setHorizontalHeaderLabels(COLUMNS)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    bold = QFont()
    bold.setBold(True)
    for row, a in enumerate(course.assessments):
        kind = status.get((course.name, row))
        heading = is_heading(a)
        for col, value in enumerate([a.item, a.mark, a.date, a.weight, a.out_of]):
            cell = QTableWidgetItem(value)
            if kind:
                cell.setBackground(ROW_COLORS[kind])
                cell.setForeground(HIGHLIGHT_TEXT)
                cell.setToolTip("New since the previous refresh" if kind == "new" else "Changed since the previous refresh")
            if heading:
                cell.setFont(bold)
            table.setItem(row, col, cell)
    return table


# ---------- Main window ----------

class MainWindow(QMainWindow):
    def __init__(self, refresh_fn: RefreshFn, db_path: Path | None = None,
                 student: str | None = None, needs_login: bool = True):
        super().__init__()
        self.refresh_fn = refresh_fn
        self.db_path = db_path
        self.student = student
        self.needs_login = needs_login  # False in demo mode
        self._thread: QThread | None = None
        self._worker: RefreshWorker | None = None
        self._retry_when_done = False
        self._refresh_is_auto = False
        self._quitting = False
        self.last_changes: list[storage.Change] = []

        self.setWindowTitle("Maplewood Grade Dashboard")
        self.setWindowIcon(make_icon())
        self.resize(1000, 680)

        self.title = QLabel("Maplewood Grade Dashboard")
        self.title.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        self.status = QLabel()
        self.status.setStyleSheet("color: palette(placeholder-text);")
        self.refresh_button = QPushButton("Refresh now")
        self.refresh_button.clicked.connect(self.start_refresh)
        self.login_button = QPushButton("Login…")
        self.login_button.clicked.connect(self.edit_login)
        self.login_button.setVisible(needs_login)

        top = QHBoxLayout()
        titles = QVBoxLayout()
        titles.addWidget(self.title)
        titles.addWidget(self.status)
        top.addLayout(titles, 1)
        top.addWidget(self.login_button)
        top.addWidget(self.refresh_button)

        # Auto-refresh settings, saved in config.json so they stick.
        self.auto_minutes = QSpinBox()
        self.auto_minutes.setRange(0, 24 * 60)
        self.auto_minutes.setSuffix(" min")
        self.auto_minutes.setSpecialValueText("off")  # shown when the value is 0
        self.auto_minutes.setValue(int(credentials.get_setting("refresh_minutes")))
        self.auto_minutes.valueChanged.connect(self._auto_minutes_changed)
        self.notify_box = QCheckBox("Notify me about new marks")
        self.notify_box.setChecked(bool(credentials.get_setting("notifications")))
        self.notify_box.toggled.connect(lambda on: credentials.set_setting("notifications", on))
        self.next_label = QLabel()
        self.next_label.setStyleSheet("color: palette(placeholder-text);")
        settings_row = QHBoxLayout()
        settings_row.addWidget(QLabel("Auto-refresh every"))
        settings_row.addWidget(self.auto_minutes)
        settings_row.addWidget(self.next_label)
        settings_row.addStretch(1)
        settings_row.addWidget(self.notify_box)

        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.start_refresh(auto=True))
        self._apply_timer()

        self.tray = self._make_tray() if QSystemTrayIcon.isSystemTrayAvailable() else None

        self.changes_label = QLabel("Changes since the previous refresh")
        self.changes_label.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self.changes = QListWidget()
        self.changes.setMaximumHeight(110)

        self.tabs = QTabWidget()

        layout = QVBoxLayout()
        layout.addLayout(top)
        layout.addLayout(settings_row)
        layout.addWidget(self.changes_label)
        layout.addWidget(self.changes)
        layout.addWidget(self.tabs, 1)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)

        self.reload()

    # ----- Showing data -----

    def reload(self) -> None:
        """Redraw everything from the database."""
        conn = storage.open_db(self.db_path)
        try:
            history = storage.load_history(conn, self.student)
            all_snaps = storage.all_snapshots(conn, self.student)
        finally:
            conn.close()
        self.history = history

        if history.latest and history.latest.student:
            self.title.setText(f"Maplewood Grade Dashboard: {history.latest.student}")
        self._set_status()

        changes = storage.diff(history.previous, history.latest) if history.latest else []
        self.changes.clear()
        if history.latest is None:
            self.changes.addItem("No grades saved yet. Click Refresh now.")
        elif history.previous is None:
            self.changes.addItem("This is the first saved refresh. New marks will show up here.")
        elif not changes:
            self.changes.addItem("No changes.")
        for change in changes:
            self.changes.addItem(str(change))

        status = storage.row_status(history.previous, history.latest) if history.latest else {}
        current = self.tabs.currentIndex()
        self.tabs.clear()
        for course in (history.latest.courses if history.latest else []):
            tab = CourseTab(course, status, grades.trend(all_snaps, course.name))
            n_new = sum(1 for (c, _), _k in status.items() if c == course.name)
            label = course.name.split(" - ", 1)[-1]
            self.tabs.addTab(tab, f"{label} ({n_new} updated)" if n_new else label)
            self.tabs.setTabToolTip(self.tabs.count() - 1, course.name)
        if 0 <= current < self.tabs.count():
            self.tabs.setCurrentIndex(current)

    def _set_status(self, extra: str = "") -> None:
        h = self.history
        text = (f"Last change: {_when(h.latest.taken_at)} · Last checked: {_when(h.last_checked)}"
                f" · {h.count} saved refresh{'es' if h.count != 1 else ''}") if h.latest else "Nothing saved yet"
        self.status.setText(f"{text}{' · ' + extra if extra else ''}")

    # ----- Auto-refresh and tray -----

    def _apply_timer(self) -> None:
        minutes = self.auto_minutes.value()
        if minutes > 0:
            self.timer.start(minutes * 60_000)
            self.next_label.setText("(keeps checking while the app is open or in the tray)")
        else:
            self.timer.stop()
            self.next_label.setText("")

    def _auto_minutes_changed(self, minutes: int) -> None:
        credentials.set_setting("refresh_minutes", minutes)
        self._apply_timer()

    def _make_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(make_icon(), self)
        tray.setToolTip("Maplewood Grade Dashboard")
        menu = QMenu(self)
        for text, slot in (("Open", self.show_window), ("Refresh now", self.start_refresh), ("Quit", self.quit_app)):
            action = QAction(text, menu)
            action.triggered.connect(slot)
            menu.addAction(action)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self.show_window() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        tray.messageClicked.connect(self.show_window)
        tray.show()
        return tray

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self) -> None:
        self._quitting = True
        if self.tray:
            self.tray.hide()
        self.close()
        QApplication.quit()

    def closeEvent(self, event) -> None:
        # Closing the window hides it to the tray instead of quitting, so
        # auto-refresh keeps running. "Quit" in the tray menu really exits.
        if self.tray and self.tray.isVisible() and not self._quitting:
            event.ignore()
            self.hide()
            if not getattr(self, "_told_about_tray", False):
                self.tray.showMessage("Still checking", "Maplewood is running in the tray. Right-click the icon to quit.")
                self._told_about_tray = True
            return
        if self._thread is not None:  # let a running refresh finish before Qt tears down
            self._thread.quit()
            self._thread.wait(15_000)
        event.accept()

    def notify(self, changes) -> None:
        if not changes or not self.notify_box.isChecked() or not self.tray:
            return
        title, body = notification_text(changes)
        if body:
            self.tray.showMessage(title, body, make_icon(), 15_000)

    # ----- Refreshing -----

    def is_refreshing(self) -> bool:
        return self._thread is not None

    def start_refresh(self, auto: bool = False) -> None:
        if self.is_refreshing():
            return
        if self.needs_login:
            try:
                credentials.get_login()
            except CredentialsMissing:
                if auto:  # never pop a dialog from the timer
                    self._set_status("auto-refresh skipped: no login saved")
                    return
                if not self.edit_login("Enter your Maplewood login to start."):
                    return
        self._refresh_is_auto = auto

        self.refresh_button.setEnabled(False)
        self.refresh_button.setText("Refreshing…")
        self._set_status("refreshing…")

        # The standard Qt pattern: a plain QThread runs a worker object that
        # was moved onto it. When the worker finishes, the thread quits.
        self._thread = QThread(self)
        self._worker = RefreshWorker(self.refresh_fn)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_refreshed)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)
        self._thread.start()

    def _cleanup_thread(self) -> None:
        self._thread.deleteLater()
        self._worker.deleteLater()
        self._thread = self._worker = None
        self.refresh_button.setEnabled(True)
        self.refresh_button.setText("Refresh now")
        if self._retry_when_done:  # login was fixed while the old thread was finishing
            self._retry_when_done = False
            QTimer.singleShot(0, self.start_refresh)

    def _on_refreshed(self, snapshot: Snapshot) -> None:
        conn = storage.open_db(self.db_path)
        try:
            changes, _stored = storage.save_snapshot(conn, snapshot)
        finally:
            conn.close()
        if snapshot.student:
            self.student = snapshot.student
        self.reload()
        self._set_status(f"{len(changes)} change(s)" if changes else "no changes")
        self.last_changes = changes
        self.notify(changes)
        if self.tray:
            self.tray.setToolTip(f"Maplewood Grade Dashboard\nLast checked {_when(datetime.now())}")

    def _on_failed(self, message: str, login_problem: bool) -> None:
        self._set_status("refresh failed")
        if self._refresh_is_auto:
            # No pop-ups from automatic refreshes: show it quietly and try again next time.
            self._set_status(f"auto-refresh failed: {message.splitlines()[0]}")
            return
        if login_problem and self.needs_login:
            if self.edit_login(message):
                self._retry_when_done = True
            return
        QMessageBox.warning(self, "Refresh failed", message)

    def edit_login(self, message: str = "") -> bool:
        return LoginDialog(self, message).exec() == QDialog.DialogCode.Accepted


def run_app(refresh_fn: RefreshFn, db_path: Path | None = None, student: str | None = None,
            refresh_on_start: bool = True, needs_login: bool = True, start_minimized: bool = False) -> int:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("Maplewood Grade Dashboard")
    app.setWindowIcon(make_icon())
    window = MainWindow(refresh_fn, db_path, student, needs_login)
    if window.tray:
        app.setQuitOnLastWindowClosed(False)  # hidden window + tray icon = still running
    if not (start_minimized and window.tray):
        window.show()
    if refresh_on_start:
        window.start_refresh(auto=start_minimized)
    return app.exec()
