#!/usr/bin/env python3
"""装好它 —— 自己钻进发布文件夹里看清楚，再照着做。

顺序：probe（本地硬查） → 回忆（同结构发布用过的手法） → AI 进文件夹看
      → 规整成动作 → 自动逐步执行。

白名单动作（只动 ~/Applications、下载目录和瓶）：
  bottle, unzip, iso, mount_dmg, install_pkg, extract, run_exe, run_sh, open

哪些能跑由 providers 决定：CrossOver / Whisky / 纯 wine 都是一个 provider，
换一个只换表里一行。
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import time

from . import paths
from . import providers
HERE = os.path.dirname(os.path.abspath(__file__))
SAVE = paths.save_dir()
DOWN = paths.downloads()
LEARNED = paths.learned_path()
VENDOR = paths.vendor_dir()

BAD_EXT = (".bin", ".dat", ".cab", ".dll", ".txt", ".nfo", ".url", ".jpg", ".png", ".ico",
           ".ds_store", ".sfv", ".md5", ".lnk")

# Inno 装包（xatab 这类）自带 isskin.dll 皮肤，它依赖 VC6 的 MFC42.DLL。
# 这些运行库不随仓库分发；放进 <data>/vendor/ 就会自动补进瓶。
LEGACY = ("mfc42.dll", "mfc42u.dll", "msvcp60.dll")

TEXT_READ = (".txt", ".nfo", ".md", ".rtf", ".url", ".html", ".htm", ".log")
ACTIONABLE = ("bottle", "unzip", "iso", "mount_dmg", "install_pkg", "extract",
              "run_exe", "run_sh", "open")
EXT_FOR = {"run_exe": (".exe",), "install_pkg": (".pkg",), "unzip": (".zip",),
           "iso": (".iso",), "mount_dmg": (".dmg",), "extract": (".exe",), "open": None}

_WINE = None


def safe_roots():
    """Everywhere a step is allowed to touch. Nothing else gets executed."""
    roots = [paths.downloads(), paths.save_dir(), paths.data_dir(),
             os.path.expanduser("~/Applications")]
    roots += ["/Applications", "/Volumes"]
    return tuple(os.path.realpath(p) for p in roots if p)


def inside(p, roots=None):
    """True only if `p`, after resolving symlinks, really is under a safe root.

    A string check is not enough: a symlink inside the release folder pointing
    at /etc is a string-legal relative path and a real escape. This is the last
    gate before anything is executed.
    """
    if not p:
        return False
    try:
        rp = os.path.realpath(os.path.expanduser(p))
    except OSError:
        return False
    for r in (roots if roots is not None else safe_roots()):
        if rp == r or rp.startswith(r + os.sep):
            return True
    return False


def allowed_here(path):
    """Safe roots plus the release folder the user actually pointed us at."""
    return tuple(safe_roots()) + (os.path.realpath(path),)


def wine_layer(refresh=False):
    """Which wine layer this run uses — resolved once, swappable by config."""
    global _WINE
    if _WINE is None or refresh:
        _WINE = providers.pick_wine()
    return _WINE


def bottle_path(name):
    w = wine_layer()
    return providers.bottle_root(w, name) if w else ""


# ---------------------------------------------------------------- 基础工具
def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _run(cmd, timeout=600, cwd=None, env=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           cwd=cwd, env=env)
    except FileNotFoundError:
        return 127, "%s 不存在" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "超时（%ds）：%s" % (timeout, " ".join(cmd[:2]))
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _osa_str(s):
    """AppleScript 字符串字面量 —— 跟 JSON 不是一回事。

    反斜杠和双引号各自要单独转义；换行在 AppleScript 字符串里没有转义写法，
    直接拒绝，省得拼出一段谁也看不懂、也校验不了的 shell。
    """
    if "\n" in s or "\r" in s:
        raise ValueError("路径里含换行，拒绝为它起管理员 shell")
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _admin(cmd, timeout=1800):
    """需要 root 的安装（pkg 到 /）走系统密码框，用户就在机器前面。"""
    line = cmd if isinstance(cmd, str) else " ".join(shlex.quote(c) for c in cmd)
    try:
        script = "do shell script %s with administrator privileges" % _osa_str(line)
    except ValueError as e:
        return False, str(e)
    rc, out = _run(["osascript", "-e", script], timeout=timeout)
    if rc != 0 and "User canceled" in out:
        return False, "已取消（没给管理员密码）"
    return rc == 0, out


CONFIRM_RUN_ENV = "MAGNET_AI_REQUIRE_CONFIRM_RUN"
DANGEROUS = ("run_sh", "run_exe")     # 这两个会真的执行下载来的代码


def script_preview(full, limit=40):
    """前 N 行给人在执行前看一眼。读不到就照实说，不假装。"""
    try:
        with open(full, encoding="utf-8", errors="replace") as f:
            out = []
            for i, line in enumerate(f):
                if i >= limit:
                    out.append("…（还有更多，未显示）")
                    break
                out.append(line.rstrip("\n"))
            return "\n".join(out)
    except OSError as e:
        return "（读不出脚本内容：%s）" % e


def _needs_confirm(t):
    return t in DANGEROUS and os.environ.get(CONFIRM_RUN_ENV) == "1"


def _confirm(t, full, confirmer=None):
    """执行下载来代码的那两个动作要过闸。返回 (ok, note)。

    默认（没设环境变量）行为不变；设了 MAGNET_AI_REQUIRE_CONFIRM_RUN=1 时，
    没有 confirmer 就拒绝，有 confirmer 就把脚本内容交给人看过再定。
    """
    if not _needs_confirm(t):
        return True, ""
    if confirmer is None:
        return False, ("已拒绝：%s 会执行下载来的代码（设了 %s=1）。"
                       "先看内容再批准，或去掉该环境变量。"
                       % (os.path.basename(full) or t, CONFIRM_RUN_ENV))
    preview = script_preview(full) if t == "run_sh" else ""
    try:
        approved = bool(confirmer(t, full, preview))
    except Exception as e:  # noqa: BLE001
        return False, "确认出错：%s" % e
    return approved, ("用户已确认" if approved else
                      "已拒绝：用户选择不执行 %s" % (os.path.basename(full) or t))


def run_script(full, admin=False, timeout=1800, allowed=None):
    """跑发布包里的 .sh/.tool/无后缀补丁：先拷到可写目录，再 chmod +x 执行。

    `allowed` 是允许的根目录；不传就只认 safe_roots（下载目录 / 镜像 / 数据目录），
    这样即使执行前脚本被换成指向别处的符号链接，也会被挡下。
    """
    if not os.path.exists(full):
        return False, "找不到 %s" % full
    if not inside(full, allowed):
        return False, "拒绝执行：%s 不在允许的目录里（可能是符号链接逃逸）" % full
    tmp = paths.tmp_dir(create=True)
    dst = os.path.join(tmp, os.path.basename(full))
    try:
        shutil.copy2(full, dst)
        os.chmod(dst, 0o755)
    except OSError as e:
        return False, "拷不出来（只读镜像？）：%s" % e
    if admin:
        line = "cd %s && ./%s" % (shlex.quote(os.path.dirname(dst)), shlex.quote(os.path.basename(dst)))
        return _admin(line, timeout=timeout)
    rc, out = _run([dst], timeout=timeout, cwd=os.path.dirname(dst))
    if rc in (126, 127):  # 没有 shebang 的老补丁，退回 sh
        rc, out = _run(["/bin/sh", dst], timeout=timeout, cwd=os.path.dirname(dst))
    return rc == 0, (out or "已执行")[-800:]


def ensure_legacy(bottle):
    """把 VC6 运行库补进瓶子（只补缺的），返回补了哪些。没有就跳过。"""
    if not os.path.isdir(VENDOR) or not bottle:
        return []
    sysdir = os.path.join(bottle_path(bottle), "drive_c", "windows", "syswow64")
    if not os.path.isdir(sysdir):
        return []
    added = []
    for name in LEGACY:
        dst = os.path.join(sysdir, name)
        src = os.path.join(VENDOR, name)
        if not os.path.exists(dst) and os.path.exists(src):
            try:
                shutil.copy2(src, dst)
                added.append(name)
            except OSError:
                pass
    return added


def innoextract():
    """原生 innoextract 优先（不用 wine）；否则退回瓶里的 exe。"""
    native = shutil.which("innoextract")
    if native:
        return native, ""
    exe = os.path.join(VENDOR, "innoextract.exe")
    if os.path.exists(exe) and providers.wine_exe(wine_layer() or {}):
        return exe, "wine"
    return "", ""


def find_release(label, extra=None):
    """在下载目录里找这个标题对应的发布文件夹。

    先认「规范化之后一模一样」的文件夹（同名多版本里，这个最不容易错）；退而
    求其次按 token 覆盖率排，覆盖率不到一半就不认——宁可不装，也不装错一个同名
    不同组的目录。
    """
    want = [t for t in _norm(label).split() if len(t) > 2]
    exact = _norm(label)
    best = None            # (score, path)
    for root in paths.release_roots() + ([extra] if extra else []):
        if not root or not os.path.isdir(root):
            continue
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for name in names:
            p = os.path.join(root, name)
            if not os.path.isdir(p):
                continue
            hay = _norm(name)
            if exact and hay == exact:
                return p
            hit = sum(1 for t in want if t in hay)
            score = hit / max(1, len(want)) if want else 0
            if hit and (best is None or score > best[0]):
                best = (score, p)
    return best[1] if best and best[0] >= 0.5 else None


def tree(path, depth=2):
    out = []
    base_depth = path.rstrip("/").count("/")
    for root, dirs, files in os.walk(path):
        d = root.rstrip("/").count("/") - base_depth
        if d >= depth:
            dirs[:] = []
        dirs[:] = [x for x in dirs if not x.startswith(".")]
        rel = os.path.relpath(root, path)
        for f in files:
            if f.lower().endswith(BAD_EXT) or f == ".DS_Store":
                continue
            full = os.path.join(root, f)
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            out.append({"path": os.path.join(rel, f) if rel != "." else f,
                        "size": size, "ext": os.path.splitext(f)[1].lower()})
        if len(out) > 160:
            break
    out.sort(key=lambda x: (x["ext"] not in (".exe", ".dmg", ".iso", ".zip", ".rar", ".pkg"),
                            -x["size"]))
    return out[:60]


def _read_text(p, limit=1800):
    try:
        if os.path.getsize(p) > 400_000:
            return ""
        with open(p, encoding="utf-8", errors="ignore") as f:
            return f.read(limit)
    except OSError:
        return ""


def readme(path):
    cands = []
    for root, dirs, files in os.walk(path):
        if root.rstrip("/").count("/") - path.rstrip("/").count("/") >= 2:
            dirs[:] = []
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            low = f.lower()
            if low.endswith(TEXT_READ) and "discord" not in low:
                cands.append(os.path.join(root, f))
    cands.sort(key=lambda p: (0 if re.search(r"how to install|readme|install|安装", p, re.I) else 1,
                              p.count("/")))
    if not cands:
        return None, ""
    return os.path.relpath(cands[0], path), _read_text(cands[0])


# ---------------------------------------------------------------- 本地硬查
def probe(path):
    """不靠 AI 先把事实摸清：里面到底有什么、是不是 Inno/NSIS、说明写了什么。"""
    p = {"path": path, "dir": os.path.basename(path), "files": tree(path, depth=3),
         "apps": [], "pkgs": [], "dmgs": [], "exes": [], "isos": [], "archives": [],
         "txt": "", "txt_path": "", "inno": False, "nsis": False, "gb": 0.0, "deep": []}
    for f in p["files"]:
        low = f["path"].lower()
        full = os.path.join(path, f["path"])
        p["gb"] += f["size"] / 1e9
        if low.endswith(".app") or "/.app/" in low:
            p["apps"].append(f["path"])
        elif low.endswith(".pkg"):
            p["pkgs"].append(f["path"])
        elif low.endswith(".dmg"):
            p["dmgs"].append(f["path"])
        elif low.endswith(".exe"):
            p["exes"].append(f["path"])
            head = b""
            try:
                if f["size"] < 400e6:
                    with open(full, "rb") as fh:
                        head = fh.read(400_000)
            except OSError:
                pass
            if b"Inno Setup" in head:
                p["inno"] = True
            if b"Nullsoft" in head:
                p["nsis"] = True
        elif low.endswith(".iso"):
            p["isos"].append(f["path"])
        elif low.endswith((".zip", ".rar", ".7z")):
            p["archives"].append(f["path"])
    for root, dirs, files in os.walk(path):
        if root.rstrip("/").count("/") - path.rstrip("/").count("/") >= 4:
            dirs[:] = []
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in dirs:
            if name.endswith(".app"):
                p["deep"].append(os.path.relpath(os.path.join(root, name), path))
    p["txt_path"], p["txt"] = readme(path)
    return p


def kind_key(p):
    """发布结构指纹：同一种打包方式，装的套路完全一样。"""
    tags = []
    for key, tag in (("dmgs", "dmg"), ("pkgs", "pkg"), ("isos", "iso"), ("archives", "arc")):
        if p.get(key):
            tags.append(tag)
    if p.get("exes"):
        tags.append("inno" if p.get("inno") else "exe")
    if p.get("apps") or p.get("deep"):
        tags.append("app")
    return "+".join(sorted(set(tags))) or "unknown"


# ---------------------------------------------------------------- 记忆
def _learn_load():
    try:
        with open(LEARNED, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _learn_save(key, steps, note="", bottle="", kind=""):
    d = _learn_load()
    d[key] = {"steps": steps, "note": note, "bottle": bottle, "kind": kind,
              "ts": int(time.time())}
    os.makedirs(os.path.dirname(LEARNED), exist_ok=True)
    try:
        with open(LEARNED, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _usable(steps, path):
    if not steps:
        return False
    for s in steps:
        p = s.get("path") or ""
        if s["type"] in ("run_exe", "install_pkg", "unzip", "iso", "mount_dmg", "open"):
            if p and not os.path.exists(os.path.join(path, p)) and not p.startswith("/Volumes/"):
                return False
    return True


# ---------------------------------------------------------------- AI：进文件夹看
PLAN_PROMPT = """你是 macOS 安装工程师。用户已经把发布包下载到下面这个文件夹了，
你现在**就在这个文件夹里**（cwd 已经切过去了），可以用 terminal 随便看。

先自己动手看清楚，不许猜、不许问人：
  ls -la; find . -maxdepth 3 -type f | head -50
  file *; du -sh *
  cat "How to Install.txt" / README / *.nfo（有就看，作者的说明优先级最高）
  .dmg  → hdiutil imageinfo "x.dmg" | head -20   （看里面是 .app 还是 .pkg）
  .pkg  → pkgutil --payload-files "x.pkg" | head -30
  .exe  → 判断安装器类型：strings -a "x.exe" | grep -i -m3 "Inno Setup\\|Nullsoft"
  .zip/.rar → 7z l "x.zip" | head -30（没有 7z 就 unzip -l）
  setup.exe 旁边有没有 data*.bin（有 = Inno 重打包，直接 innoextract，别跑安装器）

看完之后只输出 JSON，一个字的解释都不要，不要 markdown 代码块：
{"bottle":"英文瓶名","kind":"game|software","structure":"一句话说清这包怎么装的",
 "steps":[{"type":"mount_dmg|install_pkg|extract|run_exe|run_sh|bottle|unzip|iso|open",
           "path":"相对路径","name":"瓶名","note":"≤20字中文，说这步在干什么",
           "admin":false,"post":[{"type":"run_sh","path":"镜像内的相对路径","admin":true}]}],
 "warnings":["≤30字中文风险"]}

铁律：
- path 只能是**这个文件夹里的相对路径**，必须是上面命令真实看到的。绝对路径一律禁止，
  /Volumes/… 和 /Applications/… 这种执行的时候根本不存在，写了等于没写。
- 不要输出 note 步骤。note 是给人看的，不是步骤；每一步都必须是能执行的动作。
- dmg 里是 .app：一步 mount_dmg，path 指最外层 dmg 文件；程序会自己追里层 dmg、把 app 拷进 ~/Applications。
  补丁写死了 /Applications 路径的话，这一步加 "dest":"/Applications"，会弹一次管理员密码装到系统目录。
- dmg 里带 patch / 授权工具：不要单开一步，写进那一步的 post，
  path 用**镜像内**的相对路径，需要 root 就 admin:true。
- dmg 里是 .pkg，或文件夹里直接有 .pkg：Setup 的 pkg 一步 install_pkg，补丁的 pkg 再一步 install_pkg。
- Windows 游戏/软件：bottle → (inno 就 extract，否则 run_exe setup.exe) → 补丁目录里的 run_exe → run_exe 主程序。
- run_exe 只给 .exe；.sh / .tool / 无后缀的可执行文件用 run_sh。
- 3~6 步，装完能直接用的那种。不要「请手动…」「建议…」这种废话步骤。
"""


def _agent_plan(label, path, cfg, ai, pr):
    listing = "\n".join("- %s (%.0fMB)" % (f["path"], f["size"] / 1e6) for f in pr["files"][:40])
    user = ("标题：%s\n文件夹：%s\n\n我这边粗略看到的清单：\n%s\n\n"
            "作者说明（%s）：\n%s\n\n现在自己进去核实，然后给 JSON。"
            % (label, path, listing or "（空）", pr["txt_path"] or "无", pr["txt"] or "无"))
    try:
        raw = ai.complete(PLAN_PROMPT + "\n\n" + user, cfg, timeout=420, cwd=path)
    except Exception as e:  # noqa: BLE001
        return {"steps": [], "warnings": ["AI 没起来：%s" % str(e)[:80]], "err": str(e)[:200]}
    d = ai._extract_json(raw) if hasattr(ai, "_extract_json") else None
    return d if isinstance(d, dict) else {"steps": [], "warnings": ["AI 没给 JSON"],
                                          "raw": (raw or "")[:300]}


def _clean_steps(raw_steps, path, pr=None):
    """AI 写的东西要过一遍闸：编的路径、执行时才存在的绝对路径、后缀不对的，全扔。"""
    steps = []
    for s in (raw_steps or [])[:8]:
        t = str(s.get("type") or "").strip()
        if t not in ACTIONABLE:
            continue
        rel = str(s.get("path") or "").replace("\\", "/").strip()
        if t == "bottle":
            if rel or (pr is not None and not pr.get("exes")):
                continue  # 没有 exe 就不用建瓶
        else:
            if not rel or rel.startswith("/") or ".." in rel.split("/"):
                continue  # 绝对路径跑的时候不存在；越界的不认
            full = os.path.join(path, rel)
            if not os.path.exists(full) or not inside(full, (os.path.realpath(path),)):
                continue  # 编出来的路径，或者是条通向别处的符号链接
            want = EXT_FOR.get(t)
            if want and not rel.lower().endswith(want):
                continue
        step = {"type": t, "path": rel, "name": str(s.get("name") or "")[:40],
                "note": str(s.get("note") or "")[:60]}
        if s.get("admin"):
            step["admin"] = True
        if str(s.get("dest") or "") == "/Applications":
            step["dest"] = "/Applications"
        post = []
        for q in (s.get("post") or [])[:3]:
            qt = str(q.get("type") or "").strip()
            qp = str(q.get("path") or "").replace("\\", "/").strip()
            if qt not in ("run_sh", "run_exe") or not qp or qp.startswith("/") or ".." in qp.split("/"):
                continue
            post.append({"type": qt, "path": qp, "admin": bool(q.get("admin"))})
        if post:
            step["post"] = post
        steps.append(step)
    return steps


# ---------------------------------------------------------------- 兜底：不用 AI 也能装
def heuristic_steps(pr):
    steps = []
    exe_main = None
    if pr["dmgs"]:
        return [{"type": "mount_dmg", "path": pr["dmgs"][0], "name": "", "note": "挂载并安装"}]
    if pr["pkgs"]:
        setup = [x for x in pr["pkgs"] if "crack" not in x.lower() and "serial" not in x.lower()]
        crack = [x for x in pr["pkgs"] if x not in setup]
        for x in setup:
            steps.append({"type": "install_pkg", "path": x, "name": "", "note": "装主程序"})
        for x in crack:
            steps.append({"type": "install_pkg", "path": x, "name": "", "note": "应用补丁"})
        return steps
    if pr["apps"] or pr["deep"]:
        app = pr["apps"][0] if pr["apps"] else pr["deep"][0]
        return [{"type": "open", "path": app, "name": "", "note": "启动 App"}]
    if pr["isos"]:
        return [{"type": "iso", "path": pr["isos"][0], "name": "", "note": "挂载 ISO 后手动装"}]
    if pr["archives"]:
        return [{"type": "unzip", "path": pr["archives"][0], "name": "", "note": "解压"}]
    if pr["exes"]:
        setup = [x for x in pr["exes"] if re.search(r"setup|install", x, re.I)]
        crack = [x for x in pr["exes"] if re.search(r"crack|patch|keygen|serial", x, re.I)]
        main = [x for x in pr["exes"] if x not in setup and x not in crack]
        steps.append({"type": "bottle", "name": "", "path": "", "note": "建瓶"})
        if pr["inno"] and setup:
            steps.append({"type": "extract", "path": setup[0], "name": "", "note": "绕过安装器直接解包"})
            if main:
                exe_main = main[0]
        elif setup:
            steps.append({"type": "run_exe", "path": setup[0], "name": "", "note": "跑安装器（要点下一步）"})
            exe_main = main[0] if main else None
        for x in crack:
            steps.append({"type": "run_exe", "path": x, "name": "", "note": "应用补丁"})
        if exe_main:
            steps.append({"type": "run_exe", "path": exe_main, "name": "", "note": "启动"})
        return steps
    return []


def plan(label, path, cfg, ai):
    pr = probe(path)
    if not pr["files"]:
        return {"ok": False, "why": "这个文件夹里一个文件都看不到（权限或路径不对）",
                "bottle": "Apps", "kind": "software", "dir": path, "files": [],
                "steps": [], "warnings": ["macOS 隐私设置 → 文件与文件夹，让 magnet.ai 能访问「下载文件夹」，然后重试"],
                "readme": "", "structure": "读不到文件，不给方案（不猜）", "source": "本地硬查", "key": "empty"}
    key = kind_key(pr)
    learned = _learn_load().get(key)
    notes = {"structure": "", "source": ""}

    if learned and _usable(learned.get("steps"), path):
        steps = _clean_steps(learned["steps"], path, pr)
        if steps:
            notes.update(structure=learned.get("note") or key, source="记忆")
            return {"bottle": learned.get("bottle") or "Apps",
                    "kind": learned.get("kind") or ("game" if pr["exes"] else "software"),
                    "dir": path, "files": pr["files"], "steps": steps,
                    "warnings": ["用的是上次同结构包成功过的套路（%s）" % key],
                    "readme": pr["txt_path"] or "", "structure": notes["structure"],
                    "source": notes["source"], "key": key}

    d = _agent_plan(label, path, cfg, ai, pr) if (cfg.get("ai", {}).get("mode") != "none") else {}
    steps = _clean_steps(d.get("steps"), path, pr)
    warnings = [str(w)[:80] for w in (d.get("warnings") or [])][:4]
    if not steps:
        steps = _clean_steps(heuristic_steps(pr), path, pr)
        notes["source"] = "本地规则"
        if d.get("err"):
            warnings.append("AI 没参与，按文件结构硬推的")
    else:
        notes["source"] = "AI 进文件夹看过"
    bottle = (d.get("bottle") or "Apps").replace(" ", "") or "Apps"
    kind = d.get("kind") or ("game" if pr["exes"] else "software")
    notes["structure"] = str(d.get("structure") or key)[:120]

    # 兜底补瓶：只要跑 exe，就必须先有瓶
    if any(s["type"] in ("run_exe", "extract") for s in steps) and \
            not any(s["type"] == "bottle" for s in steps):
        steps.insert(0, {"type": "bottle", "name": bottle, "path": "", "note": "建瓶"})
    for s in steps:
        if s["type"] == "bottle" and not s["name"]:
            s["name"] = bottle
        if s["type"] == "bottle" and s["name"]:
            bottle = s["name"]

    return {"bottle": bottle, "kind": kind, "dir": path, "files": pr["files"], "steps": steps,
            "warnings": warnings, "readme": pr["txt_path"] or "",
            "structure": notes["structure"] or key, "source": notes["source"] or "本地规则",
            "key": key}


def remember(res):
    """装成功了再记；记的是套路，不是这次的文件名。"""
    if res.get("steps"):
        _learn_save(res.get("key") or "unknown", res["steps"],
                    res.get("structure") or "", res.get("bottle") or "",
                    res.get("kind") or "")


# ---------------------------------------------------------------- 执行
def _find_in(vol, exts, depth=2):
    hit = []
    base = vol.rstrip("/").count("/")
    for root, dirs, files in os.walk(vol):
        if root.rstrip("/").count("/") - base >= depth:
            dirs[:] = []
        for name in list(dirs) + files:
            if name.lower().endswith(exts):
                hit.append(os.path.join(root, name))
    return hit


def _find_rel(vol, rel):
    """在镜像里按相对路径尾部找文件（镜像内的路径只有挂上才知道）。"""
    rel = rel.strip("/")
    if rel.startswith("/") or ".." in rel.split("/"):
        return []  # 镜像内也不接受越界路径
    hit = _find_in(vol, (os.path.basename(rel),), depth=4)
    good = [h for h in hit if h.endswith("/" + rel)]
    return good or hit


def _attach(dmg):
    rc, out = _run(["hdiutil", "attach", dmg, "-nobrowse", "-readonly", "-noautoopen"],
                   timeout=240)
    if rc != 0:
        return None, out[-400:]
    vol = None
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) > 2 and parts[-1].strip().startswith("/Volumes/"):
            vol = parts[-1].strip()
    if not vol:
        return None, "挂上了但找不到挂载点"
    return vol, "已挂载 %s → %s" % (os.path.basename(dmg), vol)


def describe_step(step, bottle, path):
    """这一*步*到底会跑哪条命令 —— 预演和日志都用它，不另写一份。"""
    t = step.get("type")
    rel = step.get("path") or ""
    full = rel if rel.startswith("/") else os.path.join(path, rel)
    table = {
        "bottle": lambda: "建瓶 %s" % (step.get("name") or bottle),
        "unzip": lambda: "unzip -o %s -d %s" % (full, path),
        "iso": lambda: "hdiutil attach %s -nobrowse -readonly" % full,
        "mount_dmg": lambda: "hdiutil attach %s -nobrowse -readonly，把里面 .app 拷到 ~/Applications、.pkg 交给 installer" % full,
        "install_pkg": lambda: "installer -pkg %s -target /" % full,
        "extract": lambda: "innoextract -d %s/extracted %s" % (os.path.dirname(full), full),
        "run_exe": lambda: "%s %s" % (providers.wine_exe(wine_layer() or {}) or "wine", full),
        "run_sh": lambda: ("%s（拷到 <data>/tmp 后 chmod +x 执行）%s"
                           % (full, ("\n" + script_preview(full)) if os.path.exists(full) else "")),
        "open": lambda: "open %s" % full,
    }
    fn = table.get(t)
    return fn() if fn else "不支持的动作 %s" % t


def pkg_signature(pkg):
    """谁的签名？装之前得说出来 —— 没说出来的信任是假信任。"""
    rc, out = _run(["pkgutil", "--check-signature", pkg], timeout=120)
    text = (out or "").strip().splitlines()
    if rc != 0 or not text:
        return None, "验签取不到（%s）" % ((out or "").strip().splitlines() or ["pkgutil 没输出"])[-1][:80]
    for line in text:
        if "Developer ID Installer" in line or "Apple" in line:
            return True, line.strip()
    return False, "未签名 / 签名不受信任：%s" % text[-1].strip()[:80]


def run_step(step, bottle, path, dry_run=False, confirmer=None):
    """执行一步，返回 (ok, log)。只做白名单动作。"""
    t = step.get("type")
    if dry_run:
        return True, "（预演，未执行）" + describe_step(step, bottle, path)
    if t == "bottle":
        name = step.get("name") or bottle
        w = wine_layer(refresh=True)
        if not w:
            return False, "没装 wine 层（CrossOver / Whisky / wine），跑不了 Windows 程序"
        if os.path.isdir(bottle_path(name)):
            return True, "瓶 %s 已存在，复用" % name
        return providers.create_bottle(w, name)
    if t == "unzip":
        target = os.path.join(path, step["path"])
        rc, out = _run(["unzip", "-o", "-q", target, "-d", path], timeout=1800)
        return rc == 0, out[-400:] or "已解压"
    if t == "iso":
        rc, out = _run(["hdiutil", "attach", os.path.join(path, step["path"]),
                        "-nobrowse", "-readonly"], timeout=180)
        return rc == 0, out[-500:]
    if t == "mount_dmg":
        src = os.path.join(path, step["path"])
        vol, log = _attach(src)
        if not vol:
            return False, log
        try:
            for _ in range(2):
                inner = _find_in(vol, (".dmg",), depth=2)
                if inner and not _find_in(vol, (".app", ".pkg"), depth=2):
                    vol2, log2 = _attach(inner[0])
                    if not vol2:
                        return False, log2
                    _run(["hdiutil", "detach", vol, "-quiet"], timeout=90)
                    vol = vol2
                else:
                    break
            apps = _find_in(vol, (".app",), depth=2)
            logs = []
            if apps:
                dst = "/Applications" if step.get("dest") == "/Applications" else \
                    os.path.expanduser("~/Applications")
                os.makedirs(dst, exist_ok=True)
                name = os.path.basename(apps[0])
                target = os.path.join(dst, name)
                if os.path.exists(target):
                    shutil.rmtree(target, ignore_errors=True)
                rc, out = _run(["ditto", apps[0], target], timeout=1800)
                if rc != 0:
                    ok2, out = _admin(["ditto", apps[0], target])
                    if not ok2:
                        return False, "拷 .app 失败：%s" % out[-300:]
                logs.append("%s → %s" % (name, dst))
            for k in _find_in(vol, (".pkg",), depth=2):
                ok, log = run_step({"type": "install_pkg", "path": k}, bottle, path)
                logs.append(("- " if ok else "✗ ") + log[-200:])
                if not ok:
                    return False, "\n".join(logs)
            for q in (step.get("post") or []):
                hits = _find_rel(vol, q["path"])
                if not hits:
                    logs.append("镜像里没找到 %s" % q["path"])
                    continue
                ok, log = run_script(hits[0], admin=bool(q.get("admin")))
                logs.append(("%s：%s" % (os.path.basename(hits[0]), "ok" if ok else "失败")) + "\n" + log[-300:])
                if not ok:
                    return False, "\n".join(logs)
            if not logs:
                logs.append("已挂载到 %s，里面没有 .app/.pkg，需要你看一眼" % vol)
            return True, "\n".join(logs)
        finally:
            _run(["hdiutil", "detach", vol, "-quiet"], timeout=90)
    if t == "install_pkg":
        pkg = step["path"] if step["path"].startswith("/") else os.path.join(path, step["path"])
        if not os.path.exists(pkg):
            return False, "找不到 pkg：%s" % step["path"]
        if not inside(pkg, allowed_here(path)):
            return False, "拒绝安装：%s 不在允许的目录里（下载目录 / 挂载的镜像 / 这个发布文件夹）" % pkg
        signed, who = pkg_signature(pkg)
        if signed is False and os.environ.get("MAGNET_AI_REQUIRE_SIGNED_PKG") == "1":
            return False, "拒绝安装：%s（设了 MAGNET_AI_REQUIRE_SIGNED_PKG=1）" % who
        rc, out = _run(["installer", "-pkg", pkg, "-target", "/"], timeout=1800)
        out = "签名：%s\n%s" % (who, out)
        if rc == 0:
            return True, "已装：%s" % os.path.basename(pkg)
        if "root" in out.lower() or rc == 1:
            ok, o2 = _admin(["installer", "-pkg", pkg, "-target", "/"])
            return ok, (o2[-400:] or "已装（管理员）")
        return False, out[-400:]
    if t == "extract":
        target = os.path.join(path, step["path"]) if step.get("path") else ""
        if not target or not os.path.exists(target):
            return False, "没找到要解包的安装器"
        tool, mode = innoextract()
        if not tool:
            return False, "需要 innoextract：brew install innoextract（或把 innoextract.exe 放进 %s）" % VENDOR
        outdir = os.path.join(os.path.dirname(target), "extracted")
        os.makedirs(outdir, exist_ok=True)
        if mode == "wine":
            cmd = [providers.wine_exe(wine_layer() or {}), "--bottle", bottle, tool,
                   "-d", "Z:" + outdir, "Z:" + target]
        else:
            cmd = [tool, "-d", outdir, target]
        rc, out = _run(cmd, timeout=7200, cwd=os.path.dirname(target))
        msg = out[-800:]
        if rc != 0:
            return False, msg or "innoextract 失败"
        found = [f for f in os.listdir(outdir) if f.lower().endswith(".exe")]
        return True, (msg + "\n已解包到 %s\n解出的 exe：%s" % (outdir, "、".join(found[:5]) or "无"))
    if t == "run_exe":
        exe = os.path.join(path, step["path"])
        if not os.path.exists(exe):
            return False, "文件不存在：%s" % step["path"]
        if not inside(exe, allowed_here(path)):
            return False, "拒绝执行：%s 不在允许的目录里（可能是符号链接逃逸）" % step["path"]
        ok, note = _confirm("run_exe", exe, confirmer)
        if not ok:
            return False, note
        w = wine_layer()
        wine = providers.wine_exe(w or {})
        if not wine:
            return False, "没装 wine 层（CrossOver / Whisky / wine），跑不了 .exe"
        added = ensure_legacy(bottle)
        cmd = [wine]
        if w["id"] == "crossover":
            cmd += ["--bottle", bottle]
        rc, out = _run(cmd + [exe.replace("/", "\\")], timeout=3600, cwd=os.path.dirname(exe))
        out = out[-1200:]
        if added:
            out = "补了 VC6 运行库：" + "、".join(added) + "\n" + out
        # GUI 安装器正常退出码经常是 0 也可能被 wine 报错，只要窗口跑过就算过
        return (rc == 0 or "wine:" not in out), out or "已启动 %s" % os.path.basename(exe)
    if t == "run_sh":
        full = os.path.join(path, step["path"])
        if not inside(full, allowed_here(path)):
            return False, "拒绝执行：%s 不在允许的目录里（可能是符号链接逃逸）" % step["path"]
        ok, note = _confirm("run_sh", full, confirmer)
        if not ok:
            return False, note
        return run_script(full, admin=bool(step.get("admin")), allowed=allowed_here(path))
    if t == "open":
        p = step["path"] if step["path"].startswith("/") else os.path.join(path, step["path"])
        if not os.path.exists(p):
            return False, "找不到：%s" % step["path"]
        if not inside(p, allowed_here(path)):
            return False, "拒绝打开：%s 不在允许的目录里" % p
        if p.endswith(".app"):
            dst = os.path.join(os.path.expanduser("~/Applications"), os.path.basename(p))
            if os.path.isdir(dst):
                p = dst
        rc, out = _run(["open", p], timeout=120)
        return rc == 0, out[-300:] or "已启动 %s" % os.path.basename(p)
    return False, "不支持的动作 %s" % t


def run_all(steps, bottle, path, on_step=None, dry_run=False, confirmer=None):
    """自动装：按顺序跑，遇到失败就停（不猜着往下装）。dry_run 只报命令不执行。"""
    logs = []
    for i, s in enumerate(steps):
        kw = {"dry_run": dry_run}
        if confirmer is not None:
            kw["confirmer"] = confirmer
        ok, log = run_step(s, bottle, path, **kw)
        if s.get("type") == "bottle" and s.get("name"):
            bottle = s["name"]
        logs.append({"i": i, "type": s.get("type"), "path": s.get("path", ""),
                     "ok": ok, "log": (log or "")[-1200:]})
        if on_step:
            try:
                on_step(i, ok, log)
            except Exception:  # noqa: BLE001
                pass
        if not ok:
            break
    return {"ok": all(x["ok"] for x in logs) and bool(logs), "bottle": bottle,
            "dry_run": bool(dry_run), "steps": logs}