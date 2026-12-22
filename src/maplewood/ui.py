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
"""

from datetime import datetime
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import credentials, scraper, storage
from .credentials import CredentialsMissing
from .models import Snapshot

COLUMNS = ["Item", "Mark", "Date", "Weight", "Out of"]
ROW_COLORS = {"new": QColor("#d9f2e3"), "changed": QColor("#fff1c2")}
HIGHLIGHT_TEXT = QColor("#1a1a1a")  # dark text on the light highlight, in light and dark mode


def is_heading(a) -> bool:
    """Summary rows (a term or category total) have no date and no "out of".

    The old dashboard bolded anything starting with "Term" or "Unit", which
    also caught real assessments like "Unit 1 Test".
    """
    return not a.date.strip() and not a.out_of.strip()

RefreshFn = Callable[[], Snapshot]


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
        self.last_changes: list[storage.Change] = []

        self.setWindowTitle("Maplewood Grade Dashboard")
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

        self.changes_label = QLabel("Changes since the previous refresh")
        self.changes_label.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self.changes = QListWidget()
        self.changes.setMaximumHeight(110)

        self.tabs = QTabWidget()

        layout = QVBoxLayout()
        layout.addLayout(top)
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
            table = self._course_table(course, status)
            n_new = sum(1 for (c, _), _k in status.items() if c == course.name)
            label = course.name.split(" - ", 1)[-1]
            self.tabs.addTab(table, f"{label} ({n_new} new)" if n_new else label)
            self.tabs.setTabToolTip(self.tabs.count() - 1, course.name)
        if 0 <= current < self.tabs.count():
            self.tabs.setCurrentIndex(current)

    def _set_status(self, extra: str = "") -> None:
        h = self.history
        text = (f"Last change: {_when(h.latest.taken_at)} · Last checked: {_when(h.last_checked)}"
                f" · {h.count} saved refresh{'es' if h.count != 1 else ''}") if h.latest else "Nothing saved yet"
        self.status.setText(f"{text}{' · ' + extra if extra else ''}")

    def _course_table(self, course, status: dict) -> QTableWidget:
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

    # ----- Refreshing -----

    def is_refreshing(self) -> bool:
        return self._thread is not None

    def start_refresh(self) -> None:
        if self.is_refreshing():
            return
        if self.needs_login:
            try:
                credentials.get_login()
            except CredentialsMissing:
                if not self.edit_login("Enter your Maplewood login to start."):
                    return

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
        self.last_changes = changes  # step 7 uses this for notifications

    def _on_failed(self, message: str, login_problem: bool) -> None:
        self._set_status("refresh failed")
        if login_problem and self.needs_login:
            if self.edit_login(message):
                self._retry_when_done = True
            return
        QMessageBox.warning(self, "Refresh failed", message)

    def edit_login(self, message: str = "") -> bool:
        return LoginDialog(self, message).exec() == QDialog.DialogCode.Accepted


def run_app(refresh_fn: RefreshFn, db_path: Path | None = None, student: str | None = None,
            refresh_on_start: bool = True, needs_login: bool = True) -> int:
    app = QApplication.instance() or QApplication([])
    window = MainWindow(refresh_fn, db_path, student, needs_login)
    window.show()
    if refresh_on_start:
        window.start_refresh()
    return app.exec()
