"""Parser tests on real Maplewood pages, anonymised by `python -m maplewood.anonymise`.

The fixtures keep the portal's real HTML structure (nested tables, extra
cells, odd whitespace) with every letter and digit scrambled, so they test the
parser against what Maplewood actually sends without anyone's names or marks.
expected.json holds the class and row counts the parser found on the real
pages when they were captured.
"""

import json
from pathlib import Path

import pytest

from maplewood import parser

FIXTURES = Path(__file__).parent / "fixtures" / "real_anonymised"

if not (FIXTURES / "expected.json").exists():
    pytest.skip("No anonymised fixtures captured yet", allow_module_level=True)

EXPECTED = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))


def test_class_list_has_the_right_number_of_classes():
    courses = parser.parse_class_list((FIXTURES / "class_list.html").read_text(encoding="utf-8"))
    assert len(courses) == EXPECTED["classes"]
    assert all(c.name and c.link_text for c in courses)


@pytest.mark.parametrize("index", range(EXPECTED["classes"]))
def test_each_markbook_has_the_right_number_of_rows(index):
    html = (FIXTURES / f"markbook_{index}.html").read_text(encoding="utf-8")
    rows = parser.parse_markbook(html)
    assert len(rows) == EXPECTED["rows_per_markbook"][index]
    assert all(r.item for r in rows)  # no blank item names
    assert not any(r.item == "Categories / Item" for r in rows)  # header skipped


def test_class_list_header_row_is_not_a_class():
    courses = parser.parse_class_list((FIXTURES / "class_list.html").read_text(encoding="utf-8"))
    assert "Class" not in [c.name for c in courses]
