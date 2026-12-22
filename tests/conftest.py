"""Shared test setup.

Every test gets its own empty settings folder, so no test can read or change
the real config.json, grades.db or saved login on the computer running them.
"""

import pytest


@pytest.fixture(autouse=True)
def isolated_config_dir(tmp_path, monkeypatch):
    folder = tmp_path / "maplewood-config"
    monkeypatch.setenv("MAPLEWOOD_CONFIG_DIR", str(folder))
    return folder
