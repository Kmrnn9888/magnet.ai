#!/usr/bin/env python3
"""把包里这份代码打成真正的 macOS app：/Applications/magnet.ai.app

打进去的是自包含副本，所以 pip 卸了、仓库删了、挪了，app 照样能开。
双击不弹终端，服务在后台起，起来后浏览器自己开（server.main 里做的）。

    python3 -m magnet_ai.bundle              # 装到 /Applications（不可写就 ~/Applications）
    python3 -m magnet_ai.bundle --launch
    python3 -m magnet_ai.bundle --uninstall
"""
import argparse
import os
import plistlib
import shutil
import subprocess

from . import __version__
from . import paths
HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "magnet.ai"
BUNDLE = NAME + ".app"
VERSION = __version__
PORT = 8125

LAUNCH = """#!/bin/bash
# magnet.ai 启动器：后台起服务，起来就退，不留终端窗口
APP_DIR="$(cd "$(dirname "$0")/../Resources/app" && pwd)"
DATA="${MAGNET_AI_HOME:-$HOME/.magnet-ai}"
URL="http://127.0.0.1:%(port)d/"
mkdir -p "$DATA"

alert() {
  /usr/bin/osascript -e "display alert \\"$1\\" message \\"$2\\"" >/dev/null 2>&1
}

if /usr/bin/curl -s -m 1 -o /dev/null "$URL"; then
  /usr/bin/open "$URL"; exit 0
fi

PY=/usr/bin/python3
[ -x "$PY" ] || PY="$(command -v python3)"
if [ -z "$PY" ]; then
  alert "缺 python3" "先在「终端」里跑一次 xcode-select --install，再打开我。"
  exit 1
fi

cd "$APP_DIR" || { alert "magnet.ai 起不来" "app 内容缺失，重装一次。"; exit 1; }
nohup "$PY" -m magnet_ai.server >> "$DATA/server.log" 2>&1 &

i=0
while [ $i -lt 60 ]; do
  if /usr/bin/curl -s -m 1 -o /dev/null "$URL"; then exit 0; fi
  i=$((i+1)); /bin/sleep 0.5
done

alert "magnet.ai 没起来" "看 $DATA/server.log 里的最后几行。"
exit 1
"""

INFO = {
    "CFBundleName": NAME,
    "CFBundleDisplayName": NAME,
    "CFBundleIdentifier": "local.magnet.ai",
    "CFBundleExecutable": "magnet",
    "CFBundleIconFile": "icon.icns",
    "CFBundlePackageType": "APPL",
    "CFBundleShortVersionString": VERSION,
    "CFBundleVersion": VERSION,
    "LSMinimumSystemVersion": "12.0",
    "LSUIElement": True,
    "NSHighResolutionCapable": True,
}


def _dest(dest=None):
    if dest:
        return dest
    for d in ("/Applications", os.path.expanduser("~/Applications")):
        if os.access(d, os.W_OK):
            return d
    return os.path.expanduser("~/Applications")


def _icon(resources):
    # 仓库里有 assets/icon.png；pip 装的话包里没有，图标就跳过，app 结构照样完整
    src = next((p for p in (os.path.join(HERE, "icon.png"),
                            os.path.join(os.path.dirname(HERE), "assets", "icon.png"))
                if os.path.isfile(p)), "")
    sips, iconutil = shutil.which("sips"), shutil.which("iconutil")
    if not (os.path.isfile(src) and sips and iconutil):
        return False
    iconset = os.path.join(resources, "icon.iconset")
    os.makedirs(iconset, exist_ok=True)
    for size in (16, 32, 64, 128, 256, 512, 1024):
        for scale, suffix in ((1, ""), (2, "@2x")):
            px = size * scale
            if px > 1024:
                continue
            out = os.path.join(iconset, "icon_%dx%d%s.png" % (size, size, suffix))
            subprocess.run([sips, "-z", str(px), str(px), src, "--out", out],
                           capture_output=True)
    r = subprocess.run([iconutil, "-c", "icns", iconset,
                        "-o", os.path.join(resources, "icon.icns")], capture_output=True)
    shutil.rmtree(iconset, ignore_errors=True)
    return r.returncode == 0


def build(dest=None):
    root = _dest(dest)
    app = os.path.join(root, BUNDLE)
    if os.path.isdir(app):
        shutil.rmtree(app)
    macos = os.path.join(app, "Contents", "MacOS")
    res = os.path.join(app, "Contents", "Resources")
    inner = os.path.join(res, "app")
    os.makedirs(macos, exist_ok=True)
    os.makedirs(inner, exist_ok=True)

    # 整份包（含 index.html 与 icons）复制进去，import 与资源路径都不用改
    shutil.copytree(HERE, os.path.join(inner, "magnet_ai"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    exe = os.path.join(macos, "magnet")
    with open(exe, "w", encoding="utf-8") as f:
        f.write(LAUNCH % {"port": PORT})
    os.chmod(exe, 0o755)

    with open(os.path.join(app, "Contents", "Info.plist"), "wb") as f:
        plistlib.dump(INFO, f)

    _icon(res)
    paths.data_dir(create=True)
    return app


def uninstall():
    for d in ("/Applications", os.path.expanduser("~/Applications")):
        p = os.path.join(d, BUNDLE)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
            print("删掉了", p)
            return True
    print("没找到已安装的", BUNDLE)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest")
    ap.add_argument("--launch", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args()
    if a.uninstall:
        uninstall()
        return
    app = build(a.dest)
    print("装好了：", app)
    if shutil.which("iconutil") is None:
        print("（这台机器不是 macOS，图标没生成，app 结构是完整的）")
    if a.launch:
        subprocess.run(["open", app])


if __name__ == "__main__":
    main()