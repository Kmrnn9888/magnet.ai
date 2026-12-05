"""The execution gate: what the model proposes vs what actually runs.

This is the only real security boundary in the project, so it gets the paranoid
tests: absolute paths, traversal, symlinks that leave the folder, action/extension
mismatches, and a dry run that must not touch the disk.
"""
import os

import pytest

from magnet_ai import install as inst

EVIL_RELS = [
    "../../etc/passwd",
    "..%2f..%2fetc%2fpasswd",
    "/etc/passwd",
    "~/../../etc/passwd",
    "a/../../../../tmp/x",
    "./a/./../..//b",
    "C:\\Windows\\system32\\cmd.exe",
    "",
    "   ",
]


@pytest.mark.parametrize("rel", EVIL_RELS)
def test_clean_steps_rejects_escapes(release, rel):
    steps = inst._clean_steps([{"type": "mount_dmg", "path": rel}], release)
    assert steps == []


def test_clean_steps_accepts_a_real_file(release):
    steps = inst._clean_steps([{"type": "mount_dmg", "path": "SomeApp.dmg"}], release)
    assert steps and steps[0]["path"] == "SomeApp.dmg"


def test_clean_steps_rejects_invented_paths(release):
    assert inst._clean_steps([{"type": "mount_dmg", "path": "Nope.dmg"}], release) == []


def test_clean_steps_rejects_symlink_that_leaves_the_folder(release, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "evil.dmg").write_bytes(b"x")
    os.symlink(str(outside / "evil.dmg"), os.path.join(release, "innocent.dmg"))

    assert inst._clean_steps([{"type": "mount_dmg", "path": "innocent.dmg"}], release) == []
    assert not inst.inside(os.path.join(release, "innocent.dmg"),
                           (os.path.realpath(release),))


def test_clean_steps_rejects_extension_mismatch(release):
    # Setup.pkg exists, but mount_dmg demands a .dmg
    assert inst._clean_steps([{"type": "mount_dmg", "path": "Setup.pkg"}], release) == []


def test_clean_steps_truncates_free_text(release):
    steps = inst._clean_steps(
        [{"type": "open", "path": "SomeApp.dmg", "note": "x" * 500, "name": "y" * 500}],
        release)
    assert len(steps[0]["note"]) == 60 and len(steps[0]["name"]) == 40


def test_clean_steps_drops_post_paths_that_escape(release):
    steps = inst._clean_steps(
        [{"type": "open", "path": "SomeApp.dmg",
          "post": [{"type": "run_sh", "path": "../../evil.sh"},
                   {"type": "run_sh", "path": "patch/patch.sh"}]}], release)
    assert [q["path"] for q in steps[0]["post"]] == ["patch/patch.sh"]


def test_bottle_step_needs_no_path(release):
    steps = inst._clean_steps([{"type": "bottle", "name": "Games"}], release,
                              {"exes": ["setup.exe"]})
    assert steps and steps[0]["type"] == "bottle"


def test_release_folder_outside_downloads_is_still_allowed(tmp_path):
    """People download to an external disk, a scratch folder, wherever."""
    odd = tmp_path / "somewhere-else" / "Release"
    odd.mkdir(parents=True)
    (odd / "Setup.pkg").write_bytes(b"x")
    assert inst.inside(str(odd / "Setup.pkg"), inst.allowed_here(str(odd)))
    assert not inst.inside("/etc/passwd", inst.allowed_here(str(odd)))


def test_install_pkg_refuses_system_paths(tmp_path):
    ok, log = inst.run_step({"type": "install_pkg", "path": "/etc/passwd"}, "Apps",
                            str(tmp_path))
    assert not ok and "不在允许的目录里" in log


def test_inside_accepts_downloads_and_refuses_etc():
    assert inst.inside(os.path.expanduser("~/Downloads"))
    assert not inst.inside("/etc/passwd")
    assert not inst.inside("")


@pytest.mark.parametrize("step", [
    {"type": "mount_dmg", "path": "SomeApp.dmg"},
    {"type": "install_pkg", "path": "Setup.pkg"},
    {"type": "unzip", "path": "SomeApp.dmg"},
    {"type": "open", "path": "SomeApp.dmg"},
])
def test_dry_run_reports_and_does_nothing(release, step):
    ok, log = inst.run_step(step, "Apps", release, dry_run=True)
    assert ok and log.startswith("（预演，未执行）")
    assert "SomeApp" in log or "Setup" in log


def test_run_all_dry_run_walks_every_step(release):
    steps = [{"type": "bottle", "name": "Apps", "path": ""},
             {"type": "mount_dmg", "path": "SomeApp.dmg"}]
    res = inst.run_all(steps, "Apps", release, dry_run=True)
    assert res["dry_run"] is True
    assert res["ok"] is True
    assert len(res["steps"]) == 2


def test_run_all_stops_at_the_first_failure(monkeypatch, release):
    calls = []

    def fake(step, bottle, path, dry_run=False):
        calls.append(step["type"])
        return (step["type"] != "install_pkg"), "x"

    monkeypatch.setattr(inst, "run_step", fake)
    res = inst.run_all([{"type": "bottle"}, {"type": "install_pkg"},
                        {"type": "open"}], "Apps", release)
    assert res["ok"] is False
    assert calls == ["bottle", "install_pkg"]      # never reaches "open"


def test_describe_step_names_the_real_command(release):
    d = inst.describe_step({"type": "install_pkg", "path": "Setup.pkg"}, "Apps", release)
    assert d.startswith("installer -pkg ") and d.endswith("-target /")


def test_heuristic_plan_prefers_dmg(release):
    pr = inst.probe(release)
    steps = inst.heuristic_steps(pr)
    assert steps[0]["type"] == "mount_dmg"
    assert steps[0]["path"] == "SomeApp.dmg"
