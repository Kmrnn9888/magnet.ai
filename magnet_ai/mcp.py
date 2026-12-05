#!/usr/bin/env python3
"""magnet.ai as an MCP server (stdio). One Python file, no dependencies.

Registration (Claude Desktop / Cursor / 任何支持 MCP 的客户端):

    {
      "mcpServers": {
        "magnet-ai": {"command": "magnet-ai-mcp"}
      }
    }

Talk to it by hand:

    printf '%s\\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | magnet-ai-mcp
"""
import json
import os
import sys

# 协议走 stdout，一行一个 JSON。任何模块里的 print 都不能混进去，所以先换掉。
OUT = sys.stdout
sys.stdout = sys.stderr


from . import __version__
from . import ai
from . import detect
from . import install as inst
from . import providers
from . import rules
from . import search

NAME = "magnet-ai"
VERSION = __version__
PROTOCOL = "2024-11-05"

TOOLS = [
    {
        "name": "search_resources",
        "description": (
            "在用户的 Mac 上搜 BT/磁力资源：软件、电影、剧集、书、音乐。"
            "当用户说「帮我找个 XXX」「有没有 Mac 版的 XXX」「帮我下个电影」时调用。"
            "返回已按做种数和这台机器的实际配置排好序的结果，每条带磁力链。"
            "参数要传用户的原话（中文没问题），不要自己改写成英文关键词。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "用户的原话"},
                "limit": {"type": "integer", "description": "最多返回几条，默认 10",
                          "default": 10},
                "cat": {"type": "string",
                        "description": "movies / tv / games / software / books / music / anime，默认 all",
                        "default": "all"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "add_to_downloader",
        "description": (
            "把一条磁力交给用户本机的下载器（qBittorrent / Transmission / Motrix / Folx / "
            "Deluge / Vuze 任一）。先调 search_resources 拿到 magnet，再调这个。"
            "没装下载器时会复制到剪贴板并如实返回。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"magnet": {"type": "string", "description": "magnet:?xt=... 链接"}},
            "required": ["magnet"],
        },
    },
    {
        "name": "install_folder",
        "description": (
            "分析一个已经下载好的文件夹并给出安装步骤（dmg / pkg / zip / iso / exe 混在一起、"
            "套娃两三层都能理清）。当用户说「这个下载下来装不上」「里面一堆文件不知道点哪个」"
            "时调用。默认只出方案不动手；用户明确说「装吧」才传 apply=true。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件夹的绝对路径"},
                "label": {"type": "string", "description": "这东西叫什么，随便填", "default": ""},
                "apply": {"type": "boolean", "description": "true 就真的执行", "default": False},
                "dry_run": {"type": "boolean",
                            "description": "apply=true 时只报命令不执行，默认 false",
                            "default": False},
            },
            "required": ["path"],
        },
    },
    {
        "name": "machine_info",
        "description": (
            "这台 Mac 是什么：芯片、内存、系统版本、磁盘剩余、有没有 wine 层、装了哪个下载器。"
            "判断「我这个电脑能不能跑 XXX」之前先看这个。"
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _text(obj):
    if isinstance(obj, str):
        return obj
    return json.dumps(obj, ensure_ascii=False, indent=1)


def tool_search(a):
    q = (a.get("query") or "").strip()
    if not q:
        return "query 是空的"
    limit = int(a.get("limit") or 10)
    cat = a.get("cat") or "all"
    cfg = ai.load_cfg()
    queries = [q]
    try:
        pl = ai.plan(q, cfg)
        if isinstance(pl, dict) and pl.get("queries"):
            queries = [x for x in pl["queries"] if x][:4] or [q]
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("plan 退回原句：%s\n" % e)
    rows = search.search(queries, cat, limit=max(limit * 2, 20), cfg=cfg)
    rules.annotate(rows)
    rows.sort(key=lambda r: -r["seeds"])
    out = []
    for r in rows[:limit]:
        out.append({
            "name": r["name"],
            "size_gb": round((r.get("size") or 0) / 1e9, 2),
            "seeds": r.get("seeds"),
            "leech": r.get("leech"),
            "magnet": r["magnet"],
            "runs_here": r.get("verdict"),
            "why": (r.get("note") or r.get("why") or ""),
        })
    if not out:
        return "没搜到。可以先检查这台机器的索引器（qBittorrent 搜索插件）或直接搜英文名。"
    return out


def tool_add(a):
    magnet = (a.get("magnet") or "").strip()
    if not magnet.startswith("magnet:"):
        return "这不是磁力链接"
    ok, how, log = providers.handoff(magnet, ai.load_cfg())
    return {"ok": ok, "via": how, "log": (log or "")[-500:]}


def tool_install(a):
    path = os.path.expanduser((a.get("path") or "").strip())
    if not os.path.isdir(path):
        return "路径不存在或不是文件夹：%s" % path
    cfg = ai.load_cfg()
    pl = inst.plan(a.get("label") or os.path.basename(path), path, cfg, ai)
    brief = {"source": pl.get("source"), "kind": pl.get("kind"),
             "bottle": pl.get("bottle"), "structure": pl.get("structure"),
             "warnings": pl.get("warnings") or [],
             "steps": [{"n": i + 1, "type": s.get("type"), "path": s.get("path", "")}
                       for i, s in enumerate(pl.get("steps") or [])]}
    if not a.get("apply"):
        return brief
    res = inst.run_all(pl.get("steps") or [], pl.get("bottle") or "Apps", path,
                       dry_run=bool(a.get("dry_run")),
                       confirmer=(lambda *args: True))
    brief["result"] = res
    return brief


def tool_machine(_a):
    m = detect.load()
    from . import platforms
    return {"line": platforms.machine_line(m), **m}


HANDLERS = {
    "search_resources": tool_search,
    "add_to_downloader": tool_add,
    "install_folder": tool_install,
    "machine_info": tool_machine,
}


def reply(rid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": rid}
    if error:
        msg["error"] = error
    else:
        msg["result"] = result
    OUT.write(json.dumps(msg, ensure_ascii=False) + "\n")
    OUT.flush()


def handle(msg):
    method = msg.get("method")
    rid = msg.get("id")
    if method == "initialize":
        want = msg.get("params", {}).get("protocolVersion") or PROTOCOL
        return reply(rid, {
            "protocolVersion": want if isinstance(want, str) else PROTOCOL,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": NAME, "version": VERSION},
        })
    if method in ("notifications/initialized", "initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return reply(rid, {})
    if method == "tools/list":
        return reply(rid, {"tools": TOOLS})
    if method == "tools/call":
        p = msg.get("params") or {}
        name = p.get("name")
        fn = HANDLERS.get(name)
        if not fn:
            return reply(rid, error={"code": -32602, "message": "unknown tool: %s" % name})
        try:
            out = fn(p.get("arguments") or {})
            return reply(rid, {"content": [{"type": "text", "text": _text(out)}]})
        except Exception as e:  # noqa: BLE001
            return reply(rid, {
                "content": [{"type": "text", "text": "出错了：%s: %s" % (type(e).__name__, e)}],
                "isError": True,
            })
    if rid is None:
        return None
    return reply(rid, error={"code": -32601, "message": "method not found: %s" % method})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if isinstance(msg, list):  # 批量
            for m in msg:
                handle(m)
        else:
            try:
                handle(msg)
            except Exception as e:  # noqa: BLE001
                reply(msg.get("id"), error={"code": -32603, "message": str(e)})


if __name__ == "__main__":
    main()