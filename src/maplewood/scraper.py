"""Drives the browser: logs in, opens each markbook, and returns raw HTML.

This file doesn't read the tables. It only collects the HTML of the frame
the tables live in and hands it to parser.py. That split means:
  - a change to the login flow only touches this file
  - a change to the table layout only touches parser.py

Maplewood builds its pages from nested frames. The class list and the
markbooks both appear in a frame named "bottomRight" (inside a frame named
"bottom"). Playwright can find a frame by name at any depth.

How waiting works (step 2): no fixed sleeps. After logging in, we wait for
the viewer page and the class list frame to appear. After clicking a class,
we wait until the frame's HTML has changed and the page has finished loading.
Each wait has a time limit, so a broken site gives a clear error instead of
hanging forever.

Note: in Playwright's Python library, time.sleep() blocks Playwright from
hearing about changes in the browser (like a new frame). Its own
page.wait_for_timeout() pauses while still listening, so that's what we use.
"""

import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

from .credentials import Login

CONTENT_FRAME = "bottomRight"
# The student picker on a parent account with more than one child. It's a
# dropdown in a form named "Select", inside the "bottomTop" frame, which is
# itself inside the "bottom" frame. Two frames deep is why the old code (which
# searched the top-level page) never found it. With one child the form is empty.
STUDENT_FRAME = "bottomTop"
STUDENT_SELECT = "form[name='Select'] select"
STUDENT_TIMEOUT_S = 30
VIEWER_PATH = "/Viewer/"          # part of the URL once you're logged in
MARKBOOK_HEADER = "Categories / Item"

LOGIN_TIMEOUT_S = 20
FRAME_TIMEOUT_S = 30
MARKBOOK_TIMEOUT_S = 20
POLL_MS = 200


# ---------- Errors: each one maps to a clear message in main.py ----------

class ScrapeError(Exception):
    """Base class for problems with the portal."""


class LoginError(ScrapeError):
    """Maplewood didn't accept the login. Never retried (could lock the account)."""


class PortalTimeout(ScrapeError):
    """A page didn't load in time. Worth retrying."""


class NetworkError(ScrapeError):
    """Couldn't reach the site at all. Worth retrying."""


@dataclass
class RawPages:
    """HTML collected from one refresh, before any parsing."""
    class_list: str
    markbooks: dict[str, str]  # class name -> markbook HTML
    student: str | None = None          # who these marks belong to, if the account has a picker
    students: list[str] | None = None   # everyone in the picker (empty for one-child accounts)


# ---------- Helpers ----------

def _wait_until(page: Page, condition, timeout_s: float, what: str):
    """Check `condition()` every POLL_MS until it returns something truthy.

    Returns that value. Raises PortalTimeout naming `what` if time runs out.
    """
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            result = condition()
        except PlaywrightError:
            result = None  # frame was mid-reload; just try again
        if result:
            return result
        if time.monotonic() >= deadline:
            raise PortalTimeout(f"Timed out after {timeout_s:.0f} s waiting for {what}.")
        page.wait_for_timeout(POLL_MS)


def _frame_summary(page: Page) -> str:
    """Frame names and page paths (no query strings, which can hold IDs)."""
    return "\n".join(f"  name={f.name!r:20} path={urlsplit(f.url).path}" for f in page.frames)


def _content_frame(page: Page):
    try:
        return _wait_until(page, lambda: page.frame(name=CONTENT_FRAME),
                           FRAME_TIMEOUT_S, "the class list to appear")
    except PortalTimeout as e:
        raise PortalTimeout(f"{e}\nFrames on the page:\n{_frame_summary(page)}") from None


def _frame_ready_html(page: Page) -> str | None:
    """The content frame's HTML, but only once it has fully loaded."""
    frame = page.frame(name=CONTENT_FRAME)
    if frame is None or frame.evaluate("document.readyState") != "complete":
        return None
    return frame.content()


# ---------- Steps ----------

def _log_in(page: Page, login: Login) -> None:
    page.goto(login.url, timeout=LOGIN_TIMEOUT_S * 1000)

    page.fill("#username", login.username)
    page.click("[name='cmdLogin']")
    try:
        page.wait_for_selector("#pwd", timeout=LOGIN_TIMEOUT_S * 1000)
    except PlaywrightTimeout:
        raise LoginError("Maplewood didn't accept the username (no password box appeared).") from None

    page.fill("#pwd", login.password)
    page.click("[name='cmdLogin']")
    # Logged in = the URL moves to the viewer. If we're still on the login
    # page after the time limit, the password was wrong.
    try:
        page.wait_for_url(f"**{VIEWER_PATH}**", timeout=LOGIN_TIMEOUT_S * 1000)
    except PlaywrightTimeout:
        if page.locator("#pwd").count() > 0:
            raise LoginError("Maplewood didn't accept the password.") from None
        raise PortalTimeout("Logged in, but the main page never loaded.") from None


def list_students(page: Page) -> list[str]:
    """Names in the student picker, in order. Empty if the account has one child."""
    frame = page.frame(name=STUDENT_FRAME)
    if frame is None:
        return []
    return frame.eval_on_selector_all(
        f"{STUDENT_SELECT} option",
        "opts => opts.map(o => o.text.replace(/\\s+/g, ' ').trim()).filter(Boolean)",
    )


def current_student(page: Page) -> str | None:
    frame = page.frame(name=STUDENT_FRAME)
    if frame is None or frame.locator(STUDENT_SELECT).count() == 0:
        return None
    return frame.eval_on_selector(
        STUDENT_SELECT,
        "s => s.selectedIndex >= 0 ? s.options[s.selectedIndex].text.replace(/\\s+/g, ' ').trim() : null",
    )


def select_student(page: Page, name: str) -> None:
    """Switch the portal to `name`'s marks, then wait for their class list.

    Picks the name in the dropdown and submits the form (by its Go button if
    there is one, otherwise by submitting the form directly). Then it waits
    until the class list frame shows something different, which means the
    other student's classes have loaded.
    """
    students = list_students(page)
    if not students:
        raise ScrapeError(f"This account has no student picker, so '{name}' can't be selected.")
    match = next((s for s in students if s.lower() == name.strip().lower()), None)
    if match is None:
        raise ScrapeError(f"No student called '{name}'. Choices: {', '.join(students)}")
    if current_student(page) == match:
        return  # already showing this student

    before = _frame_ready_html(page)
    frame = page.frame(name=STUDENT_FRAME)
    frame.select_option(STUDENT_SELECT, label=match)
    go = frame.locator(
        "form[name='Select'] input[type=submit], form[name='Select'] input[type=image], "
        "form[name='Select'] input[type=button], form[name='Select'] button"
    )
    if go.count() > 0:
        go.first.click()
    else:
        frame.eval_on_selector("form[name='Select']", "f => f.submit()")

    # The class list frame may be replaced while this runs, so look it up fresh each time.
    _wait_until(
        page,
        lambda: (lambda html: html if html and html != before else None)(_frame_ready_html(page)),
        STUDENT_TIMEOUT_S,
        f"{match}'s class list",
    )


def _open_markbook(page: Page, class_name: str) -> str:
    """Click this class on the class list and return its markbook HTML."""
    before = _frame_ready_html(page)

    # Find the row whose first cell is this class's name and click its link.
    # Matching on the link text alone isn't enough: two classes can show the
    # same date (e.g. both "Dec 14"). The name is passed in as an argument
    # rather than pasted into the JavaScript, which would break on a quote.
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
        raise ScrapeError(f"Couldn't find the link for '{class_name}' on the class list.")

    # Done = the frame has finished loading, its HTML is different from
    # before the click, and it contains a markbook table.
    def markbook_loaded():
        html = _frame_ready_html(page)
        if html and html != before and MARKBOOK_HEADER in html:
            return html
        return None

    return _wait_until(page, markbook_loaded, MARKBOOK_TIMEOUT_S, f"the {class_name} markbook")


# Which browser to drive, in order. Playwright's own Chromium comes first (it's
# what the tests use). Classmates running the .exe won't have it, but every
# Windows 10/11 PC has Microsoft Edge, which is Chromium too, so Playwright can
# drive it with channel="msedge". Then Google Chrome if it's installed.
# MAPLEWOOD_BROWSER=msedge (or chrome / chromium) forces one, for testing.
BROWSER_CHANNELS = [None, "msedge", "chrome"]


def _launch_browser(p, headless: bool):
    forced = os.environ.get("MAPLEWOOD_BROWSER")
    channels = [None if forced == "chromium" else forced] if forced else BROWSER_CHANNELS
    errors = []
    for channel in channels:
        try:
            return p.chromium.launch(headless=headless, channel=channel)
        except PlaywrightError as e:
            errors.append(f"{channel or 'chromium'}: {str(e).splitlines()[0]}")
    raise ScrapeError("Couldn't start a browser. Install Microsoft Edge or Google Chrome.\n" + "\n".join(errors))


def _fetch_once(login: Login, class_names_from, show_browser: bool,
                student: str | None = None, students_only: bool = False) -> RawPages:
    with sync_playwright() as p:
        browser = _launch_browser(p, headless=not show_browser)
        try:
            page = browser.new_page()
            try:
                _log_in(page, login)
            except PlaywrightError as e:
                if "net::" in str(e):  # e.g. net::ERR_NAME_NOT_RESOLVED
                    raise NetworkError("Couldn't reach Maplewood. Check your internet connection.") from None
                raise

            _content_frame(page)
            _wait_until(page, lambda: _frame_ready_html(page),
                        FRAME_TIMEOUT_S, "the class list to finish loading")

            students = list_students(page)
            if students_only:
                return RawPages(class_list="", markbooks={}, students=students)
            if student:
                select_student(page, student)
            elif len(students) > 1:
                print(f"  This account has {len(students)} students; using the one shown first "
                      f"({current_student(page)}). Pick another with --student.")

            class_list_html = _frame_ready_html(page)
            markbooks = {}
            for class_name in class_names_from(class_list_html):
                print(f"  Opening {class_name}...")
                markbooks[class_name] = _open_markbook(page, class_name)
            return RawPages(class_list=class_list_html, markbooks=markbooks,
                            student=current_student(page), students=students)
        except Exception:
            if show_browser:
                input("\nSomething went wrong. Look at the browser, then press Enter to close it...")
            raise
        finally:
            browser.close()


def fetch_pages(login: Login, class_names_from=None, show_browser: bool = False,
                student: str | None = None, students_only: bool = False,
                retries: int = 1, retry_delay_s: float = 5) -> RawPages:
    """Log in, read the class list, then open each class and collect its markbook.

    `class_names_from` takes the class list HTML and returns the class names
    to open. main.py passes the parser's function, so this file never has to
    understand the table itself.

    Timeouts and network errors are retried `retries` times. A wrong login is
    never retried, so a bad password can't lock the account.
    """
    for attempt in range(retries + 1):
        try:
            return _fetch_once(login, class_names_from, show_browser, student, students_only)
        except (PortalTimeout, NetworkError) as e:
            if attempt == retries:
                raise
            print(f"{e}\nTrying again in {retry_delay_s:.0f} s...")
            time.sleep(retry_delay_s)  # fine here: no browser is open between attempts
