# magnet.ai — install runbook

This repo is a macOS tool. **Read `AGENTS.md` first** — it has the exact one-command
install block, the machine-checkable success criteria, and four hard "do not" rules.

TL;DR: `pipx install magnet-ai` (or clone + `python3 -m magnet_ai.setup`), then
`magnet-ai-setup --apply --install-app --no-downloader`, then open
`/Applications/magnet.ai.app` and wait for `http://127.0.0.1:8125/` to answer.

Never run `--apply --install-app` **without** `--no-downloader` in a non-interactive
session: bootstrap pops an `osascript` modal that you cannot answer.
