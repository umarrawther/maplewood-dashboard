"""Tests for the fixture anonymiser and the browser fallback."""

import pytest
from playwright.sync_api import Error as PlaywrightError

from maplewood import parser, scraper
from maplewood.anonymise import anonymise_html, leaked_words

REAL_LOOKING = """
<html><head><script>var student = "Jane Smith";</script></head><body>
<!-- generated for Jane -->
<input type="hidden" name="__VIEWSTATE" value="SmFuZSBTbWl0aA==">
<table>
 <tr><td>Class</td><td>Date</td></tr>
 <tr><td>SBI3U1 - Biology with Ms. Patel</td><td><a href="mark.aspx?stu=123456&T={ABC}">Dec 14</a></td></tr>
</table>
<table>
 <tr><td>Categories / Item</td><td>Mark</td><td>Date</td><td>Weight</td><td>Out of</td></tr>
 <tr><td>Jane's Enzyme Lab</td><td>18</td><td>Dec 3</td><td>5</td><td>20</td></tr>
</table></body></html>
"""


def test_names_numbers_scripts_and_links_are_removed():
    anon = anonymise_html(REAL_LOOKING)
    for secret in ["Jane", "Smith", "Patel", "Biology", "Enzyme", "123456", "SmFuZSBTbWl0aA", "ABC", "18", "Dec"]:
        assert secret not in anon
    assert leaked_words(REAL_LOOKING, anon) == set()
    assert 'href="#"' in anon


def test_structure_survives_so_the_parser_still_works():
    anon = anonymise_html(REAL_LOOKING)
    courses = parser.parse_class_list(anon)
    assert len(courses) == 1 and courses[0].name == "XXX7X7 - Xxxxxxx xxxx Xx. Xxxxx"
    rows = parser.parse_markbook(anon)
    assert [(a.item, a.mark, a.out_of) for a in rows] == [("Xxxx'x Xxxxxx Xxx", "77", "77")]


def test_leak_check_catches_a_surviving_word():
    assert leaked_words("<p>Jane Smith</p>", "<p>Xxxx Smith</p>") == {"smith"}


class FakeChromium:
    def __init__(self, working):
        self.working, self.tried = working, []

    def launch(self, headless, channel=None):
        self.tried.append(channel)
        if channel != self.working:
            raise PlaywrightError(f"Executable doesn't exist for {channel}")
        return f"browser:{channel}"


class FakePlaywright:
    def __init__(self, working):
        self.chromium = FakeChromium(working)


def test_falls_back_to_edge_when_playwright_chromium_is_missing(monkeypatch):
    monkeypatch.delenv("MAPLEWOOD_BROWSER", raising=False)
    p = FakePlaywright(working="msedge")
    assert scraper._launch_browser(p, headless=True) == "browser:msedge"
    assert p.chromium.tried == [None, "msedge"]


def test_clear_error_when_no_browser_works(monkeypatch):
    monkeypatch.delenv("MAPLEWOOD_BROWSER", raising=False)
    with pytest.raises(scraper.ScrapeError, match="Install Microsoft Edge or Google Chrome"):
        scraper._launch_browser(FakePlaywright(working="nothing"), headless=True)


def test_browser_can_be_forced(monkeypatch):
    monkeypatch.setenv("MAPLEWOOD_BROWSER", "chrome")
    p = FakePlaywright(working="chrome")
    assert scraper._launch_browser(p, headless=True) == "browser:chrome"
    assert p.chromium.tried == ["chrome"]


def test_html_keywords_are_not_mistaken_for_leaks():
    # "table" and "width" are real words on this page, but in the output they
    # only exist as HTML tag/attribute names, which isn't page content.
    original = '<table width="5"><tr><td>Table of width results</td></tr></table>'
    assert leaked_words(original, anonymise_html(original)) == set()


def test_attribute_values_still_count_as_leaks():
    assert leaked_words("<p>Jane</p>", '<p class="Jane">Xxxx</p>') == {"jane"}
