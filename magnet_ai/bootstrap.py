#!/usr/bin/env python3
"""第一次打开时，顺手把下载器装上并配好。

用户装完 app 双击，看到的是网页。这一步在后台跑，进度写进
<data>/bootstrap.json，页面轮询它显示一行字——不弹终端、不弹系统弹窗，
除非找不到下载器、需要问一句「要不要装」。

    python3 -m magnet_ai.bootstrap            # 该问就问
    python3 -m magnet_ai.bootstrap --yes      # 不问，直接装
    python3 -m magnet_ai.bootstrap --no       # 不问，跳过
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

from . import paths
from . import providers

STATE = paths.bootstrap_path()
QB_APP = "/Applications/qBittorrent.app"
DONE = ("ready", "skipped")


def load():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(state, step="", log=None):
    d = {"state": state, "step": step, "log": log or [], "t": round(time.time())}
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        tmp = STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE)
    except OSError:
        pass
    return d


def _add(log, msg):
    log.append(msg)
    return log


def _osascript(script):
    try:
        r = subprocess.run(["/usr/bin/osascript", "-e", script],
                           capture_output=True, text=True, timeout=120)
        return r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return False, ""


def _ask():
    """问一句要不要装。找不到人问（没图形界面）就当没说。"""
    ok, out = _osascript(
        'display dialog "你还差一个下载器。要我顺手装上 qBittorrent 吗？'
        '装好我会把它配成「点一下就自动收种子」的样子。" '
        'buttons {"先不用", "装"} default button "装" with title "magnet.ai" '
        'with icon note giving up after 120')
    if not ok:
        return False
    return "button returned:装" in out


def _brew():
    for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"):
        if os.access(p, os.X_OK):
            return p
    return shutil.which("brew")


def _install(log):
    brew = _brew()
    if not brew:
        _add(log, "这台机器没有 Homebrew，我不替你乱装")
        subprocess.run(["/usr/bin/open", "https://www.qbittorrent.org/download"],
                       capture_output=True)
        _save("failed", "没有 Homebrew。浏览器里下个 qBittorrent 装上，回来点重试", log)
        return False
    _add(log, "brew install --cask qbittorrent")
    try:
        r = subprocess.run([brew, "install", "--cask", "qbittorrent"],
                           capture_output=True, text=True, timeout=900)
    except subprocess.SubprocessError:
        _save("failed", "装的时候超时了，点重试再来一次", log)
        return False
    tail = [line for line in (r.stdout or "").splitlines() if line.strip()][-3:]
    for line in tail:
        _add(log, "  " + line)
    if not os.path.isdir(QB_APP):
        _save("failed", "装完了但没找到 qBittorrent.app，点重试", log)
        return False
    return True


def _ensure_conf(log):
    """全新装完还没有配置文件——先开一次让它生成，再关掉。"""
    conf = providers.qb_conf_path()
    if os.path.isfile(conf):
        return True
    _add(log, "先开一次让它生成配置")
    subprocess.run(["/usr/bin/open", "-a", "qBittorrent"], capture_output=True)
    for _ in range(20):
        time.sleep(1)
        if os.path.isfile(conf):
            break
    else:
        # 没等到就别把用户的应用留在前台干等
        _osascript('quit app "qBittorrent"')
        return False
    _osascript('quit app "qBittorrent"')
    time.sleep(2)
    return os.path.isfile(conf)


def configure(log, port=providers.QB_PORT):
    """打开 WebUI，让「加入下载」走接口而不是弹窗。"""
    from . import setup as setup_mod

    if providers.qb_ready(port):
        _add(log, "接口已经通了（127.0.0.1:%d）" % port)
        return True
    if not _ensure_conf(log):
        _save("failed", "qBittorrent 还没生成配置：从启动台打开它一次，再点重试", log)
        return False
    _add(log, "退出 qBittorrent，改配置")
    _osascript('quit app "qBittorrent"')
    time.sleep(2)
    try:
        changed = setup_mod._patch_conf(providers.qb_conf_path(), setup_mod.QB_WANT)
    except OSError as e:
        _save("failed", "配置写不进去：%s" % e, log)
        return False
    _add(log, "改了 %d 项：%s" % (len(changed), "、".join(changed) or "本来就对"))
    subprocess.run(["/usr/bin/open", "-a", "qBittorrent"], capture_output=True)
    for _ in range(30):
        time.sleep(1)
        v = providers.qb_ready(port)
        if v:
            _add(log, "接口活了（%s）" % v)
            eng = os.path.join(os.path.expanduser(
                "~/Library/Application Support/qBittorrent/nova3/engines"), "jackettless.py")
            _add(log, "搜索插件：%s" % ("在" if os.path.isfile(eng) else "没有，只用内置三个源"))
            return True
    # 配置对、进程也起来了，接口却始终不通。先分清两种完全不同的情况：
    #   a) 它压根没启动 WebUI —— 那再怎么点重试都没用，回落到弹窗递种子，如实说；
    #   b) 它启动了，只是端口不是我们猜的那个 —— 改端口，别让用户去背这个锅。
    port = providers.qb_webui_port_from_log()
    if port and providers.qb_ready(port):
        _add(log, "它开在 127.0.0.1:%d，记下来" % port)
        _save("ready", "qBittorrent 已就绪（127.0.0.1:%d），点「加入下载」自动收种子" % port, log)
        return True
    if providers.qb_webui_enabled_in_log():
        _add(log, "日志里说 WebUI 起来过（%s），但这会儿连不上" % (port or "端口未知"))
        _save("failed", "WebUI 起来过又断了，重启一次 qBittorrent 再点重试", log)
        return False
    _add(log, "日志里没有 WebUI 启动记录：这个 qBittorrent 没开 Web 界面")
    _add(log, "加入下载会改成弹窗方式递给它：会弹一次确认框，多点一下")
    _save("ready", "这个 qBittorrent 没开 Web 界面；加入下载会弹窗递给它", log)
    return True


def _ready_step():
    """「就绪」这句要说实话：走接口和只能弹窗，是两种体验。"""
    if providers.qb_ready():
        port = providers.qb_live_port()
        return "qBittorrent 已就绪（127.0.0.1:%s），点「加入下载」自动收种子" % (port or "8080")
    return "这个 qBittorrent 没开 Web 界面：加入下载会弹一次确认框"


def run(agree=None, force=False):
    old = load()
    if old.get("state") == "running" and not force:
        return old
    if sys.platform != "darwin":
        # 别在非 mac 上落盘，否则拿去 Mac 用会以为已经跳过了
        return {"state": "skipped", "step": "自动配置只在 macOS 上做", "log": []}

    log = []
    _save("running", "看看你现在有什么", log)
    rows = providers.downloaders()
    if rows:
        name = rows[0]["name"]
        _add(log, "已经装了：%s" % name)
        if rows[0].get("id") == "qbittorrent":
            if configure(log):
                return _save("ready", _ready_step(), log)
            return load()
        return _save("ready", "%s 可用，不用动" % name, log)

    if agree is None:
        _save("running", "等你说一声", log)
        agree = _ask()
        if not agree:
            return _save("skipped", "先不装。想装的时候点一下就行", log)
    elif not agree:
        return _save("skipped", "跳过了", log)

    _save("running", "装 qBittorrent", log)
    if not _install(log):
        return load()
    _save("running", "装好了，开始配置", log)
    if not configure(log):
        return load()
    return _save("ready", _ready_step(), log)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--yes", action="store_true", help="不问，直接装")
    g.add_argument("--no", action="store_true", help="不问，跳过")
    ap.add_argument("--force", action="store_true", help="忽略上次的结果重跑")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.status:
        print(json.dumps(load(), ensure_ascii=False, indent=1))
        return
    agree = True if a.yes else (False if a.no else None)
    d = run(agree=agree, force=a.force)
    print(d.get("step") or d.get("state"))
    for line in d.get("log", []):
        print("  " + line)


if __name__ == "__main__":
    main()