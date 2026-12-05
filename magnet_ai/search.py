"""magnet.ai search layer: drive the indexer, dedupe, keep it honest.

Two legs, and either one alone is enough to return something:
  engines   a qBittorrent-style plugin called as a CLI (config: sources.engines)
  sources   three public direct endpoints (sources.py) — no setup at all

If neither is configured the search says so instead of looking broken.
"""
import concurrent.futures
import json
import os
import re
import subprocess

from . import sources
# the plugin somewhere else, and some do not use qBittorrent at all.
DEFAULT_ENGINES = os.path.expanduser(
    "~/Library/Application Support/qBittorrent/nova3/engines")
ENGINE = "jackettless.py"
PY = "/usr/bin/python3"
CATS = ("all", "movies", "tv", "games", "software", "books", "music", "anime")


def engines_dir(cfg=None):
    d = ((cfg or {}).get("sources") or {}).get("engines") or DEFAULT_ENGINES
    return os.path.expanduser(str(d))


def engine_ready(cfg=None):
    d = engines_dir(cfg)
    return os.path.isfile(os.path.join(d, ENGINE))


def _infohash(magnet):
    m = re.search(r"btih:([0-9A-Za-z]{32,40})", magnet or "")
    return m.group(1).lower() if m else ""


def _run(term, cat, cfg=None, timeout=90):
    d = engines_dir(cfg)
    if not os.path.isfile(os.path.join(d, ENGINE)):
        return []
    cmd = [PY, ENGINE, "search", term, "--cat", cat, "--json"]
    try:
        p = subprocess.run(cmd, cwd=d, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in (p.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def _extra(queries, cfg=None):
    """直连源（TPB / torrents-csv / RarBg）+ 已配置的网关，失败就返回空。"""
    try:
        return sources.fetch([q for q in queries if q.strip()][:3], cfg=cfg)
    except Exception:  # noqa: BLE001
        return []


def _tokens(term):
    out = []
    for t in re.split(r"[^0-9A-Za-z\u4e00-\u9fff]+", term.lower()):
        if not t:
            continue
        if len(t) > 1 or t in ("i", "v", "x", "l"):
            out.append(t)
    return out


def _tok_in(tok, norm):
    """Word-boundary match so 'v' does not match 'v1' or 'version'."""
    return re.search(r"(?<![0-9a-z])" + re.escape(tok) + r"(?![0-9a-z])", norm) is not None


def _one(queries, cat="all", limit=60, cfg=None):
    """Run every query concurrently, merge, drop names that match nothing."""
    queries = [q for q in dict.fromkeys(queries)
               if q.strip() and not re.fullmatch(r"\s*(19|20)\d{2}\s*", q)][:4]
    if cat not in CATS:
        cat = "all"
    raw = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(queries) + 1) as ex:
        futs = [ex.submit(_run, q, cat, cfg) for q in queries]
        extra = ex.submit(_extra, queries, cfg)
        for f in futs:
            raw.extend(f.result())
        try:
            raw.extend(extra.result(timeout=16))
        except Exception:  # noqa: BLE001
            pass

    # strict first: the primary query as a phrase (or all its tokens) must appear;
    # loose fallback only when strict matching leaves almost nothing.
    def _latin(s):
        return sum(1 for c in s if c.isascii() and c.isalnum())

    latin_qs = [q for q in queries if _latin(q) >= 3]
    primary_q = min(latin_qs, key=len) if latin_qs else ""
    primary = set(_tokens(primary_q)) if primary_q else set()
    wanted = set()
    for q in queries:
        wanted.update(_tokens(q))

    def keep_with(low, toks):
        norm = re.sub(r"[._\-\[\]\(\)]+", " ", low)
        norm = re.sub(r"\s+", " ", norm)
        return bool(toks) and all(_tok_in(t, norm) for t in toks)

    def _strict_set(toks):
        got = {}
        for r in raw:
            name = (r.get("name") or "").strip()
            ih = _infohash(r.get("link"))
            if not name or not ih:
                continue
            if keep_with(name.lower(), toks):
                got[ih] = r
        return got

    def _is_year(t):
        return bool(re.fullmatch(r"(19|20)\d\d", t))

    strict_rows = _strict_set(primary) if primary else {}
    if len(strict_rows) < 3:
        relaxed = {t for t in primary if not _is_year(t)}
        if relaxed and relaxed != primary:
            alt = _strict_set(relaxed)
            if len(alt) > len(strict_rows):
                strict_rows = alt
    use_strict = len(strict_rows) > 0

    out = {}
    for r in raw:
        name = (r.get("name") or "").strip()
        ih = _infohash(r.get("link"))
        if not name or not ih:
            continue
        low = name.lower()
        norm = re.sub(r"[._\-\[\]\(\)]+", " ", low)
        norm = re.sub(r"\s+", " ", norm)
        if use_strict:
            if ih not in strict_rows:
                continue
        elif wanted and not any(_tok_in(t, norm) for t in wanted):
            continue
        size = r.get("size") or 0
        try:
            size = int(size)
        except (TypeError, ValueError):
            size = 0
        src = (r.get("engine_url") or "").rstrip("/").split("/")[-1]
        m = re.match(r"^\[([^\]]{2,40})\]\s*(.+)$", name)
        if m:
            src, name = m.group(1), m.group(2).strip()
        rec = {
            "ih": ih,
            "name": name,
            "size": size,
            "seeds": int(r.get("seeds") or 0),
            "leech": int(r.get("leech") or r.get("peers") or 0),
            "magnet": r.get("link"),
            "desc": r.get("desc_link") or "",
            "engine": src or r.get("engine") or "",
            "date": r.get("date") or r.get("publish_date") or "",
        }
        old = out.get(ih)
        if old is None or rec["seeds"] > old["seeds"]:
            out[ih] = rec
    # second pass: same release reposted by several sites -> keep the healthiest copy
    by_title = {}
    for ih, rec in out.items():
        key = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", rec["name"].lower())[:70]
        cur = by_title.get(key)
        if cur is None or rec["seeds"] > cur["seeds"]:
            by_title[key] = rec
    return sorted(by_title.values(), key=lambda r: -r["seeds"])[:limit]


def search(queries, cat="all", limit=60, cfg=None):
    """cat='all' is never sent to the indexers (it multiplies requests and times out);
    we walk the main categories in order and stop once we have enough."""
    if cat and cat != "all":
        return _one(queries, cat, limit, cfg)
    merged, seen = [], set()
    for c in ("games", "software", "movies", "tv"):
        try:
            part = _one(queries, c, limit, cfg)
        except Exception:  # noqa: BLE001
            part = []
        for r in part:
            if r["ih"] in seen:
                continue
            seen.add(r["ih"])
            merged.append(r)
        if len(merged) >= limit:
            break
    merged.sort(key=lambda r: -r["seeds"])
    return merged[:limit]