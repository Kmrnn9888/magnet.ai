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

## Install (three commands, non-interactive)

```bash
pipx install magnet-ai          # or: uvx --from magnet-ai magnet-ai
magnet-ai-setup                 # read-only probe: what this machine lacks
magnet-ai-setup --apply --install-app   # config + catalog + /Applications/magnet.ai.app
```

From a checkout instead of PyPI: `git clone … && cd magnet.ai` then
`python3 -m magnet_ai.setup --apply --install-app` — same code, same result.

Console scripts: `magnet-ai` (serve), `magnet-ai-mcp` (MCP stdio), `magnet-ai-setup`
(probe/config), `magnet-ai-app` (rebuild or `--uninstall` the .app).

`--install-downloader` additionally runs `brew install --cask qbittorrent`.
`--install-app` also runs `magnet_ai.bootstrap` (unless `--no-downloader`): if no
downloader exists it asks once via `osascript`, installs qBittorrent with brew, then
configures it. On first page load the server re-runs bootstrap in a thread and the page
polls `/api/bootstrap` for progress.

`--configure-qbittorrent` enables qBittorrent's local WebUI (127.0.0.1:8080, localhost auth
off) so magnets are handed off over HTTP instead of `open magnet:` — it quits the app,
patches only missing keys in `qBittorrent.conf` (backup: `.bak`), and reopens it. **Ask the user
before running it** — it writes to /Applications. Everything else is user-scoped.

Start it: `open /Applications/magnet.ai.app` (or `magnet-ai`). Service is up when
`curl -s -m 2 -o /dev/null http://127.0.0.1:8125/` returns 0.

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