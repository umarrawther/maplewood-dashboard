"""Drives the browser: logs in, opens each markbook, and returns raw HTML.

This file doesn't read the tables. It only collects the HTML of the frame
the tables live in and hands it to parser.py. That split means:
  - a change to the login flow only touches this file
  - a change to the table layout only touches parser.py

Maplewood builds its pages from nested frames. The class list and the
markbooks both appear in a frame named "bottomRight" (inside a frame named
"bottom"). Playwright can find a frame by name at any depth, so
page.frame(name="bottomRight") replaces the old JavaScript that walked
document -> bottom -> bottomRight by hand.

Step 1 keeps the old fixed sleeps and the visible browser. Step 2 replaces
them with proper waits, retries and headless mode.
"""

import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from playwright.sync_api import Page, sync_playwright

from .credentials import Login

CONTENT_FRAME = "bottomRight"


@dataclass
class RawPages:
    """HTML collected from one refresh, before any parsing."""
    class_list: str
    markbooks: dict[str, str]  # class name -> markbook HTML


def _content_html(page: Page, timeout_s: float = 30) -> str:
    # Wait for the frame to appear instead of trusting a fixed sleep:
    # check every half second, give up after timeout_s.
    deadline = time.monotonic() + timeout_s
    frame = page.frame(name=CONTENT_FRAME)
    while frame is None and time.monotonic() < deadline:
        page.wait_for_timeout(500)
        frame = page.frame(name=CONTENT_FRAME)
    if frame is None:
        # List the frames that do exist (name + page path only, no query
        # strings, which can hold IDs) so we can see what went wrong.
        found = "\n".join(
            f"  name={f.name!r:20} path={urlsplit(f.url).path}" for f in page.frames
        )
        raise RuntimeError(
            f"Couldn't find the '{CONTENT_FRAME}' frame. Did the login work?\n"
            f"Frames on the page right now:\n{found}"
        )
    return frame.content()


def _log_in(page: Page, login: Login) -> None:
    page.goto(login.url)
    page.fill("#username", login.username)
    page.click("[name='cmdLogin']")
    page.wait_for_selector("#pwd")
    page.fill("#pwd", login.password)
    page.click("[name='cmdLogin']")
    time.sleep(8)  # step 2: replace with a real wait


def _open_markbook(page: Page, class_name: str) -> None:
    # Find the class-list row whose first cell is this class's name and click
    # the link in that row. Matching on the link text alone isn't enough: two
    # classes can show the same date (e.g. both "Dec 14"), and then the first
    # matching link gets clicked both times.
    # The name is passed in as an argument instead of being pasted into the
    # JavaScript string, which would break if the text ever contained a quote.
    clicked = page.frame(name=CONTENT_FRAME).evaluate(
        """(className) => {
            const clean = (s) => s.replace(/\\s+/g, ' ').trim();
            for (const row of document.querySelectorAll('table tr')) {
                const cells = row.querySelectorAll('td');
                if (cells.length === 2 && clean(cells[0].innerText) === className) {
                    const link = row.querySelector('a');
                    if (link) { link.click(); return true; }
                }
            }
            return false;
        }""",
        class_name,
    )
    if not clicked:
        raise RuntimeError(f"Couldn't find the link for '{class_name}' on the class list.")
    time.sleep(5)  # step 2: replace with a real wait


def fetch_pages(login: Login, class_names_from=None) -> RawPages:
    """Log in, read the class list, then open each class and collect its markbook.

    `class_names_from` is a function that takes the class list HTML and returns
    the class names to open. main.py passes the parser's function, so this
    file never has to understand the table itself.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)  # step 2: headless
        try:
            page = browser.new_page()
            _log_in(page, login)

            class_list_html = _content_html(page)
            markbooks = {}
            for class_name in class_names_from(class_list_html):
                print(f"Opening {class_name}...")
                _open_markbook(page, class_name)
                markbooks[class_name] = _content_html(page)
                # No "go back" needed: the old scraper clicked each class link
                # one after another on the same page, so the links stay visible.
            return RawPages(class_list=class_list_html, markbooks=markbooks)
        except Exception:
            # Leave the browser open so you can see what's on the screen.
            input("\nSomething went wrong. Look at the browser, then press Enter to close it...")
            raise
        finally:
            browser.close()
