"""Test setup: give every run a private HOME.

Many modules resolve their state paths at import time, so the sandbox has to
exist *before* anything from ``magnet_ai`` is imported. Doing it here (conftest
is imported before test modules) is what keeps the tests from touching the real
``~/.magnet-ai`` — and from reading the developer's own config.
"""
import os
import shutil
import tempfile

_ROOT = tempfile.mkdtemp(prefix="magnet-ai-tests-")
os.environ["HOME"] = _ROOT            # ~ → sandbox
os.environ.pop("MAGNET_AI_HOME", None)  # exercise the real default, not an override
os.environ.pop("MAGNET_AI_REQUIRE_SIGNED_PKG", None)


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_ROOT, ignore_errors=True)


import pytest  # noqa: E402


@pytest.fixture
def sandbox():
    """A throwaway HOME for one test."""
    d = tempfile.mkdtemp(dir=_ROOT, prefix="case-")
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def release(tmp_path):
    """A fake downloaded release folder with the usual mixed content."""
    d = tmp_path / "SomeApp-1.0-mac"
    d.mkdir()
    (d / "SomeApp.dmg").write_bytes(b"not really a dmg")
    (d / "Setup.pkg").write_bytes(b"not really a pkg")
    (d / "How to Install.txt").write_text("drag it over", encoding="utf-8")
    return str(d)
