"""Entry point: wires the parts together.

    python -m maplewood                 scrape, save grades.json, open the dashboard
    python -m maplewood --no-dashboard  scrape and save only

The flow is: credentials -> scraper (HTML) -> parser (objects) -> storage.
Each arrow is a plain function call, so any step can be swapped or tested alone.
"""

import argparse
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import parser, scraper, storage
from .credentials import get_login
from .models import Snapshot

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GRADES_JSON = PROJECT_ROOT / "grades.json"


def refresh() -> Snapshot:
    login = get_login()
    pages = scraper.fetch_pages(
        login,
        class_names_from=lambda html: [c.name for c in parser.parse_class_list(html)],
    )

    courses = parser.parse_class_list(pages.class_list)
    print(f"Found {len(courses)} classes")
    for course in courses:
        course.assessments = parser.parse_markbook(pages.markbooks[course.name])
        print(f"  {course.name}: {len(course.assessments)} rows")

    return Snapshot(taken_at=datetime.now(), courses=courses)


def main() -> None:
    args = argparse.ArgumentParser(description="Maplewood grade dashboard")
    args.add_argument("--no-dashboard", action="store_true", help="don't open the window after scraping")
    opts = args.parse_args()

    snapshot = refresh()
    storage.save_snapshot_json(snapshot, GRADES_JSON)
    print(f"Saved to {GRADES_JSON.name}")

    if not opts.no_dashboard:
        # sys.executable is the Python running this script (the venv's), which
        # works on Windows. The old os.system("python3 ...") didn't: Windows
        # usually has no "python3" command.
        subprocess.run([sys.executable, "dashboard.py"], cwd=PROJECT_ROOT)


if __name__ == "__main__":
    main()
