"""Where the portal address and login come from.

The password is kept in the operating system's credential store through the
`keyring` library. On Windows that's Credential Manager, which encrypts it
with your Windows login, so it is never written to a file in this project.

The two non-secret settings (portal address and username) go in a small
config file in your user folder, not the project folder:
    Windows: %APPDATA%\\maplewood-dashboard\\config.json
Set MAPLEWOOD_CONFIG_DIR to put it somewhere else (the tests do this).

Each person who runs the app on their own computer has their own config file
and their own Credential Manager entry, so logins are never shared and never
sent anywhere except to the Maplewood portal itself.
"""

import getpass
import json
import os
from dataclasses import dataclass
from pathlib import Path

import keyring
from keyring.errors import PasswordDeleteError

SERVICE = "maplewood-dashboard"  # the name the entry has in Credential Manager
REQUIRED_ENV_KEYS = ("MAPLEWOOD_URL", "MAPLEWOOD_USER", "MAPLEWOOD_PASS")


@dataclass
class Login:
    url: str
    username: str
    password: str

    def __repr__(self) -> str:  # never print the password by accident
        return f"Login(url={self.url!r}, username={self.username!r}, password='***')"


class CredentialsMissing(Exception):
    """No saved login yet, or it's incomplete."""


# ---------- Config file (non-secret settings) ----------

def config_dir() -> Path:
    override = os.environ.get("MAPLEWOOD_CONFIG_DIR")
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or Path.home() / ".config"
    return Path(base) / "maplewood-dashboard"


def config_path() -> Path:
    return config_dir() / "config.json"


def load_config() -> dict | None:
    data = _read_config_file()
    if not data.get("url") or not data.get("username"):
        return None
    return data


def _read_config_file() -> dict:
    try:
        return json.loads(config_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _write_config_file(data: dict) -> None:
    config_dir().mkdir(parents=True, exist_ok=True)
    config_path().write_text(json.dumps(data, indent=2), encoding="utf-8")


def _save_config(url: str, username: str) -> None:
    data = _read_config_file()  # keep other settings (refresh interval etc.)
    data.update(url=url, username=username)
    _write_config_file(data)


# ---------- App settings (also in config.json, never secret) ----------

DEFAULT_SETTINGS = {"refresh_minutes": 30, "notifications": True}


def get_setting(name: str):
    return _read_config_file().get(name, DEFAULT_SETTINGS[name])


def set_setting(name: str, value) -> None:
    if name not in DEFAULT_SETTINGS:
        raise KeyError(name)
    data = _read_config_file()
    data[name] = value
    _write_config_file(data)


# ---------- Public functions ----------

def save_login(url: str, username: str, password: str) -> None:
    """Check the values, then store the password in the keyring and the rest in config."""
    url, username = url.strip(), username.strip()
    if not url.startswith("https://"):
        raise ValueError("The portal address should start with https://")
    if not username:
        raise ValueError("The username can't be empty.")
    if not password:
        raise ValueError("The password can't be empty.")

    # If the username changed, remove the old entry so it doesn't linger.
    old = load_config()
    if old and old["username"] != username:
        try:
            keyring.delete_password(SERVICE, old["username"])
        except PasswordDeleteError:
            pass

    keyring.set_password(SERVICE, username, password)
    _save_config(url, username)


def get_login() -> Login:
    config = load_config()
    if config is None:
        raise CredentialsMissing("No login saved yet.")
    password = keyring.get_password(SERVICE, config["username"])
    if password is None:
        raise CredentialsMissing("The username is saved but the password isn't in the credential store.")
    return Login(url=config["url"], username=config["username"], password=password)


def forget_login() -> bool:
    """Delete the saved password, address and username (other settings stay). True if anything was removed."""
    removed = False
    config = load_config()
    if config:
        try:
            keyring.delete_password(SERVICE, config["username"])
            removed = True
        except PasswordDeleteError:
            pass
    data = _read_config_file()
    if "url" in data or "username" in data:
        data.pop("url", None)
        data.pop("username", None)
        _write_config_file(data)
        removed = True
    return removed


def setup_interactive() -> Login:
    """Ask for the login in the terminal. The password is typed without being shown."""
    print("Set up your Maplewood login. The password is stored in Windows Credential Manager,")
    print("never in a file. Press Ctrl+C to cancel.\n")
    old = load_config() or {}
    old_url, old_user = old.get("url", ""), old.get("username", "")
    url = input("Portal login page address" + (f" [{old_url}]" if old_url else "") + ": ").strip() or old_url
    username = input("Username" + (f" [{old_user}]" if old_user else "") + ": ").strip() or old_user
    password = getpass.getpass("Password (hidden as you type): ")
    save_login(url, username, password)
    print(f"\nSaved. Config: {config_path()}")
    return get_login()


def import_from_env(env_file: Path) -> str:
    """Move a login from an old .env file into the keyring. Returns the username.

    The .env file itself is left alone; delete it once the import has worked.
    """
    from dotenv import dotenv_values  # only needed for this one-off move

    if not env_file.exists():
        raise CredentialsMissing(f"No .env file at {env_file}")
    values = dotenv_values(env_file)
    missing = [k for k in REQUIRED_ENV_KEYS if not values.get(k)]
    if missing:
        raise CredentialsMissing(f"The .env file is missing: {', '.join(missing)}")
    save_login(values["MAPLEWOOD_URL"], values["MAPLEWOOD_USER"], values["MAPLEWOOD_PASS"])
    return values["MAPLEWOOD_USER"].strip()


def backend_name() -> str:
    """Which credential store keyring is using (e.g. WinVaultKeyring on Windows)."""
    return type(keyring.get_keyring()).__name__
