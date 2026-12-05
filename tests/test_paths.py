"""Where state lives: one directory, resolved in one place, moved at most once."""
import os

from magnet_ai import paths


def test_home_defaults_to_dot_magnet_ai():
    assert paths.home() == os.path.join(os.path.expanduser("~"), ".magnet-ai")


def test_env_override_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("MAGNET_AI_HOME", str(tmp_path / "elsewhere"))
    assert paths.home() == str(tmp_path / "elsewhere")


def test_tilde_in_override_is_expanded(monkeypatch):
    monkeypatch.setenv("MAGNET_AI_HOME", "~/custom-state")
    assert paths.home() == os.path.expanduser("~/custom-state")


def test_read_paths_do_not_create_anything(monkeypatch, tmp_path):
    """The read-only setup check must not leave a directory behind."""
    monkeypatch.setenv("MAGNET_AI_HOME", str(tmp_path / "never-created"))
    monkeypatch.setattr(paths, "_DONE", False)
    paths.config_path()
    paths.learned_path()
    paths.db_path()
    assert not os.path.exists(tmp_path / "never-created")


def test_create_makes_the_directory():
    d = paths.data_dir(create=True)
    assert os.path.isdir(d)
    assert paths.tmp_dir(create=True).startswith(d)


def test_legacy_dir_is_copied_once(monkeypatch, tmp_path):
    old = tmp_path / ".radar"
    (old / "vendor").mkdir(parents=True)
    (old / "config.json").write_text('{"ai": {"mode": "none"}}', encoding="utf-8")
    (old / "vendor" / "mfc42.dll").write_bytes(b"x")
    (old / "tmp").mkdir()
    (old / "tmp" / "junk").write_bytes(b"junk")

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("MAGNET_AI_HOME", raising=False)
    monkeypatch.setattr(paths, "_DONE", False)

    new = paths.home()
    assert not os.path.exists(new)
    assert paths.data_dir(create=True) == new

    assert (tmp_path / ".magnet-ai" / "config.json").is_file()
    assert (tmp_path / ".magnet-ai" / "vendor" / "mfc42.dll").is_file()
    assert not (tmp_path / ".magnet-ai" / "tmp").exists()          # scratch not carried over
    assert (tmp_path / ".radar" / "config.json").is_file()          # old one untouched
    assert (tmp_path / ".magnet-ai" / paths.MARKER).is_file()


def test_migration_runs_once_and_never_clobbers(monkeypatch, tmp_path):
    old = tmp_path / ".radar"
    old.mkdir()
    (old / "config.json").write_text("old", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("MAGNET_AI_HOME", raising=False)
    monkeypatch.setattr(paths, "_DONE", False)
    paths.data_dir(create=True)

    written = tmp_path / ".magnet-ai" / "config.json"
    written.write_text("mine", encoding="utf-8")                    # user edited the new one
    (old / "learned.json").write_text("{}", encoding="utf-8")       # appeared in old later

    monkeypatch.setattr(paths, "_DONE", False)
    assert paths.data_dir(create=True)
    assert written.read_text(encoding="utf-8") == "mine"            # not clobbered
    # copy-once: a new file in the old dir is not resurrected. Predictable beats clever;
    # anyone who still uses the old dir has an old install, not a second source of truth.
    assert not (tmp_path / ".magnet-ai" / "learned.json").exists()


def test_bootstrap_progress_lives_with_state():
    assert paths.bootstrap_path() == os.path.join(paths.home(), "bootstrap.json")


def test_db_lives_with_state_not_in_the_package():
    db = paths.db_path()
    assert os.path.dirname(db) == paths.home()
    assert "site-packages" not in db


def test_release_roots_cover_old_and_new_locations():
    roots = paths.release_roots()
    assert paths.save_dir() in roots
    assert paths.downloads() in roots
    assert os.path.expanduser("~/RadarReleases") in roots
    assert len(roots) == len(set(roots))
