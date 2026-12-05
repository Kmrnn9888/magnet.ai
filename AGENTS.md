# AGENTS.md

给 agent 看的。人是看 README 的。

## What this is

`magnet.ai` — a local web panel on `127.0.0.1:8125` that does two things for a macOS user:

1. **search** — turns one natural-language sentence into a BT/magnet search across the
   local indexer plus three public sources, filters out releases the machine can't run,
   ranks by seeders and the machine's actual specs, returns one magnet.
2. **install** — takes an already-downloaded folder (dmg / pkg / zip / iso / exe mixed
   together, sometimes nested), probes it, plans steps, executes them one at a time.

macOS only. Python 3.9+. No third-party deps. No account. Listens on loopback only.
Source: https://github.com/Kmrnn9888/magnet.ai

## Use this when the user says something like

- "帮我找个 Mac 版的 XXX / 帮我下个 XXX"（software, movie, show, book, music）
- "这个下载下来装不上 / 怎么装 / 里面一堆 dmg 不知道点哪个"
- "我这个 Mac 能不能跑 XXX"
- "qBittorrent 搜不到东西 / 搜出来都是死种"
- English: "find me a torrent / magnet for X on macOS", "install this downloaded app folder"

## Do not use this when

- The user is on Windows or Linux — there is no action layer for those.
- The user wants a streaming/streaming-site answer rather than a local download.
- The user wants you to download copyrighted material on their behalf. This repo ships
  no content and no indexer list; it is a local tool the user points at their own sources.

## Install — 一条命令，幂等，不弹窗

用户把仓库链接丢给你的时候，跑这一块就够。它自己挑路径：已装 → 本地 bin → pipx → 克隆源码。

```bash
set -e
# 1) 挑一条装法
if command -v magnet-ai-setup >/dev/null 2>&1; then
  SETUP="$(command -v magnet-ai-setup)"
elif [ -x "$HOME/.local/bin/magnet-ai-setup" ]; then
  SETUP="$HOME/.local/bin/magnet-ai-setup"
elif command -v pipx >/dev/null 2>&1; then
  pipx install magnet-ai && SETUP="$HOME/.local/bin/magnet-ai-setup"
else
  # 没有 pipx：只要 git + python3（跑着 agent 的机器必有 CLT，所以 python3 一定在）
  git clone --depth 1 https://github.com/Kmrnn9888/magnet.ai /tmp/magnet.ai-install
  cd /tmp/magnet.ai-install && SETUP="python3 -m magnet_ai.setup"
fi

# 2) 只读体检，拿结构化结果（不写任何文件）
$SETUP --json --no-catalog > /tmp/magnet-probe.json
python3 - <<'PY'
import json
d = json.load(open("/tmp/magnet-probe.json")); m = d["machine"]
print("version:", d["version"], "| arch:", m["arch"], "| macOS:", m["macos"],
      "| downloader:", m["downloaders"] or "NONE", "| wine:", m["wine"])
PY

# 3) 真装（--no-downloader 是必须的，见「四件事不要做」第 1 条）
$SETUP --apply --install-app --no-downloader

# 4) 起来，并等它真的应答
open /Applications/magnet.ai.app 2>/dev/null || open "$HOME/Applications/magnet.ai.app"
for i in $(seq 1 60); do
  curl -s -m 1 -o /dev/null http://127.0.0.1:8125/ && { echo "READY http://127.0.0.1:8125/"; break; }
  sleep 1
done
```

`$SETUP` 故意不加引号：源码模式下它是 `python3 -m magnet_ai.setup` 两个词。

### 怎么确认装成了（别只看退出码）

三件同时成立才算成：

1. `curl -s -m 2 -o /dev/null http://127.0.0.1:8125/` 退出码 0 —— 服务活着。
2. `$SETUP --json --no-catalog` 里 `version` 是期望版本、`machine.platform == "mac"`。
3. `defaults read /Applications/magnet.ai.app/Contents/Info.plist CFBundleShortVersionString`
   与 1、2 里的版本一致。

`--json` 的稳定字段：`version` / `applied`(bool) / `machine`{platform,arch,chip,model,
ram_gb,macos,cores,free_gb,wine,wines,downloader,downloaders} / `data_dir` / `config` /
`log`[]。**`log` 是人话，别解析它**，解析上面这些字段。

### 四件事不要做

1. **不要不加 `--no-downloader` 就跑 `--apply --install-app`。** 那会走
   `magnet_ai.bootstrap`，没有下载器时它用 `osascript` 弹模态框问「要不要装 qBittorrent」。
   你答不了，命令会一直挂着。要装下载器就单独一步、先问过用户：
   `$SETUP --configure-qbittorrent --apply`。
2. **不要 `--yes`。** 那等于替用户同意装 Homebrew 包。
3. **不要打印 `~/.magnet-ai/config.json`。** 里面可能有用户的 AI key。
4. **不要替用户下受版权保护的东西。** 仓库不带内容、不带索引器清单，它只是把用户自己
   的源和已下载的文件串起来。用户说「帮我下个 XXX」时，给的是工具和搜索结果。

### 细节（改代码或排查时才需要）

Console scripts：`magnet-ai`（跑服务）· `magnet-ai-mcp`（MCP stdio）· `magnet-ai-setup`
（体检/配置）· `magnet-ai-app`（重建或 `--uninstall` 那个 .app）。也可以
`uvx --from magnet-ai magnet-ai-setup`。

`--install-downloader` 会跑 `brew install --cask qbittorrent`。
`--install-app` 也会跑 `magnet_ai.bootstrap`（除非 `--no-downloader`）：没有下载器时问一次、
用 brew 装、然后配好；首次加载页面时服务在后台线程重跑 bootstrap，页面轮询
`/api/bootstrap` 看进度。

`--configure-qbittorrent` 打开 qBittorrent 的本地 WebUI（`127.0.0.1:8080`，localhost
免认证），磁力改用 HTTP 递给下载器而不是 `open magnet:`。它会退出应用、只补
`qBittorrent.conf` 里缺的键（备份 `.bak`）、再打开。**跑之前必须问过用户** —— 它动
/Applications。其余都是用户级操作。

## Hard rules

- Do not print `~/.magnet-ai/config.json` (contains an API key if set).
- Do not edit `~/.magnet-ai/machine.json` or `~/.magnet-ai/learned.json`.
- Do not promise the recommended versions are current; public sources carry old builds.
- Do not click "next" through a GUI installer for the user; they still have to.

## Machine-readable state

`~/.magnet-ai/machine.json` — fixed shape, the contract every module reads:

```json
{"platform":"mac","arch":"arm64","chip":"Apple M2","model":"Mac14,2","ram_gb":16,
 "macos":"15.1","cores":8,"free_gb":120,"wine":"crossover","wines":["crossover"],
 "downloader":"qbittorrent","downloaders":["qbittorrent"]}
```

`wine` is a capability probe, not a product name: any layer that can run a Windows exe
(CrossOver / Whisky / wine) sets it. `downloader` likewise (qBittorrent / Transmission /
Motrix / Folx / Deluge / Vuze), and an empty downloader means "copy the magnet instead".

## MCP form

`magnet_ai/mcp.py` is a stdio MCP server over the same code — no dependencies.

```json
{"mcpServers": {"magnet-ai": {"command": "magnet-ai-mcp"}}}
```

From a checkout: `{"command": "python3", "args": ["/abs/path/magnet.ai/magnet_ai/mcp.py"]}`.

Tools: `search_resources(query, limit, cat)`, `add_to_downloader(magnet)`,
`install_folder(path, label, apply)`, `machine_info()`. Prefer these over shelling out to
the HTTP API; both write the same `~/.magnet-ai/` state.

## Skill form

`SKILL.md` in this repo is the agent-facing runbook (Claude-style skill). Read it if you
are driving the install rather than just pointing the user at the repo.