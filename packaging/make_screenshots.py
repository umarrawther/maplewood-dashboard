"""Regenerate the README screenshots from demo data (made-up marks, no login).

    python packaging/make_screenshots.py

Renders the window with the made-up "Alex Example" data and saves PNGs in docs/.
"""

import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from maplewood import demo
from maplewood.ui import MainWindow

DOCS = Path(__file__).resolve().parents[1] / "docs"


def main() -> None:
    app = QApplication(sys.argv)
    window = MainWindow(lambda: None, db_path=demo.make_demo_db(), student=demo.STUDENT, needs_login=False)
    window.tray = None  # no tray icon for a screenshot run
    window.resize(1100, 800)
    window.show()
    DOCS.mkdir(exist_ok=True)
    for index, name in [(0, "window.png"), (1, "highlighted-new-mark.png")]:
        window.tabs.setCurrentIndex(index)
        app.processEvents()
        window.grab().save(str(DOCS / name))
        print(f"saved docs/{name}")
    window.close()


if __name__ == "__main__":
    main()
