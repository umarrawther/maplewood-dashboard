# Maplewood Grade Dashboard

Logs in to the Maplewood parent portal, reads every class's markbook, and shows the marks in a desktop dashboard.

> **v2 in progress.** The project is being rebuilt step by step: proper waits and error handling, credentials in Windows Credential Manager, grade history in SQLite, auto-refresh with notifications, tests and a Windows .exe.

## Layout

| File | Job |
| --- | --- |
| `src/maplewood/scraper.py` | Logs in and collects the raw HTML of each page (browser only, no parsing) |
| `src/maplewood/parser.py` | Turns that HTML into Python objects (no browser, so it can be tested on saved pages) |
| `src/maplewood/models.py` | The shared data shapes: `Course`, `Assessment`, `Snapshot` |
| `src/maplewood/storage.py` | Saves results (JSON for now, SQLite later) |
| `src/maplewood/credentials.py` | Where the login comes from (`.env` for now, Windows Credential Manager later) |
| `src/maplewood/main.py` | Wires it together |

## Setup (Windows)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

Create a `.env` file in the project folder (git ignores it):

```
MAPLEWOOD_URL=...
MAPLEWOOD_USER=...
MAPLEWOOD_PASS=...
```

Then run:

```powershell
python -m maplewood
```
