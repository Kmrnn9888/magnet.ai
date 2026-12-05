#!/usr/bin/env python3
"""One-shot setup. Meant to be run by an agent, not typed by a person.

    python3 setup.py                    # 只体检，不写任何东西
    python3 setup.py --apply             # 写配置 + 建推荐墙
    python3 setup.py --apply --install-downloader   # 顺带 brew 装一个下载器
    python3 setup.py --apply --test-ai    # 顺便验证那个 CLI 真的能回话

三件事，每件都能单独跳过：
  downloader  找一个下载器；一个都没有就（经同意）装 qBittorrent
  ai          找一个本机 agent CLI，写进 ai.cmd
  catalog     搜一批 macOS 原生软件，把推荐墙填上
"""
import argparse
import json
import os
import shutil
import subprocess
import time

from . import __version__
from . import ai
from . import detect
from . import paths
from . import providers

# 能非交互回一句话的 CLI：(命令名, 模板, 说明)
AGENT_CLIS = [
    ("claude", "{bin} -p {prompt}", "Claude Code"),
    ("codex", "{bin} exec {prompt}", "Codex CLI"),
    ("gemini", "{bin} -p {prompt}", "Gemini CLI"),
    ("opencode", "{bin} run {prompt}", "opencode"),
    ("cursor-agent", "{bin} -p {prompt}", "Cursor agent"),
    ("hermes", "", "hermes（内置支持）"),
]

EXTRA_BIN = [
    os.path.expanduser("~/.local/bin"),
    os.path.expanduser("~/.npm-global/bin"),
    os.path.expanduser("~/.bun/bin"),
    os.path.expanduser("~/.cargo/bin"),
    "/opt/homebrew/bin",
    "/usr/local/bin",
]
BREW = ["/opt/homebrew/bin/brew", "/usr/local/bin/brew"]


_LOG = []
_JSON = False


def _say(msg):
    _LOG.append(str(msg))
    if not _JSON:
        print(msg, flush=True)


def _which(name):
    p = shutil.which(name)
    if p:
        return p
    for d in EXTRA_BIN:
        c = os.path.join(d, name)
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def _brew():
    for b in BREW:
        if os.path.isfile(b):
            return b
    return shutil.which("brew")


def step_downloader(apply, install):
    dl = providers.downloaders()
    if dl:
        _say("下载器：找到 %s（%s）" % (dl[0]["name"], dl[0]["id"]))
        return True
    _say("下载器：一个都没有")
    b = _brew()
    if not install:
        if b:
            _say("        授权的话可以装：%s install --cask qbittorrent" % b)
        else:
            _say("        这台机器没有 Homebrew，只能手动装一个（qBittorrent / Transmission 都行）")
        return False
    if not b:
        _say("        没有 Homebrew，装不了，跳过")
        return False
    _say("        正在装 qBittorrent……（可能要几十秒）")
    try:
        p = subprocess.run([b, "install", "--cask", "qbittorrent"],
                           capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as e:
        _say("        装失败了：%s" % e)
        return False
    if p.returncode != 0:
        tail = ((p.stderr or "") + (p.stdout or "")).strip().splitlines()[-3:]
        _say("        装失败了：" + " / ".join(tail))
        return False
    dl = providers.downloaders()
    if dl:
        _say("        装好了：%s" % dl[0]["name"])
        return True
    _say("        装完但没探到（mdfind 有时会慢一拍，重启页面再看）")
    return False


def step_ai(apply, cfg, test=False):
    cur = (cfg["ai"].get("cmd") or "").strip()
    if cur:
        _say("AI：已经指向 %s" % cur.split()[0])
        return True
    found = None
    for name, tmpl, pretty in AGENT_CLIS:
        p = _which(name)
        if not p:
            continue
        if not tmpl:
            _say("AI：找到 %s（内置支持，用默认调用）" % pretty)
            found = ("", pretty, p)
        else:
            _say("AI：找到 %s → %s" % (pretty, p))
            found = (tmpl.format(bin=p, prompt="{prompt}"), pretty, p)
        break
    if not found:
        _say("AI：本机没有能非交互运行的 agent CLI（claude / codex / gemini / opencode 都没有）")
        _say("     那就先关着：搜索按原词走，安装按固定套路。想开就在设置页填个 key")
        return False

    cmd, pretty, path = found
    if test and path:
        try:
            p = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20)
            ver = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()
            _say("     版本：%s" % (ver[0][:60] if ver else "未知"))
        except (OSError, subprocess.SubprocessError):
            pass
    if not apply:
        _say("     （--apply 时会把它写进 ai.cmd）")
        return True
    cfg["ai"]["mode"] = "agent"
    cfg["ai"]["cmd"] = cmd
    _say("     已写入 ai.cmd")
    return True


# qBittorrent 的配置文件是 Qt 的 INI。只在 [Preferences] 里补缺的键，
# 别的一个字都不动；改之前先存一份 .bak。
QB_WANT = {
    "WebUI\\Enabled": "true",
    "WebUI\\Port": "8080",
    "WebUI\\LocalHostAuth": "false",
    "WebUI\\CSRFProtection": "false",
    "WebUI\\HostHeaderValidation": "false",
}


def _patch_conf(path, want):
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    try:
        i = lines.index("[Preferences]")
    except ValueError:
        lines += ["", "[Preferences]"]
        i = len(lines) - 1
    end = len(lines)
    for j in range(i + 1, len(lines)):
        if lines[j].startswith("["):
            end = j
            break
    changed = []
    for key, val in want.items():
        hit = None
        for j in range(i + 1, end):
            if lines[j].split("=")[0].strip() == key:
                hit = j
                break
        if hit is not None:
            if lines[hit].split("=", 1)[1].strip().lower() != val:
                lines[hit] = "%s=%s" % (key, val)
                changed.append(key)
        else:
            lines.insert(end, "%s=%s" % (key, val))
            end += 1
            changed.append(key)
    if changed:
        shutil.copy2(path, path + ".bak")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return changed


def step_qb(apply):
    """把 qBittorrent 配到「点一下就能收种子」的状态。"""
    if not providers.downloaders():
        _say("qBittorrent：没装，先装再配（--install-downloader）")
        return False
    if not apply:
        _say("qBittorrent：--configure-qbittorrent 会打开它的局域网接口（见 README）")
        return False

    conf = providers.qb_conf_path()
    if not os.path.isfile(conf):
        _say("qBittorrent：还没生成配置（先手动启动它一次，关掉，再跑这条）")
        return False

    _say("qBittorrent：先退出它再改配置")
    subprocess.run(["/usr/bin/osascript", "-e", 'quit app "qBittorrent"'],
                   capture_output=True)
    time.sleep(1.5)
    try:
        changed = _patch_conf(conf, QB_WANT)
    except OSError as e:
        _say("   改配置失败：%s" % e)
        return False
    _say("   改了 %d 项：%s" % (len(changed), "、".join(changed) or "本来就对"))

    subprocess.run(["/usr/bin/open", "-a", "qBittorrent"], capture_output=True)
    for _ in range(20):
        time.sleep(1)
        v = providers.qb_ready()
        if v:
            _say("   起来了：WebUI 在 127.0.0.1:%s（版本 %s）"
                 % (providers.qb_live_port() or "?", v))
            break
    else:
        _say("   WebUI 没起来。手动打开 qBittorrent 一次，再跑这条命令")
        return False

    eng = os.path.join(os.path.expanduser(
        "~/Library/Application Support/qBittorrent/nova3/engines"), "jackettless.py")
    if os.path.isfile(eng):
        _say("   搜索插件在：%s" % eng)
    else:
        _say("   没有搜索插件，搜索会只用内置的三个直连源。")
        _say("   想更全：把 jackettless.py 放进 %s" % os.path.dirname(eng))
    return True


def step_wine():
    ws = providers.wines()
    if not ws:
        _say("wine 层：没装（只有装 Windows 版程序时才需要 CrossOver / Whisky）")
        return
    _say("wine 层：%s" % "、".join(w.get("name") or w.get("id") for w in ws))
    if any(w.get("id") == "highball" for w in ws):
        _say("   Highball 只能手动用：它没有命令行，装 exe 得你自己把它拖进去")


def step_catalog(apply, cfg, max_per_cat=4):
    if not apply:
        _say("推荐墙：--apply 时会去搜一批 macOS 原生软件（约 2–4 分钟）")
        return
    _say("推荐墙：开始搜 %d 个 App……" % (max_per_cat * 6))
    from . import catalog
    fast = {"ai": {"mode": "none"}}  # 首轮不逐条问模型，按做种数取，快
    total = catalog.build(max_per_cat=max_per_cat, cfg=fast)
    if total:
        _say("推荐墙：装好了 %d 个" % total)
    else:
        _say("推荐墙：一条都没搜到。八成是这台机器连不上那几个直连源，"
             "或者还没有索引器插件（设置页可以指定引擎目录）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真的写配置")
    ap.add_argument("--install-downloader", action="store_true", help="经同意后装 qBittorrent")
    ap.add_argument("--test-ai", action="store_true")
    ap.add_argument("--no-catalog", action="store_true")
    ap.add_argument("--max", type=int, default=4, dest="max_per_cat")
    ap.add_argument("--configure-qbittorrent", action="store_true",
                    help="打开 qBittorrent 的局域网接口，之后递种子不再弹窗")
    ap.add_argument("--no-downloader", action="store_true",
                    help="别顺手装下载器（默认会问一句，同意就装）")
    ap.add_argument("--yes", action="store_true", help="不问，直接装下载器")
    ap.add_argument("--install-app", action="store_true",
                    help="打成 /Applications/magnet.ai.app（双击就开，不弹终端）")
    ap.add_argument("--json", action="store_true",
                    help="把体检结果打成 JSON（报 bug 时附上这个）")
    a = ap.parse_args()
    global _JSON
    _JSON = bool(a.json)

    _say("magnet.ai %s" % __version__)
    _say("== 这台机器 ==")
    # 不加 --apply 就一个字节都不写：体检必须是只读的
    m = detect.save() if a.apply else detect.detect()
    from . import platforms
    _say("   " + platforms.machine_line(m))
    _say("   %s %s" % ("已写入" if a.apply else "没写（体检模式）", detect.PATH))

    cfg = ai.load_cfg()
    _say("== 下载器 / AI / 推荐墙 ==")
    step_downloader(a.apply, a.install_downloader)
    if a.configure_qbittorrent:
        step_qb(a.apply)
    step_wine()
    step_ai(a.apply, cfg, a.test_ai)

    if a.apply:
        ai.save_cfg(cfg)
        _say("   设置已写入 %s" % ai.CFG)
    if not a.no_catalog:
        step_catalog(a.apply, cfg, a.max_per_cat)

    if a.install_app and not a.no_downloader:
        from . import bootstrap
        _say("== 顺手装下载器 ==")
        d = bootstrap.run(agree=True if a.yes else None, force=a.configure_qbittorrent)
        _say("   %s" % (d.get("step") or d.get("state") or ""))
        for line in d.get("log", [])[-4:]:
            _say("     " + line)

    if a.install_app:
        _say("== 装成 app ==")
        from . import bundle
        path = bundle.build()
        _say("   %s" % path)

    _say("")
    if a.apply:
        _say("好了。下一步：open /Applications/magnet.ai.app  （或者 magnet-ai）")
    else:
        _say("这只是体检，什么都没改。确认之后跑：magnet-ai-setup --apply --install-app")

    if _JSON:
        print(json.dumps({"version": __version__, "applied": bool(a.apply),
                          "machine": m, "data_dir": paths.data_dir(),
                          "config": paths.config_path(),
                          "log": _LOG}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()