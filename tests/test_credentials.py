"""Tests for credentials.py, using a fake in-memory keyring and a temp config folder.

Nothing here touches the real Windows Credential Manager or your saved login.
"""

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from maplewood import credentials
from maplewood.credentials import CredentialsMissing

URL = "https://portal.example.com/login.aspx"


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.store = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.store:
            raise PasswordDeleteError("not found")
        del self.store[(service, username)]


@pytest.fixture(autouse=True)
def fake_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MAPLEWOOD_CONFIG_DIR", str(tmp_path / "config"))
    original = keyring.get_keyring()
    fake = MemoryKeyring()
    keyring.set_keyring(fake)
    yield fake
    keyring.set_keyring(original)


def test_save_then_load_round_trip():
    credentials.save_login(URL, "parent1", "s3cret!")
    login = credentials.get_login()
    assert (login.url, login.username, login.password) == (URL, "parent1", "s3cret!")


def test_password_is_never_written_to_the_config_file(fake_store):
    credentials.save_login(URL, "parent1", "s3cret!")
    assert "s3cret!" not in credentials.config_path().read_text()
    assert fake_store.store[(credentials.SERVICE, "parent1")] == "s3cret!"


def test_password_is_hidden_when_printed():
    credentials.save_login(URL, "parent1", "s3cret!")
    assert "s3cret!" not in repr(credentials.get_login())


def test_nothing_saved_raises_missing():
    with pytest.raises(CredentialsMissing):
        credentials.get_login()


def test_config_without_password_raises_missing(fake_store):
    credentials.save_login(URL, "parent1", "s3cret!")
    fake_store.store.clear()  # e.g. the user removed it in Credential Manager
    with pytest.raises(CredentialsMissing, match="password"):
        credentials.get_login()


@pytest.mark.parametrize("url,user,pw", [
    ("http://insecure.example.com", "u", "p"),
    (URL, "  ", "p"),
    (URL, "u", ""),
])
def test_bad_values_are_rejected(url, user, pw):
    with pytest.raises(ValueError):
        credentials.save_login(url, user, pw)
    assert credentials.load_config() is None


def test_changing_username_removes_old_entry(fake_store):
    credentials.save_login(URL, "old_user", "a")
    credentials.save_login(URL, "new_user", "b")
    assert (credentials.SERVICE, "old_user") not in fake_store.store
    assert credentials.get_login().username == "new_user"


def test_forget_removes_password_and_config(fake_store):
    credentials.save_login(URL, "parent1", "s3cret!")
    assert credentials.forget_login() is True
    assert fake_store.store == {}
    assert credentials.load_config() is None
    assert credentials.forget_login() is False


def test_import_from_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"MAPLEWOOD_URL={URL}\nMAPLEWOOD_USER=parent1\nMAPLEWOOD_PASS=s3cret!\n")
    assert credentials.import_from_env(env) == "parent1"
    assert credentials.get_login().password == "s3cret!"


def test_import_from_incomplete_env_says_what_is_missing(tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"MAPLEWOOD_URL={URL}\n")
    with pytest.raises(CredentialsMissing, match="MAPLEWOOD_USER, MAPLEWOOD_PASS"):
        credentials.import_from_env(env)


def test_settings_have_defaults_and_survive_login_changes():
    assert credentials.get_setting("refresh_minutes") == 30
    credentials.set_setting("refresh_minutes", 15)
    credentials.save_login(URL, "parent1", "pw")
    assert credentials.get_setting("refresh_minutes") == 15
    credentials.forget_login()
    assert credentials.get_setting("refresh_minutes") == 15  # forgetting the login keeps settings


def test_unknown_setting_is_rejected():
    with pytest.raises(KeyError):
        credentials.set_setting("nonsense", 1)
