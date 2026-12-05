"""Packaging contracts: the four commands exist, the HTML ships, the version matches.

These are the things that silently broke before: a console script missing after
`pipx install`, `index.html` absent from the wheel, a version string that only
lived in one file, and modules still hard-coding the old state directory.
"""
import os
import re
from importlib import metadata, resources

import pytest

import magnet_ai
from magnet_ai import paths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = ("magnet-ai", "magnet-ai-mcp", "magnet-ai-setup", "magnet-ai-app")


def test_version_looks_like_a_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", magnet_ai.__version__)


def test_version_matches_pyproject():
    with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as f:
        declared = re.search(r'^version\s*=\s*"([^"]+)"', f.read(), re.M).group(1)
    assert magnet_ai.__version__ == declared


def test_the_html_is_inside_the_package():
    assert resources.files("magnet_ai").joinpath("index.html").is_file()


@pytest.mark.parametrize("name", SCRIPTS)
def test_console_script_is_declared(name):
    with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as f:
        text = f.read()
    assert re.search(r'^%s\s*=\s*"magnet_ai\.[\w.]+:main"' % re.escape(name), text, re.M)


def _console_scripts():
    eps = metadata.entry_points()
    if hasattr(eps, "select"):
        return list(eps.select(group="console_scripts"))
    return list(eps.get("console_scripts", []))


@pytest.mark.parametrize("name", SCRIPTS)
def test_console_script_is_importable_after_install(name):
    try:
        group = _console_scripts()
    except Exception:                                    # pragma: no cover
        pytest.skip("no installed metadata")
    match = [e for e in group if e.name == name]
    if not match:
        pytest.skip("package not installed (run pip install -e '.[dev]')")
    assert match[0].value.startswith("magnet_ai.")


def test_no_module_hard_codes_the_old_state_dir():
    """`~/.radar` may only appear in paths.py (and in the migration's own docs)."""
    offenders = []
    for name in sorted(os.listdir(os.path.join(ROOT, "magnet_ai"))):
        if not name.endswith(".py") or name == "paths.py":
            continue
        with open(os.path.join(ROOT, "magnet_ai", name), encoding="utf-8") as f:
            if ".radar" in f.read():
                offenders.append(name)
    assert offenders == []


def test_state_is_not_written_into_the_package():
    pkg = os.path.dirname(os.path.abspath(magnet_ai.__file__))
    assert not os.path.exists(os.path.join(pkg, "data", "radar.db"))
    assert paths.db_path().startswith(paths.home())


def test_readme_has_no_command_that_cannot_work_yet(tmp_path):
    """The pipx line is only allowed once the package is actually on PyPI."""
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    if "pipx install magnet-ai" in readme:
        assert "PyPI" in readme or "未发布" in readme, \
            "README tells people to pipx install a package that is not on PyPI yet"
