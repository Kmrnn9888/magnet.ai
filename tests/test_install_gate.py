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


# ---- the last gate before execution: re-check that the target didn't turn into
#      a symlink after the plan was made (TOCTOU) ----

def test_run_sh_refuses_a_symlink_that_escapes(release, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "evil.sh").write_text("#!/bin/sh\necho pwned\n", encoding="utf-8")
    os.symlink(str(outside / "evil.sh"), os.path.join(release, "patch.sh"))

    ok, log = inst.run_step({"type": "run_sh", "path": "patch.sh"}, "Apps", release)
    assert not ok and "拒绝执行" in log


def test_run_exe_refuses_a_symlink_that_escapes(release, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "evil.exe").write_bytes(b"MZ")
    os.symlink(str(outside / "evil.exe"), os.path.join(release, "setup.exe"))

    ok, log = inst.run_step({"type": "run_exe", "path": "setup.exe"}, "Apps", release)
    assert not ok and "拒绝执行" in log


# ---- confirmation gate for actions that run downloaded code ----

def test_confirm_gate_refuses_without_a_confirmer(release, monkeypatch):
    with open(os.path.join(release, "patch.sh"), "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\necho hi\n")
    monkeypatch.setenv(inst.CONFIRM_RUN_ENV, "1")

    ok, log = inst.run_step({"type": "run_sh", "path": "patch.sh"}, "Apps", release)
    assert not ok and inst.CONFIRM_RUN_ENV in log


def test_confirm_gate_runs_when_approved(release, monkeypatch):
    with open(os.path.join(release, "patch.sh"), "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\necho ran-ok\n")
    monkeypatch.setenv(inst.CONFIRM_RUN_ENV, "1")
    seen = {}

    def yes(kind, full, preview):
        seen["kind"] = kind
        seen["preview"] = preview
        return True

    ok, log = inst.run_step({"type": "run_sh", "path": "patch.sh"}, "Apps", release,
                            confirmer=yes)
    assert ok and "ran-ok" in log
    assert seen["kind"] == "run_sh" and "echo ran-ok" in seen["preview"]


def test_confirm_gate_refuses_when_denied(release, monkeypatch):
    with open(os.path.join(release, "patch.sh"), "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\necho hi\n")
    monkeypatch.setenv(inst.CONFIRM_RUN_ENV, "1")

    ok, log = inst.run_step({"type": "run_sh", "path": "patch.sh"}, "Apps", release,
                            confirmer=lambda *a: False)
    assert not ok and "已拒绝" in log


def test_gate_is_off_by_default(release, monkeypatch):
    monkeypatch.delenv(inst.CONFIRM_RUN_ENV, raising=False)
    with open(os.path.join(release, "patch.sh"), "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\necho hi\n")
    ok, log = inst.run_step({"type": "run_sh", "path": "patch.sh"}, "Apps", release)
    assert ok


def test_script_preview_shows_the_head(release):
    with open(os.path.join(release, "patch.sh"), "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\necho one\necho two\n")
    p = inst.script_preview(os.path.join(release, "patch.sh"), limit=2)
    assert p.splitlines()[0] == "#!/bin/sh"


# ---- AppleScript quoting is not JSON quoting ----

def test_osa_str_escapes_quotes_and_backslashes():
    assert inst._osa_str('a"b\\c') == '"a\\"b\\\\c"'


def test_osa_str_rejects_newlines():
    with pytest.raises(ValueError):
        inst._osa_str("a\nb")


# ---- find_release: exact name wins, weak match is refused ----

def test_find_release_prefers_the_exact_folder(tmp_path):
    root = tmp_path / "dl"
    root.mkdir()
    (root / "Some.App.1.0.Extra").mkdir()
    (root / "Some.App.1.0").mkdir()

    got = inst.find_release("Some.App.1.0", extra=str(root))
    assert got is not None
    assert os.path.basename(got) == "Some.App.1.0"


def test_find_release_refuses_a_weak_match(tmp_path):
    root = tmp_path / "dl"
    root.mkdir()
    (root / "totally.different.thing").mkdir()

    assert inst.find_release("Alpha Beta Gamma", extra=str(root)) is None
