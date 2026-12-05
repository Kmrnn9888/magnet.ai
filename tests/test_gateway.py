"""Prowlarr / Jackett gateways: turn a local aggregator into the same row shape
as the direct sources, so the rest of the search layer never knows the difference.

Network is faked; these tests pin the parsing and the config wiring.
"""
import json

from magnet_ai import sources


class _Resp:
    def __init__(self, data):
        self._data = data

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_prowlarr_parses_json_results(monkeypatch):
    ih = "A" * 40
    payload = {"results": [{
        "title": "Some.Movie.1080p",
        "infoHash": ih,
        "size": 1234,
        "seeders": 9,
        "leechers": 2,
        "magnetUrl": "magnet:?xt=urn:btih:" + ih,
    }]}
    monkeypatch.setattr(sources.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp(json.dumps(payload).encode()))

    rows = sources.prowlarr({"url": "http://127.0.0.1:9696", "api_key": "k"}, "q")
    assert len(rows) == 1
    r = rows[0]
    assert r["engine"] == "Prowlarr"
    assert r["name"] == "Some.Movie.1080p"
    assert r["seeds"] == 9 and r["peers"] == 2 and r["size"] == 1234
    assert r["link"].startswith("magnet:")


def test_prowlarr_skips_rows_without_a_hash(monkeypatch):
    payload = {"results": [{"title": "junk", "seeders": 1}]}
    monkeypatch.setattr(sources.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp(json.dumps(payload).encode()))
    assert sources.prowlarr({"url": "http://127.0.0.1:9696"}, "q") == []


JACKETT_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed">
  <channel>
    <item>
      <title>Some.Game-CODEX</title>
      <size>2048</size>
      <link>magnet:?xt=urn:btih:%(ih)s</link>
      <torznab:attr name="infohash" value="%(ih)s"/>
      <torznab:attr name="seeders" value="12"/>
      <torznab:attr name="peers" value="3"/>
    </item>
  </channel>
</rss>"""


def test_jackett_parses_torznab(monkeypatch):
    ih = "B" * 40
    monkeypatch.setattr(sources, "_get", lambda url, raw=False, timeout=None: JACKETT_XML % {"ih": ih})

    rows = sources.jackett({"url": "http://127.0.0.1:9117", "api_key": "k"}, "q")
    assert len(rows) == 1
    r = rows[0]
    assert r["engine"] == "Jackett"
    assert r["name"] == "Some.Game-CODEX"
    assert r["seeds"] == 12 and r["peers"] == 3 and r["size"] == 2048
    assert r["link"].startswith("magnet:")


def test_jackett_tolerates_bad_xml(monkeypatch):
    monkeypatch.setattr(sources, "_get", lambda url, raw=False, timeout=None: "<not xml")
    assert sources.jackett({"url": "http://127.0.0.1:9117"}, "q") == []


def test_gateways_reads_config():
    cfg = {"sources": {"prowlarr": {"url": "http://x"}, "jackett": {"url": ""}}}
    assert [n for n, _ in sources._gateways(cfg)] == ["Prowlarr"]
    assert sources._gateways({}) == []
    assert sources._gateways({"sources": {"prowlarr": "nonsense"}}) == []


def test_fetch_merges_configured_gateways(monkeypatch):
    called = {}

    def fake_prowlarr(cfg, q, timeout=None):
        called["q"] = q
        return [{"name": "X", "link": "magnet:?xt=urn:btih:" + "C" * 40,
                 "size": 1, "seeds": 1, "peers": 0, "engine": "Prowlarr"}]

    monkeypatch.setattr(sources, "prowlarr", fake_prowlarr)
    monkeypatch.setattr(sources, "SOURCES", [])          # isolate: no live endpoints
    cfg = {"sources": {"prowlarr": {"url": "http://x"}}}
    rows = sources.fetch(["hello"], cfg=cfg)
    assert called["q"] == "hello"
    assert any(r["engine"] == "Prowlarr" for r in rows)
