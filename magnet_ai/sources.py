#!/usr/bin/env python3
"""额外的种子源 —— 直连公开 API/页面，绕开 jackettless 那套插件。

本机实测能通的只有这几个（其余如 1337x / YTS / EZTV / nyaa 在这张网里直接连不上）：
  TPB    apibay.org       JSON
  CSV    torrents-csv.com JSON（开放数据集，量极大，部分较旧）
  RarBg  therarbg.to      HTML
"""
import json
import re
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/18.0 Safari/605.1.15")
TIMEOUT = 9


def _get(url, raw=False, timeout=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as r:
        data = r.read()
    return data if raw else data.decode("utf-8", "ignore")


def _mk(name, ih, size, seeds, leech, engine):
    ih = (ih or "").upper()
    if not re.fullmatch(r"[0-9A-F]{40}", ih):
        return None
    magnet = (f"magnet:?xt=urn:btih:{ih}&dn={urllib.parse.quote(name)}"
              f"&tr=udp%3A%2F%2Ftracker.opentrackr.org%3A1337%2Fannounce"
              f"&tr=udp%3A%2F%2Fopen.stealth.si%3A80%2Fannounce")
    return {"name": name, "link": magnet, "size": int(size or 0),
            "seeds": int(seeds or 0), "peers": int(leech or 0), "engine": engine}


def tpb(q):
    url = "https://apibay.org/q.php?q=" + urllib.parse.quote(q) + "&cat=0"
    out = []
    for it in json.loads(_get(url) or "[]"):
        r = _mk(it.get("name", ""), it.get("info_hash"), it.get("size"),
                it.get("seeders"), it.get("leechers"), "TPB")
        if r:
            out.append(r)
    return out


def csv(q):
    url = ("https://torrents-csv.com/service/search?q=" + urllib.parse.quote(q) + "&size=40")
    data = json.loads(_get(url) or "{}")
    out = []
    for it in data.get("torrents", []):
        r = _mk(it.get("name", ""), it.get("infohash"), it.get("size_bytes"),
                it.get("seeders"), it.get("leechers"), "CSV")
        if r:
            out.append(r)
    return out


def rarbg(q):
    url = ("https://therarbg.to/get-posts/keywords:" + urllib.parse.quote(q) + ":nsfw:no/")
    html = _get(url)
    out = []
    ih = r"([0-9a-fA-F]{40})"
    for m in re.finditer(r"<h5><a[^>]*>(?P<name>[^<]+)</a>", html):
        seg = html[m.end():m.end() + 3000]
        h = re.search(r"btih:" + ih, seg)
        s = re.search(r"([\d.]+)\s*(GB|MB)", seg)
        if not h:
            continue
        size = 0
        if s:
            size = float(s.group(1)) * (1024 ** 3 if s.group(2) == "GB" else 1024 ** 2)
        r = _mk(m.group("name").strip(), h.group(1), size, 0, 0, "RarBg")
        if r:
            out.append(r)
    return out


# ---------------------------------------------------------------- 网关（Prowlarr / Jackett）
# 这俩都是本机聚合器：一个地址、一个 key，背后几十个 tracker。用户自己挑源，
# 我们只把结果规整成跟直连源一样的形状（name/link/size/seeds/peers/engine）。

def _infohash_from(s):
    m = re.search(r"btih:([0-9A-Za-z]{32,40})", s or "")
    return m.group(1) if m else ""


def prowlarr(cfg, q, timeout=None):
    """Prowlarr 的 JSON 搜索 API（/api/v1/search）。key 走 X-Api-Key 头。"""
    base = (cfg.get("url") or "").rstrip("/")
    if not base:
        return []
    url = base + "/api/v1/search?type=search&query=" + urllib.parse.quote(q)
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/json",
        "X-Api-Key": str(cfg.get("api_key") or ""),
    })
    with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as r:
        data = json.loads(r.read().decode("utf-8", "ignore") or "{}")
    out = []
    for it in data.get("results") or []:
        title = it.get("title") or ""
        ih = it.get("infoHash") or _infohash_from(it.get("magnetUrl") or it.get("guid") or "")
        r = _mk(title, ih, it.get("size"), it.get("seeders"), it.get("leechers"), "Prowlarr")
        if not r:
            continue
        link = it.get("magnetUrl") or ""
        if link.startswith("magnet:"):
            r["link"] = link
        out.append(r)
    return out


def jackett(cfg, q, timeout=None):
    """Jackett 的 Torznab 端点（/api/v2.0/indexers/all/results/torznab/api）。"""
    import xml.etree.ElementTree as ET
    base = (cfg.get("url") or "").rstrip("/")
    if not base:
        return []
    url = (base + "/api/v2.0/indexers/all/results/torznab/api"
           + "?apikey=" + urllib.parse.quote(str(cfg.get("api_key") or ""))
           + "&t=search&q=" + urllib.parse.quote(q))
    try:
        root = ET.fromstring(_get(url, timeout=timeout))
    except ET.ParseError:
        return []
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        size = item.findtext("size") or item.findtext("{*}size") or 0
        ih, seeds, leech, link = "", 0, 0, ""
        for el in item.iter():
            local = el.tag.rsplit("}", 1)[-1]
            if local == "attr":
                nm, val = el.get("name") or "", el.get("value") or ""
                if nm == "infohash":
                    ih = val
                elif nm in ("seeders", "seeds"):
                    seeds = val
                elif nm in ("peers", "leechers"):
                    leech = val
            elif local == "link" and not link:
                link = (el.text or "").strip()
        if not ih:
            ih = _infohash_from(link or item.findtext("guid") or "")
        r = _mk(title, ih, size, seeds, leech, "Jackett")
        if not r:
            continue
        if link.startswith("magnet:"):
            r["link"] = link
        out.append(r)
    return out


def _gateways(cfg):
    """配置了的网关，每个返回 (名字, 单查询函数)。没配就空。"""
    s = (cfg or {}).get("sources") or {}
    out = []
    pr = s.get("prowlarr") or {}
    if isinstance(pr, dict) and pr.get("url"):
        out.append(("Prowlarr", lambda q: prowlarr(pr, q)))
    jk = s.get("jackett") or {}
    if isinstance(jk, dict) and jk.get("url"):
        out.append(("Jackett", lambda q: jackett(jk, q)))
    return out


SOURCES = [("TPB", tpb), ("CSV", csv), ("RarBg", rarbg)]


def fetch(queries, cfg=None, deadline=10):
    """并发抓所有源（含已配置的网关），任一失败只是少几条，不抛出。"""
    import concurrent.futures as cf
    queries = [q for q in queries if q.strip()]
    jobs = [(n, f, q) for q in queries for n, f in SOURCES]
    jobs += [(n, f, q) for q in queries for n, f in _gateways(cfg)]
    if not jobs:
        return []
    out = []
    with cf.ThreadPoolExecutor(max_workers=min(8, len(jobs))) as ex:
        futs = {ex.submit(f, q): n for n, f, q in jobs}
        try:
            for fu in cf.as_completed(futs, timeout=deadline + 4):
                try:
                    out.extend(fu.result() or [])
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001  (as_completed 超时：保留已拿到的)
            pass
    return out
