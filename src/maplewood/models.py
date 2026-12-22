"""Data shapes shared by every part of the app.

The scraper produces HTML, the parser turns that HTML into these objects,
and storage and the UI only ever see these objects. Keeping one shared
definition means each part can change without the others noticing.

For now every field is the raw text from the Maplewood table. Turning marks
like "18/20" into numbers comes in a later step, once tests are in place.
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime


@dataclass
class Assessment:
    """One row of a markbook: a test, assignment, or category heading."""
    item: str
    mark: str
    date: str
    weight: str
    out_of: str


@dataclass
class Course:
    """One class from the class list, plus its markbook rows once scraped.

    `link_text` is the text of the link you click on the class list to open
    the markbook. Maplewood shows a date there, so that's what it usually holds.
    """
    name: str
    link_text: str
    assessments: list[Assessment] = field(default_factory=list)


@dataclass
class Snapshot:
    """Everything from one refresh: when it ran and what it found."""
    taken_at: datetime
    courses: list[Course]
    student: str | None = None  # set when the account has a student picker

    def to_dict(self) -> dict:
        data = asdict(self)
        data["taken_at"] = self.taken_at.isoformat(timespec="seconds")
        return data
