# magnet.ai

macOS-only local BT/magnet search + installer. Full agent instructions: **`AGENTS.md`**.

Install: `pipx install magnet-ai` → `magnet-ai-setup --json --no-catalog` (read-only probe)
→ `magnet-ai-setup --apply --install-app --no-downloader` → open `/Applications/magnet.ai.app`
→ verify `curl -s -o /dev/null http://127.0.0.1:8125/`.

`--no-downloader` is mandatory when non-interactive. Never print `~/.magnet-ai/config.json`.
