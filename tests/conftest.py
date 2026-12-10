"""Fixtures shared by every test directory."""

import pytest

from tests.server_packages import forget, make_installer


@pytest.fixture
def install(tmp_path, monkeypatch):
    """`install(FakeServer(...), ...)` makes these packages importable and discoverable."""
    do, created = make_installer(tmp_path, monkeypatch)
    yield do
    forget(created)
