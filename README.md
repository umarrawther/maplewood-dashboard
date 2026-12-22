# Maplewood Grade Dashboard

Logs in to the Maplewood parent portal, reads every class's markbook, and shows the marks in a desktop dashboard.

> **v2 in progress.** The project is being rebuilt step by step: proper waits and error handling, credentials in Windows Credential Manager, grade history in SQLite, auto-refresh with notifications, tests and a Windows .exe.

## Layout

| File | Job |
| --- | --- |
| `src/maplewood/scraper.py` | Logs in and collects the raw HTML of each page (browser only, no parsing) |
| `src/maplewood/parser.py` | Turns that HTML into Python objects (no browser, so it can be tested on saved pages) |
| `src/maplewood/models.py` | The shared data shapes: `Course`, `Assessment`, `Snapshot` |
| `src/maplewood/storage.py` | Grade history in SQLite (`%APPDATA%\maplewood-dashboard\grades.db`) and what changed since the last refresh |
| `src/maplewood/credentials.py` | Saves and loads the login (password in Windows Credential Manager via `keyring`) |
| `src/maplewood/main.py` | Wires it together |

## Setup (Windows)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

The first run asks for the portal's login page address, your username and your password. The password is stored in **Windows Credential Manager** (encrypted with your Windows login), never in a file. The address and username go in `%APPDATA%\maplewood-dashboard\config.json`.

| Command | What it does |
| --- | --- |
| `python -m maplewood --setup` | Enter or change your login |
| `python -m maplewood --forget` | Delete the saved login from this computer |
| `python -m maplewood --import-env` | Move a login from an old `.env` file into Credential Manager |
| `python -m maplewood --list-students` | Show the students on a parent account |
| `python -m maplewood --student "Name"` | Read a specific student's marks |
| `python -m maplewood --show-browser` | Watch the browser while it scrapes |

Then run:

```powershell
python -m maplewood
```

## Tests

```powershell
python -m pytest
```

The browser tests run against a fake portal in `tests/fake_portal/` with the same frame layout as the real one and made-up data, so no login or real grades are needed.
