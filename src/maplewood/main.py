"""Entry point: wires the parts together.

    python -m maplewood                  open the window and refresh in the background
    python -m maplewood --no-dashboard   refresh in the terminal only (no window)
    python -m maplewood --demo           open the window with made-up data (no login)
    python -m maplewood --minimized      start in the system tray (for running at Windows login)
    python -m maplewood --show-browser   show the browser while scraping
    python -m maplewood --list-students  show the students on this account and stop
    python -m maplewood --student "Name" use that student (parent accounts with several children)
    python -m maplewood --setup          enter or change your login (password goes to Credential Manager)
    python -m maplewood --forget         delete the saved login from this computer
    python -m maplewood --import-env     move the login from an old .env file into Credential Manager

The flow is: credentials -> scraper (HTML) -> parser (objects) -> storage -> window.
Each arrow is a plain function call, so any step can be swapped or tested alone.
"""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

from . import credentials, parser, scraper, storage
from .credentials import CredentialsMissing, Login, get_login
from .models import Snapshot

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _login_or_setup() -> Login:
    """The saved login, or (when run in a terminal) set one up now."""
    try:
        return get_login()
    except CredentialsMissing as e:
        if not sys.stdin.isatty():
            sys.exit(f"{e} Run: python -m maplewood --setup")
        print(f"{e}\n")
        return credentials.setup_interactive()


def refresh(login: Login, show_browser: bool = False, student: str | None = None) -> Snapshot:
    """Log in, scrape every class, and return the result. Doesn't save anything."""
    pages = scraper.fetch_pages(
        login,
        class_names_from=lambda html: [c.name for c in parser.parse_class_list(html)],
        show_browser=show_browser,
        student=student,
    )
    if pages.student:
        print(f"Student: {pages.student}")

    courses = parser.parse_class_list(pages.class_list)
    print(f"Found {len(courses)} classes")
    for course in courses:
        course.assessments = parser.parse_markbook(pages.markbooks[course.name])
        print(f"  {course.name}: {len(course.assessments)} rows")

    return Snapshot(taken_at=datetime.now(), courses=courses, student=pages.student)


def _refresh_in_terminal(opts) -> None:
    login = _login_or_setup()
    print("Refreshing grades from Maplewood...")
    start = time.perf_counter()
    try:
        snapshot = refresh(login, show_browser=opts.show_browser, student=opts.student)
    except scraper.LoginError as e:
        sys.exit(f"Login failed: {e}\nTo re-enter it, run: python -m maplewood --setup")
    except scraper.NetworkError as e:
        sys.exit(f"Network problem: {e}")
    except scraper.PortalTimeout as e:
        sys.exit(f"Maplewood was too slow or changed its layout:\n{e}")
    except scraper.ScrapeError as e:
        sys.exit(f"Something went wrong reading the portal: {e}")
    elapsed = time.perf_counter() - start

    rows = sum(len(c.assessments) for c in snapshot.courses)
    print(f"Read {rows} rows in {elapsed:.1f} s")

    conn = storage.open_db()
    try:
        first_time = storage.latest_snapshot(conn, snapshot.student) is None
        changes, _stored = storage.save_snapshot(conn, snapshot)
        count = storage.snapshot_count(conn, snapshot.student)
    finally:
        conn.close()
    if first_time:
        print("First refresh saved. Future refreshes will show what's new.")
    elif changes:
        print(f"{len(changes)} change(s) since last refresh:")
        for change in changes:
            print(f"  {change}")
    else:
        print("No changes since last refresh.")
    print(f"History: {count} snapshot(s) in {storage.default_db_path()}")


def _open_window(opts) -> int:
    from .ui import run_app  # imported here so terminal-only runs don't load Qt

    if opts.demo:
        from . import demo
        db = demo.make_demo_db()
        return run_app(demo.make_demo_refresh(db), db_path=db, student=demo.STUDENT,
                       refresh_on_start=False, needs_login=False)

    # The worker thread gets the login when it starts, not when the window
    # opens, so a login fixed in the dialog is picked up on the next refresh.
    return run_app(lambda: refresh(get_login(), opts.show_browser, opts.student), student=opts.student,
                   start_minimized=opts.minimized)


def main() -> None:
    args = argparse.ArgumentParser(description="Maplewood grade dashboard")
    args.add_argument("--no-dashboard", action="store_true", help="refresh in the terminal only, no window")
    args.add_argument("--demo", action="store_true", help="open the window with made-up data (no login)")
    args.add_argument("--minimized", action="store_true", help="start in the system tray")
    args.add_argument("--show-browser", action="store_true", help="show the browser while scraping")
    args.add_argument("--student", help="which student to read, for parent accounts with several children")
    args.add_argument("--list-students", action="store_true", help="list the students on this account and stop")
    args.add_argument("--setup", action="store_true", help="enter or change your login")
    args.add_argument("--forget", action="store_true", help="delete the saved login from this computer")
    args.add_argument("--import-env", nargs="?", const=str(PROJECT_ROOT / ".env"), metavar="PATH",
                      help="move the login from an old .env file into the credential store")
    opts = args.parse_args()

    try:
        if opts.setup:
            credentials.setup_interactive()
            return
        if opts.forget:
            removed = credentials.forget_login()
            print("Saved login deleted." if removed else "There was no saved login.")
            return
        if opts.import_env:
            user = credentials.import_from_env(Path(opts.import_env))
            print(f"Moved the login for '{user}' into {credentials.backend_name()}.")
            print(f"Config: {credentials.config_path()}")
            print("You can now delete the .env file.")
            return
    except (CredentialsMissing, ValueError) as e:
        sys.exit(f"Login setup failed: {e}")
    except KeyboardInterrupt:
        sys.exit("\nCancelled.")

    if opts.list_students:
        try:
            names = scraper.fetch_pages(_login_or_setup(), show_browser=opts.show_browser,
                                        students_only=True).students
        except scraper.ScrapeError as e:
            sys.exit(f"Couldn't read the student list: {e}")
        if names:
            print("Students on this account:\n" + "\n".join(f"  {n}" for n in names))
        else:
            print("This account has one student (no picker), so --student isn't needed.")
        return

    if opts.no_dashboard:
        _refresh_in_terminal(opts)
    else:
        sys.exit(_open_window(opts))


if __name__ == "__main__":
    main()
