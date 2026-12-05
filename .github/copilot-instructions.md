# magnet.ai

macOS-only local BT/magnet search + step-by-step installer (127.0.0.1:8125, zero deps).
Agent runbook: **`AGENTS.md`**.

    pipx install magnet-ai
    magnet-ai-setup --json --no-catalog                 # read-only probe
    magnet-ai-setup --apply --install-app --no-downloader
    open /Applications/magnet.ai.app
    curl -s -o /dev/null http://127.0.0.1:8125/          # service is up when this returns 0

`--no-downloader` is mandatory for non-interactive use; `--configure-qbittorrent` writes
to /Applications and needs explicit user consent first.
