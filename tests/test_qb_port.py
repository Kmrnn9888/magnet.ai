"""Which port the qBittorrent WebUI is on — ask the log, never assume.

Regression: the code assumed 8080 and waited 30 seconds for it. An official macOS build
came up on 8081 (its default port was taken, so it picked another) and logged
``WebUI: Now listening on IP: *, port: 8081`` — the config said 8080, the config was
wrong, and the user was told to "点重试" forever.
"""
import pytest

from magnet_ai import providers

LOG_LINE = "(N) 2026-12-05T16:02:12 - WebUI: Now listening on IP: *, port: %d\n"


@pytest.fixture(autouse=True)
def _clear_cache():
    providers._QB_LIVE.clear()
    yield
    providers._QB_LIVE.clear()


class FakeResp:
    def __init__(self, body):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_log(tmp_path, monkeypatch, text):
    log = tmp_path / "qbittorrent.log"
    log.write_text(text)
    monkeypatch.setattr(providers, "qb_log_path", lambda: str(log))
    return log


def test_port_comes_from_the_last_listening_line(tmp_path, monkeypatch):
    _fake_log(tmp_path, monkeypatch, LOG_LINE % 8080 + LOG_LINE % 8081)
    assert providers.qb_webui_port_from_log() == 8081


def test_no_listening_line_means_unknown(tmp_path, monkeypatch):
    _fake_log(tmp_path, monkeypatch, "(N) just starting up\n")
    assert providers.qb_webui_port_from_log() is None


def test_missing_log_is_not_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(providers, "qb_log_path", lambda: str(tmp_path / "nope.log"))
    assert providers.qb_webui_port_from_log() is None
    assert providers.qb_webui_enabled_in_log() is False


def test_ready_tries_the_logged_port_first_and_remembers_it(tmp_path, monkeypatch):
    _fake_log(tmp_path, monkeypatch, LOG_LINE % 9099)
    seen = []

    def fake_urlopen(url, timeout=2):
        seen.append(url)
        if ":9099" in url:
            return FakeResp(b'"v5.0.0"')
        raise OSError("nope")

    monkeypatch.setattr(providers.urllib.request, "urlopen", fake_urlopen)

    assert providers.qb_ready() == "v5.0.0"
    assert providers.qb_live_port() == 9099
    assert ":9099" in seen[0]


def test_ready_falls_through_to_the_default_port(tmp_path, monkeypatch):
    _fake_log(tmp_path, monkeypatch, "(N) no webui here\n")

    def fake_urlopen(url, timeout=2):
        if ":8080" in url:
            return FakeResp(b'"v4.6.0"')
        raise OSError("nope")

    monkeypatch.setattr(providers.urllib.request, "urlopen", fake_urlopen)

    assert providers.qb_ready() == "v4.6.0"
    assert providers.qb_live_port() == 8080


def test_nothing_listening_reports_none_and_clears_the_cache(tmp_path, monkeypatch):
    _fake_log(tmp_path, monkeypatch, LOG_LINE % 8081)
    monkeypatch.setattr(providers.urllib.request, "urlopen",
                        lambda url, timeout=2: (_ for _ in ()).throw(OSError("nope")))

    assert providers.qb_ready() is None
    assert providers.qb_live_port() is None
