"""Browser tests against a fake portal in tests/fake_portal/.

The fake pages copy the real portal's frame layout (bottom -> bottomTop for
the student picker, bottom -> bottomRight for class lists and markbooks) but
hold made-up students and marks. So these tests check the scraper's frame
handling without a login or anyone's real grades.

They need Playwright's Chromium (`playwright install chromium`). If it isn't
installed they're skipped. Set MAPLEWOOD_TEST_CHROME to use another Chrome.
"""

import functools
import http.server
import os
import threading
from pathlib import Path

import pytest

from maplewood import parser, scraper

FAKE_PORTAL = Path(__file__).parent / "fake_portal"
playwright_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def portal_url():
    # Frames only share a page's scripts when served over http, so serve the
    # folder on a random free port for the length of these tests.
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(FAKE_PORTAL))
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=os.environ.get("MAPLEWOOD_TEST_CHROME"))
        except playwright_api.Error as e:
            pytest.skip(f"Chromium not available: {e}")
        yield b
        b.close()


@pytest.fixture
def page(browser):
    page = browser.new_page()
    yield page
    page.close()


def _open(page, portal_url, index="FraIndex.html"):
    page.goto(f"{portal_url}/{index}")
    scraper._content_frame(page)
    scraper._wait_until(page, lambda: scraper._frame_ready_html(page), 10, "class list")


def _read_all(page):
    """What fetch_pages does after login: read the class list, open every markbook."""
    courses = parser.parse_class_list(scraper._frame_ready_html(page))
    for c in courses:
        c.assessments = parser.parse_markbook(scraper._open_markbook(page, c.name))
    return courses


def test_lists_students_two_frames_deep(page, portal_url):
    _open(page, portal_url)
    assert scraper.list_students(page) == ["Alex Example", "Sam Sample"]
    assert scraper.current_student(page) == "Alex Example"


def test_one_student_account_has_no_picker(page, portal_url):
    _open(page, portal_url, "FraIndex_one_student.html")
    assert scraper.list_students(page) == []
    assert scraper.current_student(page) is None


def test_select_student_switches_class_list(page, portal_url):
    _open(page, portal_url)
    scraper.select_student(page, "sam sample")  # case-insensitive
    assert scraper.current_student(page) == "Sam Sample"
    courses = _read_all(page)
    assert [c.name for c in courses] == ["QRS3U - Fake Biology"]
    assert [a.item for a in courses[0].assessments] == ["Lab 1", "Lab 2", "Test"]


def test_selecting_current_student_is_a_no_op(page, portal_url):
    _open(page, portal_url)
    scraper.select_student(page, "Alex Example")
    assert scraper.current_student(page) == "Alex Example"


def test_unknown_student_lists_the_choices(page, portal_url):
    _open(page, portal_url)
    with pytest.raises(scraper.ScrapeError, match="Alex Example, Sam Sample"):
        scraper.select_student(page, "Nobody")


def test_classes_with_same_link_date_get_their_own_markbooks(page, portal_url):
    # Both of Alex's classes show "Dec 14". The original scraper clicked the
    # first "Dec 14" link twice and gave both classes the same marks.
    _open(page, portal_url)
    math, art = _read_all(page)
    assert [a.item for a in math.assessments] == ["Quiz 1"]
    assert [a.item for a in art.assessments] == ["Sketch", "Portfolio"]
