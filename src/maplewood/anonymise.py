"""Developer tool: turn real Maplewood pages into safe test fixtures.

    python -m maplewood.anonymise tests/fixtures/real_anonymised

Logs in with your saved login, saves the class list and every markbook, and
anonymises them before anything touches the disk:
  - every letter becomes x or X and every digit becomes 7 (so "Jane Smith,
    18/20, Dec 14" becomes "Xxxx Xxxxx, 77/77, Xxx 77"), keeping the layout
  - a short list of table headings ("Class", "Categories / Item", ...) is
    kept, because the parser looks for them
  - scripts, comments, links, form values and every attribute except
    colspan/rowspan are removed

Then it checks itself: no word of three or more letters from the real pages
may appear in the output, and the parser must find the same number of classes
and rows in the anonymised pages as in the real ones. If either check fails,
nothing is saved.
"""

import json
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup, Comment

KEEP_TEXT = {"Class", "Date", "Categories / Item", "Mark", "Weight", "Out of"}
# Only attributes that change table layout. id/name/class values can echo
# visible words (a class named after a course, say), and the parser doesn't use them.
KEEP_ATTRS = {"colspan", "rowspan"}


def _scramble(text: str) -> str:
    out = []
    for ch in text:
        if ch.isdigit():
            out.append("7")
        elif ch.isalpha():
            out.append("X" if ch.isupper() else "x")
        else:
            out.append(ch)
    return "".join(out)


def anonymise_html(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "iframe", "frame", "img", "input", "select", "option"]):
        tag.decompose()
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in soup.find_all(True):
        tag.attrs = {k: v for k, v in tag.attrs.items() if k in KEEP_ATTRS}
        if tag.name == "a":
            tag.attrs["href"] = "#"
    for text in soup.find_all(string=True):
        stripped = " ".join(text.split())
        if stripped and stripped not in KEEP_TEXT:
            text.replace_with(_scramble(str(text)))
    return str(soup)


def _words(html: str) -> set[str]:
    text = BeautifulSoup(html, "html.parser").get_text(" ")
    return {w.lower() for w in re.findall(r"[A-Za-z]{3,}", text)} - {w.lower() for k in KEEP_TEXT for w in k.split()}


def _output_words(anonymised: str) -> set[str]:
    """Words a reader could see in the anonymised page: its text and attribute values.

    Tag and attribute *names* (table, colspan, href...) are HTML itself, not
    page content, so they don't count.
    """
    soup = BeautifulSoup(anonymised, "html.parser")
    pieces = [soup.get_text(" ")]
    for tag in soup.find_all(True):
        pieces += [v if isinstance(v, str) else " ".join(v) for v in tag.attrs.values()]
    return {w.lower() for w in re.findall(r"[A-Za-z]{3,}", " ".join(pieces))}


def leaked_words(original: str, anonymised: str) -> set[str]:
    """Words from the real page that still appear in the anonymised one (should be empty)."""
    return _words(original) & _output_words(anonymised)


def capture(out_dir: Path) -> dict:
    """Log in, anonymise every page, verify, then save. Returns a summary with counts only."""
    from . import parser, scraper
    from .credentials import get_login

    pages = scraper.fetch_pages(
        get_login(), class_names_from=lambda html: [c.name for c in parser.parse_class_list(html)])
    real_courses = parser.parse_class_list(pages.class_list)
    real_rows = [len(parser.parse_markbook(pages.markbooks[c.name])) for c in real_courses]

    anon_class_list = anonymise_html(pages.class_list)
    anon_markbooks = [anonymise_html(pages.markbooks[c.name]) for c in real_courses]

    leaks = leaked_words(pages.class_list, anon_class_list)
    for c, anon in zip(real_courses, anon_markbooks):
        leaks |= leaked_words(pages.markbooks[c.name], anon)
    anon_courses = parser.parse_class_list(anon_class_list)
    anon_rows = [len(parser.parse_markbook(h)) for h in anon_markbooks]
    if leaks:
        raise SystemExit(f"Not saved: {len(leaks)} real word(s) survived anonymising.")
    if len(anon_courses) != len(real_courses) or anon_rows != real_rows:
        raise SystemExit("Not saved: the parser reads the anonymised pages differently from the real ones.")

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "class_list.html").write_text(anon_class_list, encoding="utf-8")
    for i, html in enumerate(anon_markbooks):
        (out_dir / f"markbook_{i}.html").write_text(html, encoding="utf-8")
    expected = {"classes": len(real_courses), "rows_per_markbook": real_rows}
    (out_dir / "expected.json").write_text(json.dumps(expected, indent=2), encoding="utf-8")
    return expected


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "tests/fixtures/real_anonymised")
    summary = capture(target)
    print(f"Saved anonymised pages to {target}: {summary['classes']} classes, "
          f"rows per markbook {summary['rows_per_markbook']}. No real words left.")
