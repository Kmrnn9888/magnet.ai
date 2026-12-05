"""Handing a magnet to a downloader when the qBittorrent WebUI can't be used.

Regression: a repacked qBittorrent with ``Contents/Resources/webui`` stripped can never
serve the WebUI, so ``--configure-qbittorrent`` looped forever on "点重试" and the UI
kept showing a failure. The handoff must degrade to the app/popup path instead of
pretending retry will work.
"""
from magnet_ai import providers


def test_webui_shipped_is_false_when_bundle_lacks_webui(tmp_path, monkeypatch):
    app = tmp_path / "qBittorrent.app"
    (app / "Contents" / "Resources").mkdir(parents=True)
    monkeypatch.setattr(providers, "app_by_name", lambda name: str(app))
    assert providers.qb_webui_shipped() is False


def test_webui_shipped_is_true_for_a_full_bundle(tmp_path, monkeypatch):
    app = tmp_path / "qBittorrent.app"
    (app / "Contents" / "Resources" / "webui").mkdir(parents=True)
    monkeypatch.setattr(providers, "app_by_name", lambda name: str(app))
    assert providers.qb_webui_shipped() is True


def test_handoff_falls_back_to_the_app_when_webui_is_dead(monkeypatch):
    """接口不通时必须走 `open -a`，而不是报错或者干脆什么都不做。"""
    monkeypatch.setattr(providers, "qb_ready", lambda *a, **k: None)
    monkeypatch.setattr(providers, "pick_downloader",
                        lambda cfg=None: {"id": "qbittorrent", "name": "qBittorrent",
                                          "path": "/Applications/qBittorrent.app"})
    calls = []
    monkeypatch.setattr(providers, "_sh", lambda argv, timeout=60: calls.append(argv) or "")

    ok, how, log = providers.handoff("magnet:?xt=urn:btih:" + "0" * 40)

    assert ok is True and how == "app"
    assert calls and calls[0][0] == "open" and calls[0][1] == "-a"


def test_handoff_prefers_the_api_when_it_is_up(monkeypatch):
    monkeypatch.setattr(providers, "qb_ready", lambda *a, **k: "5.0.0")
    monkeypatch.setattr(providers, "qb_add", lambda m, **k: (True, "已交给 qBittorrent（WebUI）"))
    monkeypatch.setattr(providers, "pick_downloader",
                        lambda cfg=None: {"id": "qbittorrent", "name": "qBittorrent",
                                          "path": "/Applications/qBittorrent.app"})
    monkeypatch.setattr(providers, "_sh", lambda argv, timeout=60: (_ for _ in ()).throw(
        AssertionError("接口通了就不该弹窗")))

    ok, how, _ = providers.handoff("magnet:?xt=urn:btih:" + "0" * 40)

    assert ok is True and how == "qbittorrent-api"
