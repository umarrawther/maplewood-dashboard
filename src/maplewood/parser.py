"""Turns Maplewood page HTML into Course and Assessment objects.

Nothing in this file opens a browser or logs in. Each function takes HTML
text and returns Python objects. That's what makes it testable: the tests
can feed it saved, anonymised pages instead of a live account.

The rules below are the same ones the old JavaScript used:
  - Class list: table rows with exactly 2 cells (class name, link text),
    skipping the header row whose first cell is "Class".
  - Markbook: table rows with exactly 5 cells, skipping the header row
    whose first cell is "Categories / Item".
"""

from bs4 import BeautifulSoup

from .models import Assessment, Course

CLASS_LIST_HEADER = "Class"
MARKBOOK_HEADER = "Categories / Item"


def _cell_text(cell) -> str:
    """Text of a table cell with whitespace collapsed, like the browser's innerText.trim()."""
    return " ".join(cell.get_text(" ").split())


def _rows_with_cell_count(html: str, count: int) -> list[list[str]]:
    """Every table row that has exactly `count` cells, as lists of cell text."""
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for tr in soup.select("table tr"):
        cells = tr.find_all("td")
        if len(cells) == count:
            rows.append([_cell_text(c) for c in cells])
    return rows


def parse_class_list(html: str) -> list[Course]:
    """Read the class list page into Course objects (without their marks yet)."""
    courses = []
    for name, link_text in _rows_with_cell_count(html, 2):
        if name and link_text and name != CLASS_LIST_HEADER:
            courses.append(Course(name=name, link_text=link_text))
    return courses


def parse_markbook(html: str) -> list[Assessment]:
    """Read one class's markbook page into Assessment objects."""
    assessments = []
    for row in _rows_with_cell_count(html, 5):
        if row[0] == MARKBOOK_HEADER:
            continue
        item, mark, date, weight, out_of = row
        assessments.append(Assessment(item, mark, date, weight, out_of))
    return assessments
