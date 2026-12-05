#!/usr/bin/env python3
"""Build the recommendation wall: one good release per app, macOS builds only.

Every title here is a Mac app. Results that are clearly Windows builds
(.exe / .msi, or no mac marker at all) are dropped — a wall that recommends
an .exe to a Mac user is worse than an empty wall.

    python3 catalog.py                 # 全部，每类最多 6 个
    python3 catalog.py --max 4         # 每类最多 4 个（第一次跑想快）
    python3 catalog.py --cats 影音 效率
"""
import argparse
import concurrent.futures
import json
import os
import re
import time

from . import ai
from . import paths
from . import rules
from . import search

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = paths.catalog_path()

# label, 检索词。检索词带 mac 是因为直连源按英文名索引，带 mac 命中率更高。
CATALOG = {
    "影音": [
        ("IINA", "iina mac"),
        ("VLC", "vlc mac"),
        ("Downie", "downie mac"),
        ("Permute", "permute mac"),
        ("Final Cut Pro", "final cut pro mac"),
        ("Logic Pro", "logic pro mac"),
        ("DaVinci Resolve Studio", "davinci resolve studio mac"),
        ("ScreenFlow", "screenflow mac"),
    ],
    "效率": [
        ("Alfred", "alfred powerpack mac"),
        ("Raycast", "raycast mac"),
        ("Rectangle", "rectangle mac"),
        ("BetterTouchTool", "bettertouchtool mac"),
        ("CleanShot X", "cleanshot x mac"),
        ("Paste", "paste mac"),
        ("Hazel", "hazel mac"),
        ("Keyboard Maestro", "keyboard maestro mac"),
    ],
    "开发": [
        ("Sublime Text", "sublime text mac"),
        ("Nova", "nova panic mac"),
        ("Tower", "tower git mac"),
        ("Dash", "dash mac"),
        ("Transmit", "transmit mac"),
        ("IntelliJ IDEA", "intellij idea mac"),
        ("Navicat Premium", "navicat premium mac"),
    ],
    "设计": [
        ("Sketch", "sketch mac"),
        ("Pixelmator Pro", "pixelmator pro mac"),
        ("Affinity Photo", "affinity photo mac"),
        ("Affinity Designer", "affinity designer mac"),
        ("Capture One", "capture one mac"),
        ("Cinema 4D", "cinema 4d mac"),
    ],
    "办公": [
        ("PDF Expert", "pdf expert mac"),
        ("Microsoft Office 2024", "microsoft office 2024 mac"),
        ("OmniFocus", "omnifocus mac"),
        ("Things", "things 3 mac"),
        ("Scrivener", "scrivener mac"),
    ],
    "系统": [
        ("CleanMyMac", "cleanmymac mac"),
        ("iStat Menus", "istat menus mac"),
        ("Little Snitch", "little snitch mac"),
        ("Keka", "keka mac"),
        ("Bartender", "bartender mac"),
        ("Parallels Desktop", "parallels desktop mac"),
        ("VMware Fusion", "vmware fusion mac"),
    ],
}

CAT_OF = {c: "software" for c in CATALOG}

MAC_HINT = re.compile(r"\.(dmg|pkg)\b|\bmac\s?os\b|\bosx\b|\bmac\b|universal", re.I)
WIN_HINT = re.compile(r"\.(exe|msi)\b|\bwin(dows)?\b|\bx64[-_.]win|win64", re.I)


def is_mac(name):
    """Positive mac marker, and not a Windows build."""
    return bool(MAC_HINT.search(name)) and not WIN_HINT.search(name)


def _year(name):
    ys = [int(y) for y in re.findall(r"(?:19|20)\d{2}", name or "")]
    ys = [y for y in ys if 2005 <= y <= 2030]
    return max(ys) if ys else 0


def pick_one(label, q, cat_hint, cfg):
    try:
        rows = search.search([q], cat_hint, limit=24)
    except Exception:  # noqa: BLE001
        rows = []
    rows = [r for r in rows if is_mac(r["name"])]
    rows = [r for r in rows if (r.get("size") or 0) > 20 * 1024 * 1024]
    if not rows:
        return None
    rules.annotate(rows)
    # 做种数最多的往往是十年前的版本：先看近三年的，没有才退回全部
    fresh = [r for r in rows if _year(r["name"]) >= 2023]
    pool = fresh or rows
    pool.sort(key=lambda r: -r["seeds"])
    cand = [r for r in pool if r.get("verdict") != "no"][:6] or pool[:6]
    best = None
    try:
        out = ai.judge("要 %s 这个 Mac 软件最好的一份" % label, cand, cfg)
        for p in out.get("picks") or []:
            if p.get("v") == "no":
                continue
            for r in cand:
                if r["ih"] == p["ih"]:
                    r["ai_reason"] = p.get("r") or ""
                    best = r
                    break
            if best:
                break
    except Exception:  # noqa: BLE001
        pass
    if best is None:
        best = cand[0]
    return {
        "label": label, "q": q, "name": best["name"], "size": best["size"],
        "seeds": best["seeds"], "leech": best["leech"], "engine": best.get("engine") or "",
        "magnet": best["magnet"], "desc": best.get("desc") or "",
        "verdict": best.get("verdict"), "ai": best.get("ai_reason") or "",
        "tags": [t[0] for t in (best.get("tags") or [])][:3],
    }


def build(cats=None, max_per_cat=6, quiet=False, cfg=None):
    cfg = cfg or ai.load_cfg()
    cats = [c for c in (cats or CATALOG) if c in CATALOG]
    jobs = [(c, label, q) for c in cats for label, q in CATALOG[c]]
    if not quiet:
        print("标题 %d 个，分类 %s" % (len(jobs), "、".join(cats)), flush=True)
    result = {c: [] for c in cats}
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(pick_one, label, q, CAT_OF[c], cfg): (c, label)
                for c, label, q in jobs}
        for f in concurrent.futures.as_completed(futs):
            c, label = futs[f]
            try:
                r = f.result()
            except Exception as e:  # noqa: BLE001
                r = None
                if not quiet:
                    print("  !", label, e, flush=True)
            if r:
                result[c].append(r)
            done += 1
            if not quiet:
                print("  %d/%d %s %s" % (done, len(jobs), label, "ok" if r else "没找到"),
                      flush=True)

    payload = {"built": time.strftime("%Y-%m-%d %H:%M"), "cats": {}}
    icons = {}
    try:
        with open(os.path.join(HERE, "icons.json"), encoding="utf-8") as f:
            icons = json.load(f)
    except (OSError, ValueError):
        pass
    from . import platforms
    for c in cats:
        items = sorted(result[c], key=lambda r: -r["seeds"])[:max_per_cat]
        keep = []
        for it in items:
            plat, run, why = platforms.verdict(it["label"], c)
            it.update(plat=plat, run=run, why=why, badge=platforms.BADGE[run],
                      icon=(icons.get(it["label"]) or {}).get("src", ""))
            if run != "no":
                keep.append(it)
        payload["cats"][c] = keep
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    total = sum(len(v) for v in payload["cats"].values())
    if not quiet:
        print("写好了 %s：%d 个 App，%d 个分类" % (OUT, total, len(cats)), flush=True)
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cats", nargs="*", default=None)
    ap.add_argument("--max", type=int, default=6, dest="max_per_cat")
    a = ap.parse_args()
    build(a.cats, a.max_per_cat)


if __name__ == "__main__":
    main()