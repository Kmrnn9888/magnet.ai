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

SMALL = 200 * 1024 * 1024     # below this a "release" is usually a stub or a fake
FEW_SEEDS = 3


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
    if size and size < SMALL:
        verdict = "warn"
        reasons.append("体积异常小，可能是假种")
    return {"verdict": verdict, "tags": tags, "note": "；".join(reasons)}


def annotate(rows):
    for r in rows:
        r.update(judge(r))
    return rows
