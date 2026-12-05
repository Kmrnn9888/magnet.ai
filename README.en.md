# magnet.ai

<p align="center">
  <img src="assets/icon.png" width="88" alt="magnet.ai">
</p>

<p align="center">
  <a href="https://pypi.org/project/magnet-ai/"><img alt="PyPI" src="https://img.shields.io/pypi/v/magnet-ai?label=PyPI&color=2b6cb0"></a>
  <a href="https://pypi.org/project/magnet-ai/"><img alt="downloads" src="https://img.shields.io/pypi/dm/magnet-ai?color=2f855a"></a>
  <img alt="macOS 12+" src="https://img.shields.io/badge/macOS-12%2B-000000">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776ab">
  <a href="LICENSE"><img alt="MIT" src="https://img.shields.io/badge/license-MIT-2f855a"></a>
</p>

<h3 align="center">Search for what you want to download — it finds the build that fits your Mac, then installs it for you.</h3>

```bash
pipx install magnet-ai && pipx ensurepath && magnet-ai-setup --apply --install-app
```

> **Don't want to touch a terminal? Hand the URL to your agent.** Paste this:
> `Read AGENTS.md in https://github.com/Kmrnn9888/magnet.ai and install it (pass
> --no-downloader to --install-app when non-interactive), then give me the
> http://127.0.0.1:8125/ URL.`

> **BT / magnet search + AI installer for macOS.** Say what you want in one line; it
> searches the indexers you have, drops the releases your machine can't run, ranks by
> seeders and your actual hardware, and hands you one magnet. Once downloaded, it opens
> the folder, reads what's inside, and installs it step by step. macOS only, zero
> dependencies, no account.

Three things separate it from "just open a torrent site and search":

- **Only what this machine can actually run.** Every result is labelled against *your*
  CPU arch, RAM and macOS version, so you don't burn 20 GB finding out it won't launch.
- **Downloading is not the finish line.** It opens the folder, works out whether it's a
  `.dmg`, a `.pkg`, a multi-part archive, or a bare patch, writes the steps, walks them,
  and remembers the recipe once it works.
- **No account, no cloud, works offline.** Three built-in direct sources; with AI off it
  searches on the literal words and installs from local rules. Zero third-party deps.

中文说明见 [README.md](README.md)。

## What it looks like

One sentence in, ranked results out, and each row tells you whether your machine can run it:

![search: one sentence in, ranked results out](docs/search.png)

The home page is a recommendation wall it discovers by itself — one card per app, tagged
native or needs CrossOver:

![recommendation wall](docs/wall.png)

> Screenshots are from my own machine, taken while the UI was still called RADAR; it's
> all magnet.ai now, and my private build has more categories (architecture, games) than
> the public one. On your machine the wall is filled by whatever `magnet-ai-setup` finds.

## Install

**pipx (recommended, from PyPI)**

```bash
pipx install magnet-ai
magnet-ai-setup --apply --install-app
```

No pipx yet: `brew install pipx && pipx ensurepath` (or `python3 -m pip install --user pipx`).

**From source (hacking on it, or you want the custom app icon)**

```bash
git clone https://github.com/Kmrnn9888/magnet.ai && cd magnet.ai
python3 -m magnet_ai.setup                          # checkup: what's missing, read-only
python3 -m magnet_ai.setup --apply --install-app    # configure + install /Applications/magnet.ai.app
```

That one command does the whole first run: identifies the machine, finds your local agent
CLI, installs `/Applications/magnet.ai.app`, and — **if you have no downloader at all —
asks once whether to install qBittorrent, then installs it, enables its local WebUI and
wires it up**. After that, "add to downloader" is a background request: no window, no
focus stealing. Pass `--no-downloader` to leave downloaders alone, `--yes` to skip the
question.

Then double-click **magnet.ai** in Launchpad: no terminal, no Dock icon, your browser
opens the page.

Already installed the app and only want the downloader step:

```bash
magnet-ai-setup --configure-qbittorrent --apply
```

That does exactly one thing: makes qBittorrent accept its own local endpoint (quits the
app, only fills in missing keys, writes a `.bak` first, reopens). Add `--yes` to redo it
non-interactively. Requires macOS 12+ / Python 3.9+ (the system one is enough).

First run creates `~/.magnet-ai/`: `machine.json` (what this machine is), `config.json`
(your settings), `bootstrap.json` (downloader step progress, polled by the page). Older
builds used `~/.radar/`; the first run after upgrading copies it over and leaves the old
directory untouched. `magnet-ai-setup` auto-detects your local agent CLI (claude / codex /
gemini / opencode) and writes it to `ai.cmd` — **it is the AI**, no separate key needed.

Start at login: System Settings → General → Login Items → add `magnet.ai`.

## Use it from an agent (MCP)

It's also an MCP server. One file, no dependencies. Three lines in your Claude Desktop /
Cursor config:

```json
{
  "mcpServers": {
    "magnet-ai": { "command": "magnet-ai-mcp" }
  }
}
```

| tool | what it does |
|---|---|
| `search_resources` | one sentence in, ranked magnet list out (seeders, size, whether this machine can run it) |
| `add_to_downloader` | hand a magnet to the local downloader |
| `install_folder` | pass a downloaded folder, get install steps; `apply=true` actually acts, `dry_run=true` only prints commands |
| `machine_info` | what this machine is — answers "will it run here" |

With an agent you never open the web page: it runs in the background and the agent calls it.

## Four things to configure (works without them, just plainer)

| what | if you don't |
|---|---|
| **AI** | search goes literal (Chinese names mostly won't hit), installs follow fixed dmg/pkg/zip/exe recipes. Put a key in settings, or point `ai.cmd` at a local CLI with a terminal (claude / codex / your own) |
| **Indexers** | only the three built-in direct sources (TPB / torrents-csv / RarBg). If qBittorrent is installed, its search plugins are discovered automatically |
| **Downloader** | auto-detects qBittorrent / Transmission / Motrix / Folx / Deluge / Vuze; with none, it copies the magnet to your clipboard. Asked once at install time whether to install qBittorrent and open its endpoint |
| **Wine layer** | auto-detects CrossOver / Whisky / Homebrew wine. Without one, Windows-only software can't be installed; native Mac apps still work |

## Three design decisions

- **The model proposes, it never executes.** Every step it writes has to pass a gate: the
  action must be on a whitelist, the path must exist inside the bundle *right now* and
  still resolve inside it after `realpath` (symlink escape counts as escape), and the
  extension must match. Invented paths, absolute paths, `..`, mismatched extensions are
  dropped; if everything is dropped it falls back to the deterministic, AI-free plan.
- **Judgement is not delegated to the model.** Kernel anti-cheat, Denuvo, Linux packages,
  patch-only-without-base — those are hard rules in `rules.py`, flagged red before the
  model ever sees the list.
- **Not locked to anyone.** Swapping downloader, wine layer or AI backend is one line in a table.

## What you see before it installs

- `install_folder` returns a plan by default. Actually installing requires `apply=true`;
  `dry_run=true` prints the exact argv and touches nothing.
- Every `.pkg` gets `pkgutil --check-signature` first and the signing identity goes into
  the log (unsigned is stated as unsigned). Set `MAGNET_AI_REQUIRE_SIGNED_PKG=1` to refuse
  unsigned packages outright.
- `.dmg` is always mounted read-only (`hdiutil attach -readonly -noautoopen`) and detached in `finally`.
- Script patches don't go through a shell: executed directly, `/bin/sh` only as a fallback.

## What it does not ship

No indexer lists, no magnet links, no content. `catalog.json` and `essentials.json` are
generated on your machine and never committed. `innoextract` comes from
`brew install innoextract`; VC6 runtime bits dropped into `~/.magnet-ai/vendor/` get
picked up automatically.

## Known limits

- Only ever run on macOS. Install actions are `hdiutil` / `installer` / `ditto` / `osascript`.
- **Highball is detect-and-launch only**: it has no CLI, so creating a bottle and dropping
  an exe in it is you clicking in its UI. I'm not writing code that pretends to click for you.
- Auto-configuring qBittorrent requires quitting it, so it **won't quit while you're
  downloading** — run it when idle, or `--configure-qbittorrent` later by hand.
- GUI installers still need you to click Next; it launches the installer and waits.
- "Will it run" is a requirements table plus your hardware, not a benchmark.
- Installed from pip, the bundle has no `assets/icon.png`, so `--install-app` produces an
  app without the custom icon (structurally complete, launches fine). Run from source for the icon.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest          # unit tests + a real run of all four entry points (sandboxed HOME)
ruff check .
python -m build && twine check dist/*
```

Bug reports: attach the output of `magnet-ai-setup --json` and the matching log from
`~/.magnet-ai/logs/`.

## Disclaimer

This project only does retrieval and install orchestration: it hosts nothing, provides
nothing, uploads nothing, and does not judge the legality of any resource. Indexers,
magnet links and whatever you download are your choices; the copyright and safety risk is
yours. Think about who you're trusting before installing software of unknown origin.

## License

MIT. The repo is `magnet.ai`, the package is `magnet-ai`, the data dir is `~/.magnet-ai` —
same thing.
