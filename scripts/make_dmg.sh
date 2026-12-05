#!/bin/zsh
# 打一个能发给别人的 magnet.ai dmg
#
#   ./make_dmg.sh                     # ad-hoc 签名（免费，用户首次要手动放行一次）
#   CODESIGN_ID="Developer ID Application: X (TEAMID)" NOTARY_PROFILE=magnet ./make_dmg.sh
#                                     # 真签名 + 公证（用户双击就开）
#
# 输出：<repo>/dist/magnet.ai-<version>.dmg
set -eu
REPO=${REPO:-$HOME/src/magnet.ai}
OUT=${OUT:-$REPO/dist}
CODESIGN_ID=${CODESIGN_ID:--}          # "-" = ad-hoc
NOTARY_PROFILE=${NOTARY_PROFILE:-}

cd "$REPO"
VER=$(/usr/bin/python3 -c 'import re,sys;print(re.search(r"^version\s*=\s*\"(.+?)\"",open("pyproject.toml").read(),re.M).group(1))')
STAGE=$(mktemp -d /tmp/magnet-dmg.XXXXXX)
APP="$STAGE/magnet.ai.app"
DMG="$OUT/magnet.ai-$VER.dmg"
mkdir -p "$OUT"
trap 'rm -rf "$STAGE"' EXIT

echo "== 1/5 生成 .app（$VER）"
/usr/bin/python3 -m magnet_ai.bundle --dest "$STAGE" >/dev/null
[ -d "$APP" ] || { echo "app 没生成"; exit 1; }
du -sh "$APP"

echo "== 2/5 签名（$CODESIGN_ID）"
if [ "$CODESIGN_ID" = "-" ]; then
  codesign --force --deep --sign - "$APP"
else
  # 公证要求：带时间戳 + hardened runtime
  codesign --force --deep --options runtime --timestamp --sign "$CODESIGN_ID" "$APP"
fi
codesign --verify --deep --strict --verbose=2 "$APP" 2>&1 | tail -2

echo "== 3/5 组装磁盘镜像"
ln -sfn /Applications "$STAGE/Applications"     # 用户拖一下就装
cp -f "$REPO/assets/icon.png" "$STAGE/.VolumeIcon.png" 2>/dev/null || true
hdiutil create -volname "magnet.ai" -srcfolder "$STAGE" -ov -format UDZO -quiet "$DMG"
hdiutil verify "$DMG" 2>&1 | tail -1

if [ -n "$NOTARY_PROFILE" ]; then
  echo "== 4/5 公证（这会等几分钟）"
  xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG"
  xcrun stapler validate "$DMG"
else
  echo "== 4/5 跳过公证（ad-hoc：用户首次要「系统设置 → 隐私与安全性 → 仍要打开」）"
fi

echo "== 5/5 结果"
printf '  %s\n  %s\n  sha256=%s\n' "$DMG" "$(du -h "$DMG" | cut -f1)" "$(shasum -a 256 "$DMG" | cut -d' ' -f1)"
echo -n "  Gatekeeper: "; spctl -a -vvv -t exec "$APP" 2>&1 | head -1
