"""Which tools this machine actually has — asked as capability, not product.

Two tables, both plain data. Adding a client is one dict, not a branch:
  DOWNLOADERS  something that can take a magnet link
  WINES        something that can run a Windows .exe

Nothing here decides "which is best". That is a rule's job (see platforms.py
and install.py). This module only answers "what is here".
"""
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request

APPLICATIONS = ("/Applications", os.path.expanduser("~/Applications"))


def _sh(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (p.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def app_by_bundle(bundle_id):
    """LaunchServices knows where an app lives, whatever folder it sits in."""
    if not bundle_id:
        return ""
    out = _sh(["mdfind", "kMDItemCFBundleIdentifier == '%s'" % bundle_id])
    for line in out.splitlines():
        line = line.strip()
        if line.endswith(".app") and os.path.isdir(line):
            return line
    return ""


def app_by_name(name):
    for root in APPLICATIONS:
        p = os.path.join(root, name)
        if os.path.isdir(p):
            return p
    return ""


# ------------------------------------------------------------------ downloaders
# handoff: how a magnet gets into this client
#   "open"    -> open -a <app> <magnet>       (works for most macOS clients)
#   "copy"    -> put it on the clipboard and say so
DOWNLOADERS = [
    {"id": "qbittorrent", "name": "qBittorrent", "bundle": "org.qbittorrent.qBittorrent",
     "app": "qBittorrent.app", "system": "qbittorrent://", "handoff": "open"},
    {"id": "transmission", "name": "Transmission", "bundle": "org.m0k.transmission",
     "app": "Transmission.app", "system": "transmission://", "handoff": "open"},
    {"id": "motrix", "name": "Motrix", "bundle": "net.xmcy.Motrix",
     "app": "Motrix.app", "system": "motrix://", "handoff": "open"},
    {"id": "folx", "name": "Folx", "bundle": "com.eltima.Folx5",
     "app": "Folx.app", "system": "folx://", "handoff": "open"},
    {"id": "deluge", "name": "Deluge", "bundle": "org.deluge-torrent.deluge",
     "app": "Deluge.app", "system": "", "handoff": "open"},
    {"id": "vuze", "name": "Vuze", "bundle": "com.vuze.Vuze.60837509",
     "app": "Vuze.app", "system": "vuze://", "handoff": "open"},
]


def downloaders():
    """Every known client that is actually installed, in table order."""
    found = []
    for row in DOWNLOADERS:
        path = app_by_bundle(row["bundle"]) or app_by_name(row["app"])
        if path:
            found.append(dict(row, path=path))
    return found


def pick_downloader(cfg=None):
    """User's choice first, then whatever is installed, then nothing."""
    cfg = cfg or {}
    want = ((cfg.get("downloader") or {}).get("prefer") or "").strip().lower()
    found = downloaders()
    for row in found:
        if want and row["id"] == want:
            return row
    return found[0] if found else None


# ------------------------------------------------------- qBittorrent WebUI 通道
# 为什么不用 `open magnet:`：那会给 qB 抢焦点、弹「添加种子」窗口、还要手点确定。
# 打开它的局域网接口之后，递种子变成一次本机 HTTP 请求，安静、可重复、能报错。
#
# 配置文件在哪，各平台不一样，别写死一个：
#   macOS    ~/Library/Application Support/qBittorrent/qBittorrent.conf
#   遗留/打包 ~/Library/Application Support/qBittorrent/qBittorrent/config/qBittorrent.conf
#   Linux    ~/.config/qBittorrent/qBittorrent.conf
# 以前这里只写了第二种（多一层 qBittorrent/），于是 macOS 上永远「找不到配置文件」，
# 用户点一百次重试也没用 —— 文件一直在隔壁。
QB_CONF_CANDIDATES = (
    "~/Library/Application Support/qBittorrent/qBittorrent.conf",
    "~/Library/Application Support/qBittorrent/qBittorrent/config/qBittorrent.conf",
    "~/.config/qBittorrent/qBittorrent.conf",
    "~/.local/share/qBittorrent/qBittorrent.conf",
)
QB_API = "http://127.0.0.1:%d/api/v2"
QB_PORT = 8080


def qb_conf_path():
    """第一个真实存在的配置；一个都没有时返回 macOS 的规范位置（用来判断「还没生成」）。"""
    paths = [os.path.expanduser(p) for p in QB_CONF_CANDIDATES]
    for p in paths:
        if os.path.isfile(p):
            return p
    return paths[0]


# 仅为兼容旧引用保留；内部一律走 qb_conf_path()
QB_CONF = os.path.expanduser(QB_CONF_CANDIDATES[0])


def qb_log_path():
    return os.path.expanduser("~/Library/Application Support/qBittorrent/logs/qbittorrent.log")


def qb_webui_port_from_log():
    """端口别猜，问它的日志。

    qB 自己会写 `WebUI: Now listening on IP: *, port: 8081`。端口不一定等于配置里那个：
    默认端口被占的时候它会自己换一个，而改动只落在日志里。所以「配置写了 8080」证明不了
    什么，只有这一行是真的。
    """
    for path in (qb_log_path(), qb_log_path() + ".bak1"):
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 200_000))
                txt = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        hit = None
        for hit in re.finditer(r"WebUI: Now listening on IP: [^,]*, port: (\d+)", txt):
            pass
        if hit:
            return int(hit.group(1))
    return None


def qb_live_port():
    """现在真正在听的那个端口；没探到返回 None。"""
    return _QB_LIVE.get("port")


_QB_LIVE = {}


def qb_ready(port=None, timeout=2):
    """WebUI 通不通。通了返回版本号（并记住端口），没通返回 None。

    不传 port 时按「日志里说的 → 8080 → 8081」依次试。
    """
    tried = set()
    for p in ([port] if port else [qb_webui_port_from_log(), QB_PORT, 8081]):
        if not p or p in tried:
            continue
        tried.add(p)
        try:
            with urllib.request.urlopen(QB_API % p + "/app/version", timeout=timeout) as r:
                ver = r.read().decode().strip().strip('"') or "?"
                _QB_LIVE["port"] = p
                return ver
        except (OSError, urllib.error.URLError, ValueError):
            continue
    _QB_LIVE.pop("port", None)
    return None


def qb_webui_enabled_in_log():
    """它的日志里有没有 WebUI 启动过的痕迹（用来区分「没开」和「开了但连不上」）。"""
    for path in (qb_log_path(),):
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 200_000))
                txt = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        return "WebUI: Now listening on IP" in txt
    return False


def _multipart(fields):
    boundary = "----magnetai%d" % os.getpid()
    body = b""
    for k, v in fields.items():
        body += ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                 % (boundary, k, v)).encode()
    body += ("--%s--\r\n" % boundary).encode()
    return body, "multipart/form-data; boundary=%s" % boundary


def qb_add(magnet, port=None, timeout=15):
    """把磁力丢给 qB。返回 (ok, log)。

    端口不传就用刚才探测到的那个（或日志里那个），别假设 8080。
    """
    port = port or qb_live_port() or qb_webui_port_from_log() or QB_PORT
    body, ctype = _multipart({"urls": magnet})
    req = urllib.request.Request(
        QB_API % port + "/torrents/add", data=body,
        headers={"Content-Type": ctype, "Referer": "http://127.0.0.1:%d" % port})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            txt = r.read().decode(errors="replace").strip()
    except (OSError, urllib.error.URLError) as e:
        return False, "WebUI 拒了：%s" % e
    if txt.lower().startswith("ok"):
        return True, "已交给 qBittorrent（WebUI）"
    if "fails" in txt.lower():
        return False, "qBittorrent 说加不进去（多半是这条种子已经在列表里）"
    return True, "qBittorrent 回了：%s" % (txt[:200] or "空")


def handoff(magnet, cfg=None):
    """Give a magnet to a client. Returns (ok, how, log)."""
    cfg = cfg or {}
    dcfg = cfg.get("downloader") or {}
    custom = (dcfg.get("cmd") or "").strip()
    if custom:
        line = custom.replace("{magnet}", magnet)
        out = _sh(["/bin/sh", "-c", line], timeout=60)
        return True, "cmd", out[-300:] or "已交给自定义下载命令"

    row = pick_downloader(cfg)
    if row:
        # qB 有接口就走接口：不抢焦点、不弹窗
        if row.get("id") == "qbittorrent" and qb_ready():
            ok, log = qb_add(magnet)
            if ok:
                return True, "qbittorrent-api", log
        out = _sh(["open", "-a", row["path"], magnet], timeout=60)
        return True, "app", row["name"]
    if dcfg.get("clipboard", True):
        try:
            p = subprocess.run(["pbcopy"], input=magnet, text=True, timeout=10)
            if p.returncode == 0:
                return True, "clipboard", "没找到下载器，磁力已复制到剪贴板"
        except (OSError, subprocess.SubprocessError):
            pass
    return False, "none", "没有可用的下载器，也没能复制链接"


# ------------------------------------------------------------------------ wines
# Each row knows three things: where it lives, how to make a bottle, how to run.
# A row whose commands are unknown says so instead of guessing — a wrong wine
# invocation is worse than an honest "not supported yet".
def _cx_root():
    return os.path.join(app_by_name("CrossOver.app") or "/Applications/CrossOver.app",
                        "Contents", "SharedSupport", "CrossOver")


WINES = [
    {
        "id": "crossover",
        "name": "CrossOver",
        "bottles": os.path.expanduser("~/Library/Application Support/CrossOver/Bottles"),
        "detect": lambda: app_by_name("CrossOver.app"),
        "create": lambda root, name: [os.path.join(root, "bin", "cxbottle"),
                                       "--bottle", name, "--create", "--template", "win10_64"],
        "run": lambda root: os.path.join(root, "CrossOver-Hosted Application", "wine"),
    },
    {
        "id": "whisky",
        "name": "Whisky",
        "bottles": os.path.expanduser("~/Library/Containers/com.isaacmarovitz.Whisky/Bottles"),
        "detect": lambda: app_by_name("Whisky.app"),
        "create": None,     # no stable CLI; create the bottle in the app once
        "run": lambda root: os.path.join(root, "Contents", "MacOS", "wine64"),
    },
    {
        "id": "wine",
        "name": "Wine (Homebrew)",
        "bottles": os.path.expanduser("~/.wine"),
        "detect": lambda: shutil.which("wine") or "",
        "create": None,     # WINEPREFIX is the bottle; nothing to create up front
        "run": lambda root: shutil.which("wine") or "",
    },
    {
        "id": "highball",
        "name": "Highball",
        "bottles": "",
        "detect": lambda: app_by_name("Highball.app"),
        "create": None,     # TODO: commands not verified yet — see README
        "run": None,
    },
]


def wines():
    """Installed wine layers, with the root path resolved."""
    out = []
    for row in WINES:
        try:
            path = row["detect"]() or ""
        except Exception:  # noqa: BLE001
            path = ""
        if path:
            out.append(dict(row, path=path))
    return out


def pick_wine(cfg=None):
    cfg = cfg or {}
    want = ((cfg.get("wine") or {}).get("prefer") or "").strip().lower()
    found = wines()
    for row in found:
        if want and row["id"] == want:
            return row
    return found[0] if found else None


def bottle_root(wine, name="Apps"):
    """Where a bottle named `name` lives for this layer. Layered, not assumed."""
    if wine["id"] == "wine":
        return wine["bottles"] if name in ("", "Apps") else os.path.expanduser("~/.wine-" + name)
    return os.path.join(wine["bottles"], name)


def create_bottle(wine, name, timeout=240):
    if not wine.get("create"):
        return False, "%s 不支持自动建瓶，先在它自己的界面里建一个叫 %s 的" % (wine["name"], name)
    root = _wine_root(wine)
    rc, out = _run(wine["create"](root, name), timeout=timeout)
    return rc == 0, out[-400:] or "已创建瓶 %s" % name


def wine_exe(wine):
    root = _wine_root(wine)
    fn = wine.get("run")
    if not fn:
        return ""
    try:
        return fn(root) or ""
    except Exception:  # noqa: BLE001
        return ""


def _wine_root(wine):
    p = wine.get("path") or ""
    if wine["id"] == "crossover":
        return os.path.join(p, "Contents", "SharedSupport", "CrossOver")
    return p


def _run(cmd, timeout=600):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return 127, "%s 不存在" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "超时（%ds）" % timeout
    return p.returncode, (p.stdout or "") + (p.stderr or "")