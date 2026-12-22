"""Where the portal address and login come from.

Step 1: still read from the .env file, exactly like the old scraper.
Step 4 replaces this with Windows Credential Manager (the `keyring` library),
so the password is never stored in a file. Because the rest of the app only
calls get_login(), that change happens in this one file.
"""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass
class Login:
    url: str
    username: str
    password: str


def get_login() -> Login:
    load_dotenv()
    missing = [k for k in ("MAPLEWOOD_URL", "MAPLEWOOD_USER", "MAPLEWOOD_PASS") if not os.getenv(k)]
    if missing:
        raise SystemExit(f"Missing in .env: {', '.join(missing)}")
    return Login(
        url=os.environ["MAPLEWOOD_URL"],
        username=os.environ["MAPLEWOOD_USER"],
        password=os.environ["MAPLEWOOD_PASS"],
    )
