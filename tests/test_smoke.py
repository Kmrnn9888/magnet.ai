"""Smoke tests: the four entry points actually run.

Unit tests can all pass while `magnet-ai-setup` crashes on a clean machine, so
each command is executed once, for real, in a sandboxed HOME.
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run(args, home, stdin=None, timeout=180, module=True):
    env = dict(os.environ)
    env["HOME"] = str(home)
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    env.pop("MAGNET_AI_HOME", None)
    cmd = [sys.executable] + (["-m"] if module else []) + args
    return subprocess.run(cmd, input=stdin, cwd=ROOT, capture_output=True,
                          text=True, timeout=timeout, env=env)


def test_setup_is_read_only_and_reports_json(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    p = _run(["magnet_ai.setup", "--json", "--no-catalog"], home)
    assert p.returncode == 0, p.stderr[-2000:]

    payload = json.loads(p.stdout)          # --json prints JSON *instead of* prose
    assert payload["applied"] is False
    assert payload["version"]
    assert payload["machine"]["platform"]
    assert payload["data_dir"].endswith(".magnet-ai")
    assert payload["log"]

    # the promise in the README: 体检什么都不写
    assert not (home / ".magnet-ai").exists()


def test_setup_prints_a_human_summary_too(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    p = _run(["magnet_ai.setup", "--no-catalog"], home)
    assert p.returncode == 0, p.stderr[-2000:]
    assert "这台机器" in p.stdout
    assert "体检模式" in p.stdout


def test_mcp_handshake_and_tool_list(tmp_path):
    stdin = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05"}}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        "",
    ])
    p = _run(["magnet_ai.mcp"], tmp_path, stdin=stdin)
    assert p.returncode == 0, p.stderr[-2000:]
    lines = [json.loads(x) for x in p.stdout.splitlines() if x.strip()]
    assert lines[0]["result"]["serverInfo"]["name"] == "magnet-ai"
    tools = {t["name"] for t in lines[1]["result"]["tools"]}
    assert tools == {"search_resources", "add_to_downloader", "install_folder", "machine_info"}


def test_mcp_install_tool_documents_dry_run():
    from magnet_ai import mcp
    schema = next(t for t in mcp.TOOLS if t["name"] == "install_folder")["inputSchema"]
    assert "dry_run" in schema["properties"]


def test_bootstrap_reads_without_creating():
    """load() must be safe to call on a machine that never ran bootstrap."""
    from magnet_ai import bootstrap, paths
    if os.path.exists(paths.bootstrap_path()):
        os.remove(paths.bootstrap_path())            # other tests may have written state
    assert bootstrap.load() == {}                    # no exception, no default guess
    assert not os.path.exists(paths.bootstrap_path())  # reading never creates


def test_server_imports_without_touching_disk(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    p = _run(["-c", "import magnet_ai.server, magnet_ai.bundle"], home, module=False)
    assert p.returncode == 0, p.stderr[-2000:]
    assert not (home / ".magnet-ai").exists()


def test_bundle_builds_an_app_with_the_right_version(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    dest = tmp_path / "Applications"
    dest.mkdir()
    p = _run(["magnet_ai.bundle", "--dest", str(dest)], home)
    assert p.returncode == 0, p.stderr[-2000:]

    app = dest / "magnet.ai.app"
    assert (app / "Contents" / "MacOS" / "magnet").is_file()
    assert (app / "Contents" / "Resources" / "app" / "magnet_ai" / "index.html").is_file()
    plist = (app / "Contents" / "Info.plist").read_text(encoding="utf-8", errors="ignore")
    from magnet_ai import __version__
    assert __version__ in plist
