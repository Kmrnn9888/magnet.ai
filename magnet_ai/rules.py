"""Hard rules. Anything that decides 'can this even run' belongs here, not in the LLM.

Three lists, three meanings — keep them apart:

  JAIL           can't work on this machine, or trips a kernel driver → "no"
  GOOD           a quality marker worth showing on the card            → tag only
  RELEASE_GROUP  who repacked it. A fact, not a recommendation          → tag only

``judge()`` used to overwrite its own reasons: a release with a kernel
anti-cheat *and* few seeds lost the anti-cheat note, and the size check could
replace the reason the seed check had just written. Reasons now accumulate, and
nothing softer can overwrite a verdict that already said "no".
"""
import re

# jail = cannot work on this machine / hits a kernel driver
JAIL = [
    (r"hypervisor", "hypervisor 破解", "只跑 Windows 实体机，Wine 无解"),
    (r"\bvbs\.?cmd\b", "hypervisor 破解", "需要 VBS/虚拟化层"),
    (r"\b(linux|gnu/linux)\b|\belf\b|jc141", "Linux 包", "ELF/wineprefix，非 Windows"),
    (r"ricochet", "Ricochet 内核", "CoD MW2019 起，反作弊拒绝"),
    (r"easy ?anti-?cheat|\beac\b", "EAC 内核", "内核驱动，Wine 不加载"),
    (r"battleye", "BattlEye 内核", "线上无解，单机需 -nobattleye"),
    (r"vanguard|valorant", "Vanguard 内核", "拒绝启动"),
    (r"denuvo", "Denuvo", "正版校验，Wine 基本过不去"),
    (r"crackfix|crack ?only|update ?only|仅破解|patch only", "仅补丁", "不含游戏本体"),
]

# quality markers worth showing on the card
GOOD = [
    (r"remux", "REMUX", ""),
    (r"2160p|4k", "4K", ""),
    (r"1080p", "1080p", ""),
    (r"hevc|h\.?265", "HEVC", ""),
    (r"dolby ?vision|\bdv\b", "杜比视界", ""),
    (r"atmos|truehd", "Atmos", ""),
    (r"内封|内嵌|中字|chinese", "中字", ""),
    (r"flac|wav|dsd", "无损", ""),
    (r"epub|pdf|mobi|azw3", "电子书", ""),
    (r"\bmac(os)?\b|dmg|pkg", "Mac 版", ""),
    (r"fitgirl|xatab|dodi|repack", "Repack", ""),
]

# who repacked it: a fact on the card, never a recommendation
RELEASE_GROUP = [
    (r"\bcpy\b", "CPY", ""),
    (r"\bcodex\b", "CODEX", ""),
    (r"\bplaza\b", "PLAZA", ""),
    (r"\brune\b", "RUNE", ""),
    (r"razor1911", "Razor1911", ""),
    (r"fitgirl", "FitGirl", ""),
    (r"xatab", "Xatab", ""),
    (r"\bdodi\b", "DODI", ""),
]

FEW_SEEDS = 3
STUB = 8 * 1024 * 1024          # below this, *anything* is a stub, whatever it is

# A movie under 200MB is suspicious; a 2MB epub is normal. So the "too small to
# be real" line depends on what the release actually is. Keyed by the category
# `category()` guesses from the name; unknown kinds fall back to STUB.
MIN_SIZE = {
    "video":    200 * 1024 * 1024,
    "game":     200 * 1024 * 1024,
    "software":  20 * 1024 * 1024,
    "audio":      5 * 1024 * 1024,
    "ebook":     64 * 1024,
}

# order matters: the first match wins. ebook/audio before video/game so that a
# "Movie OST FLAC" is audio, not a 5MB video.
CATEGORY = [
    ("ebook",    r"epub|mobi|azw3|\bpdf\b|电子书|ebook"),
    ("audio",    r"flac|\bwav\b|\bdsd\b|\bmp3\b|\bost\b|原声|\balbum\b"),
    ("video",    r"2160p|1080p|720p|\b4k\b|remux|blu-?ray|web-?dl|hdtv|hevc|h\.?265|x264|x265|dvdrip"),
    ("game",     r"repack|fitgirl|xatab|\bdodi\b|\bcpy\b|codex|plaza|\brune\b|razor1911|elamigos|online-?fix"),
    ("software", r"\.dmg|\.pkg|\bmac(os)?\b|\.exe\b|setup|installer"),
]

SMALL = MIN_SIZE["video"]       # kept for back-compat; prefer size_floor(name)


def category(name):
    """Guess what a release is, so the size floor fits it. Never raises."""
    low = (name or "").lower()
    for cat, pat in CATEGORY:
        if re.search(pat, low):
            return cat
    return "other"


def size_floor(name):
    """The smallest believable size for this kind of release, in bytes."""
    return MIN_SIZE.get(category(name), STUB)


def _hit(name, table):
    return [(label, why) for pat, label, why in table if re.search(pat, name)]


def judge(rec):
    """Returns {'verdict': 'no'|'warn'|'ok', 'tags': [(label, why)], 'note': str}"""
    name = (rec.get("name") or "").lower()

    jailed = _hit(name, JAIL)
    tags = jailed + _hit(name, GOOD) + _hit(name, RELEASE_GROUP)
    if jailed:
        return {"verdict": "no", "tags": tags,
                "note": "；".join(dict.fromkeys(why for _, why in jailed if why))}

    reasons, verdict = [], "ok"
    if rec.get("seeds", 0) < FEW_SEEDS:
        verdict, reasons = "warn", ["种子太少"]
    size = rec.get("size") or 0
    if size and size < size_floor(name):
        verdict = "warn"
        reasons.append("体积异常小，可能是假种")
    return {"verdict": verdict, "tags": tags, "note": "；".join(reasons)}


def annotate(rows):
    for r in rows:
        r.update(judge(r))
    return rows
