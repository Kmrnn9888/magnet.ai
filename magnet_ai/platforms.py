"""Can it run here? Rules, not verdicts.

Each title says what it NEEDS; the answer is computed against this machine
(`~/.magnet-ai/machine.json`). Nobody's conclusion is hard-coded, so the same table
is right on a base M4 and on a Mac Studio — and wrong for neither.

Adding a title: one line, stating the requirement, not the result.
"""
from . import detect
#      "win"  → Windows only, needs a wine layer
#      "both" → Mac build exists and is preferred
# needs: gpu      wants discrete-class graphics
#        ram16    wants 16 GB or more
#        sysimage it is an OS image, not an application
REQ = {
    # 建筑
    "AutoCAD 2026": {"os": "both", "note": "Win 版走 wine；Mac 版原生"},
    "Revit 2026": {"os": "win", "needs": ["ram16"], "note": "只有 Windows 版"},
    "SketchUp 2026": {"os": "mac"},
    "Rhino 8": {"os": "mac"},
    "ArchiCAD": {"os": "mac"},
    "Vectorworks": {"os": "mac"},
    "Twinmotion": {"os": "mac"},
    "Lumion": {"os": "win", "needs": ["gpu"], "note": "只有 Windows 版，吃显卡"},
    "Enscape": {"os": "win", "needs": ["gpu"]},
    "3ds Max": {"os": "win"},
    "V-Ray": {"os": "win", "note": "插件，跟宿主走"},
    # 创意
    "Photoshop 2026": {"os": "win", "note": "Mac 版走官方；这里的包是 Windows 版"},
    "Illustrator 2026": {"os": "win"},
    "Premiere Pro 2026": {"os": "win", "needs": ["ram16"]},
    "After Effects 2026": {"os": "win", "needs": ["ram16"]},
    "Lightroom Classic": {"os": "win"},
    "DaVinci Resolve Studio": {"os": "mac"},
    "Final Cut Pro": {"os": "mac"},
    "Logic Pro": {"os": "mac"},
    "Cinema 4D": {"os": "mac"},
    "Affinity Photo": {"os": "mac"},
    "Capture One": {"os": "mac"},
    "InDesign 2026": {"os": "win"},
    "Affinity Publisher": {"os": "mac"},
    # 开发
    "IntelliJ IDEA": {"os": "mac"},
    "PyCharm": {"os": "mac"},
    "WebStorm": {"os": "mac"},
    "Navicat Premium": {"os": "mac"},
    "Postman": {"os": "mac"},
    "Sublime Text": {"os": "mac"},
    "JetBrains 全家桶": {"os": "mac"},
    # 系统
    "Windows 11": {"os": "win", "needs": ["sysimage"], "note": "是系统镜像，不是应用"},
    "Parallels Desktop": {"os": "mac"},
    "VMware Fusion": {"os": "mac"},
    "CleanMyMac": {"os": "mac"},
    "Little Snitch": {"os": "mac"},
    "iStat Menus": {"os": "mac"},
    "Alfred": {"os": "mac"},
    "Downie": {"os": "mac"},
    "Keka": {"os": "mac"},
    # 办公
    "Office 2024": {"os": "win", "note": "Office for Mac 另有原生版"},
    "Office 2021": {"os": "win"},
    "Acrobat Pro": {"os": "win"},
    "PDF Expert": {"os": "mac"},
    "WPS Office": {"os": "mac"},
    "Bluebeam Revu": {"os": "win"},
    # 音频
    "Ableton Live": {"os": "mac"},
    "FL Studio": {"os": "win"},
    "Komplete": {"os": "mac"},
    "Serum": {"os": "both", "note": "VST，Windows 版也可用"},
    # 游戏
    "赛博朋克 2077": {"os": "both", "note": "Mac 原生版优先"},
    "艾尔登法环": {"os": "win", "note": "wine + D3DMetal，可联机"},
    "博德之门 3": {"os": "mac"},
    "黑神话 悟空": {"os": "win", "needs": ["gpu"]},
    "荒野大镖客 2": {"os": "win", "needs": ["gpu"], "note": "要引擎补丁，标准 wine 卡加载"},
    "巫师 3": {"os": "win", "note": "用经典 DX11 启动"},
    "GTA V": {"os": "win", "needs": ["kernel-ac"], "note": "需 -nobattleye，线上不可用"},
    "只狼": {"os": "win"},
    "霍格沃茨之遗": {"os": "win", "needs": ["gpu"]},
    "极限竞速 地平线 5": {"os": "win", "needs": ["gpu"]},
    "Cities: Skylines II": {"os": "win", "needs": ["gpu"]},
    # 插件
    "Nik Collection": {"os": "win", "note": "PS/LR 插件，随宿主"},
    "Topaz Photo AI": {"os": "both"},
    "Luminar Neo": {"os": "both"},
    "Neat Video": {"os": "win"},
    "Element 3D": {"os": "win"},
    "Trapcode Suite": {"os": "win"},
    "Corona Renderer": {"os": "win", "note": "3ds Max 渲染器，随宿主走"},
}

# unknown titles fall back to what the category usually is
DEFAULT = {
    "建筑": {"os": "win"}, "创意": {"os": "win"}, "开发": {"os": "mac"},
    "系统": {"os": "mac"}, "办公": {"os": "win"}, "音频": {"os": "both"},
    "游戏": {"os": "win"}, "插件": {"os": "win"},
}

BADGE = {"native": "Mac 原生", "wine": "wine 可跑", "risky": "勉强可跑",
         "no": "本机不行", "unknown": "没测过"}


def _base_chip(chip):
    """M1/M2/M3/M4 without Pro/Max/Ultra = the small GPU."""
    chip = (chip or "").lower()
    if not chip:
        return False
    return "apple" in chip and not any(x in chip for x in ("pro", "max", "ultra"))


def verdict(label, cat="", machine=None):
    """(plat, run, why) — computed, never stored."""
    m = machine or detect.load()
    req = REQ.get(label) or DEFAULT.get(cat) or {"os": "win"}
    oses, needs = req.get("os", "win"), req.get("needs") or []
    why = req.get("note") or ""

    if m.get("platform") != "mac":
        return oses, "unknown", "只在 macOS 上测过"

    if "sysimage" in needs:
        return oses, "no", why or "是系统镜像，不是应用"
    if oses in ("mac", "both"):
        return oses, "native", why or "有 Mac 原生版"
    if not m.get("wine"):
        return oses, "no", "这是 Windows 版，本机没装 wine 层（CrossOver / Whisky / wine）"

    soft = [w for w in needs if w in ("gpu", "ram16")]
    if "kernel-ac" in needs:
        return oses, "wine", (why or "需要绕过内核反作弊") + "；单机可，联机不行"
    if "gpu" in soft and _base_chip(m.get("chip")):
        return oses, "risky", (why or "吃显卡") + "；本机是基础款芯片，帧数会很难看"
    if "ram16" in soft and (m.get("ram_gb") or 0) < 16:
        return oses, "risky", (why or "吃内存") + "；本机内存不够"
    return oses, "wine", why or "Windows 版，wine 可跑"


def machine_line(m=None):
    """One line for the page header: what magnet.ai thinks this machine is."""
    m = m or detect.load()
    bits = [m.get("chip") or "未知芯片"]
    if m.get("ram_gb"):
        bits.append("%sGB" % m["ram_gb"])
    if m.get("macos"):
        bits.append("macOS " + str(m["macos"]))
    bits.append(("wine: " + m["wine"]) if m.get("wine") else "没装 wine 层")
    bits.append(("下载器: " + m["downloader"]) if m.get("downloader") else "没找到下载器")
    return " · ".join(bits)