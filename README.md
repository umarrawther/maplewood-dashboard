# Maplewood Grade Dashboard

[![CI](https://github.com/umarrawther/maplewood-dashboard/actions/workflows/ci.yml/badge.svg)](https://github.com/umarrawther/maplewood-dashboard/actions/workflows/ci.yml)

A Windows desktop app that logs in to the Maplewood (edsembli CONNECT) parent portal, reads every class's markbook, keeps a history of every change, and tells you when a new mark is posted.

![The dashboard with made-up demo data](docs/window.png)

*Screenshots use `--demo` mode: made-up students and marks.*

## Features

- **Background refresh**: scrapes the portal with a hidden browser on a worker thread, so the window never freezes. A refresh takes about 9–10 s.
- **Auto-refresh and notifications**: checks every 30 minutes (adjustable), keeps running in the system tray, and shows a Windows notification when a mark is posted or changed.
- **Grade history**: every change is saved in a local SQLite database. New and changed marks are highlighted, and each class has a chart of its mark over time.
- **"What do I need on the final?"**: solves `final = (target − current × (1 − w)) / w` for any target and final-exam weight.
- **Private by design**: the password is stored in Windows Credential Manager (encrypted with your Windows login), never in a file. Everything stays on your computer; the app only talks to the Maplewood portal.
- **Parent accounts with several children**: `--student "Name"` picks who to read.

## Download

Every push builds `MaplewoodDashboard.exe` on GitHub Actions (Actions tab, latest run, Artifacts). It needs no Python. It drives Microsoft Edge, which every Windows 10/11 PC already has, so nothing else has to be installed. On first run it asks for the portal's login page address, your username and your password.

## How it works

```
credentials ──> scraper ──> parser ──> storage ──> window
 (keyring)    (Playwright) (BeautifulSoup) (SQLite)   (PyQt6)
```

| File | Job |
| --- | --- |
| `src/maplewood/scraper.py` | Logs in and collects the raw HTML of each page. Waits for real page changes instead of fixed sleeps; retries network errors, never retries a wrong password |
| `src/maplewood/parser.py` | Turns that HTML into Python objects. No browser, so it's tested on saved pages |
| `src/maplewood/grades.py` | Parses marks into percentages, course averages, trends, and the final-exam calculator |
| `src/maplewood/storage.py` | SQLite history (`%APPDATA%\maplewood-dashboard\grades.db`) and what changed between refreshes |
| `src/maplewood/credentials.py` | Login and settings (password in Windows Credential Manager via `keyring`) |
| `src/maplewood/ui.py` | The PyQt6 window, tray icon, notifications, charts (pyqtgraph) |
| `src/maplewood/models.py` | The shared data shapes: `Course`, `Assessment`, `Snapshot` |
| `src/maplewood/demo.py` | `--demo` mode with made-up data |
| `src/maplewood/anonymise.py` | Developer tool that turns real portal pages into safe test fixtures |

Some problems solved along the way:
- **Nested frames**: the portal is built from frames inside frames, and the student picker sits two levels deep (`bottom → bottomTop`), which is why the first version couldn't find it.
- **Two classes with the same link date** (both "Dec 14"): the first version opened the same markbook twice and showed one class's marks under the other. Classes are now matched by name.
- **`time.sleep()` and Playwright**: in Playwright's sync API, `time.sleep()` stops it hearing about new frames. The scraper waits with `page.wait_for_timeout()` and checks for the page actually changing.

## Run from source (Windows)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
python -m maplewood
```

| Command | What it does |
| --- | --- |
| `python -m maplewood` | Open the window and refresh in the background |
| `python -m maplewood --minimized` | Start in the system tray |
| `python -m maplewood --demo` | Try the window with made-up data, no login needed |
| `python -m maplewood --no-dashboard` | Refresh in the terminal only |
| `python -m maplewood --setup` / `--forget` | Enter, change or delete your saved login |
| `python -m maplewood --list-students` / `--student "Name"` | Parent accounts with several children |
| `python -m maplewood --show-browser` | Watch the browser while it scrapes |

Build the .exe yourself with `packaging\build_exe.bat`. Regenerate the screenshots with `python packaging\make_screenshots.py`.

## Tests

```powershell
python -m pytest
```

86 tests, run on Windows with Python 3.11 and 3.13 by GitHub Actions on every push:

- **Parser on real page structure**: `tests/fixtures/real_anonymised/` holds real portal pages with every letter turned into x and every digit into 7. The anonymiser refuses to save if any real word survives, and checks that the parser reads the same number of classes and rows as on the real pages.
- **Browser tests on a fake portal**: `tests/fake_portal/` copies the real frame layout with two made-up students, to test the student picker and markbook clicking without a login.
- **Storage, grades, credentials and the window**: an in-memory keyring, a temporary database, and Qt's offscreen mode, so no test touches your real login or grades.
