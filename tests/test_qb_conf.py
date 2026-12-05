"""Where qBittorrent keeps its config — it differs per platform, so don't hardcode one.

Regression: the path used to be written as
``~/Library/Application Support/qBittorrent/qBittorrent/config/qBittorrent.conf``
(one ``qBittorrent/`` level too many, the Windows-style layout). On macOS the file
sits one level up, so ``--configure-qbittorrent`` reported "配置文件找不到" forever
while the file was right next door, and the UI's retry button could never succeed.
"""
import os

from magnet_ai import providers


def test_prefers_the_macos_layout(monkeypatch, tmp_path):
    macos = tmp_path / "Library" / "Application Support" / "qBittorrent"
    macos.mkdir(parents=True)
    (macos / "qBittorrent.conf").write_text("[Preferences]\nGeneral\\StartUp=0\n")
    monkeypatch.setenv("HOME", str(tmp_path))

    assert providers.qb_conf_path() == str(macos / "qBittorrent.conf")


def test_still_accepts_the_legacy_nested_path(monkeypatch, tmp_path):
    legacy = (tmp_path / "Library" / "Application Support" / "qBittorrent"
              / "qBittorrent" / "config")
    legacy.mkdir(parents=True)
    (legacy / "qBittorrent.conf").write_text("[Preferences]\n")
    monkeypatch.setenv("HOME", str(tmp_path))

    assert providers.qb_conf_path() == str(legacy / "qBittorrent.conf")


def test_macos_layout_wins_when_both_exist(monkeypatch, tmp_path):
    base = tmp_path / "Library" / "Application Support" / "qBittorrent"
    (base / "qBittorrent" / "config").mkdir(parents=True)
    (base / "qBittorrent.conf").write_text("[Preferences]\n")
    (base / "qBittorrent" / "config" / "qBittorrent.conf").write_text("[Preferences]\n")
    monkeypatch.setenv("HOME", str(tmp_path))

    assert providers.qb_conf_path() == str(base / "qBittorrent.conf")


def test_missing_conf_reports_the_canonical_location(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    got = providers.qb_conf_path()

    assert got.endswith(os.path.join("Library", "Application Support",
                                     "qBittorrent", "qBittorrent.conf"))
    assert not os.path.isfile(got)
