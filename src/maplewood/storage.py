"""Saving refresh results.

Step 1: writes the latest snapshot to grades.json (git ignores it) so the
old dashboard.py can still show it, which is how we check nothing broke.
Step 5 replaces this with SQLite, keeping every refresh so there's history.
"""

import json
from pathlib import Path

from .models import Snapshot


def save_snapshot_json(snapshot: Snapshot, path: Path) -> None:
    # The old dashboard expects {course name: [rows]}, so write that shape for now.
    legacy = {
        course["name"]: course["assessments"]
        for course in snapshot.to_dict()["courses"]
    }
    path.write_text(json.dumps(legacy, indent=2), encoding="utf-8")
