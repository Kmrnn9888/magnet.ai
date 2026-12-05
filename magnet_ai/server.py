#!/usr/bin/env python3
"""magnet.ai — 本机资源雷达：一个输入框，后面站着一个 agent。"""
import json
import os
import re
import sqlite3
import subprocess
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import ai
from . import detect
from . import netdisk
from . import paths
from . import providers
from . import rules
from . import search
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = paths.data_dir()
DB = paths.db_path()
DOWNLOADS = os.path.expanduser("~/Downloads")
PORT = 8125
CACHE_TTL = 6 * 3600


def bt_dir():
    """qBittorrent's resume cache, if this machine has one. Only used to read
    a torrent's name — nothing here depends on qBittorrent existing."""
    p = os.path.expanduser("~/Library/Application Support/qBittorrent/BT_backup")
    return p if os.path.isdir(p) else ""


CTX_TURNS = 16          # 一次带多少轮进 prompt
CTX_BUDGET = 2200       # 历史文本预算（字符），超了丢最旧的
CTX_FOLD_AT = 24        # 未折叠轮次超过这个数就压缩一次
CTX_KEEP = 8            # 压缩后保留最近几轮原文


def db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS cache(q TEXT PRIMARY KEY, ts INTEGER, payload TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY, ts INTEGER, q TEXT, n INTEGER, note TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY, sid TEXT, ts INTEGER, role TEXT, text TEXT)")
    cols = {r[1] for r in c.execute("PRAGMA table_info(turns)")}
    if "folded" not in cols:
        c.execute("ALTER TABLE turns ADD COLUMN folded INTEGER DEFAULT 0")
    # 每个会话的「当前主题」：指代解析（这个/换一个/要中文的）全靠它
    c.execute("""CREATE TABLE IF NOT EXISTS sess(
                   sid TEXT PRIMARY KEY, ts INTEGER, subject TEXT, want TEXT,
                   queries TEXT, cat TEXT, kind TEXT)""")
    return c


def history_for(sid, limit=CTX_TURNS, budget=CTX_BUDGET):
    """会话历史：最近 N 轮原文 + 更早对话的摘要，受字符预算约束。"""
    if not sid:
        return ""
    with db() as c:
        rows = c.execute(
            "SELECT role,text FROM turns WHERE sid=? AND folded=0 ORDER BY id DESC LIMIT ?",
            (sid, limit)).fetchall()
        srow = c.execute(
            "SELECT text FROM turns WHERE sid=? AND role='summary' ORDER BY id DESC LIMIT 1",
            (sid,)).fetchone()
    lines, used = [], 0
    for role, text in rows:  # 新的在前，预算不够就先丢旧的
        line = ("用户：" if role == "user" else "magnet.ai：") + (text or "")[:240].replace("\n", " ")
        if used + len(line) > budget:
            break
        lines.append(line)
        used += len(line)
    lines.reverse()
    head = ("## 更早的对话摘要\n" + srow[0] + "\n") if srow else ""
    return head + "\n".join(lines)


def remember(sid, role, text):
    if not sid:
        return
    with db() as c:
        c.execute("INSERT INTO turns(sid,ts,role,text) VALUES(?,?,?,?)",
                  (sid, int(time.time()), role, text[:2000]))


def sess_state(sid):
    """读会话当前主题，用作 next-turn 的指代锚点。"""
    if not sid:
        return {}
    with db() as c:
        r = c.execute("SELECT subject,want,queries,cat,kind FROM sess WHERE sid=?",
                      (sid,)).fetchone()
    if not r:
        return {}
    try:
        qs = json.loads(r[2] or "[]")
    except ValueError:
        qs = []
    return {"subject": r[0] or "", "want": r[1] or "", "queries": qs,
            "cat": r[3] or "all", "kind": r[4] or ""}


def sess_save(sid, subject="", want="", queries=None, cat="all", kind="search"):
    if not sid:
        return
    with db() as c:
        c.execute("""INSERT OR REPLACE INTO sess(sid,ts,subject,want,queries,cat,kind)
                     VALUES(?,?,?,?,?,?,?)""",
                  (sid, int(time.time()), (subject or "")[:300], (want or "")[:300],
                   json.dumps((queries or [])[:4], ensure_ascii=False), cat or "all", kind))


def _merge_queries(prev, new, cap=4):
    """追问轮：上一轮的作品名优先，本句的词只作补充（「换个小点的」不该当检索词）。"""
    out, seen = [], set()
    for x in list(prev or [])[:3] + list(new or []):
        s = str(x or "").strip()
        if not s or s.lower() in seen:
            continue
        seen.add(s.lower())
        out.append(s)
        if len(out) >= cap:
            break
    return out


def maybe_fold(sid, cfg):
    """长会话压缩：旧轮次折成一段摘要，避免 prompt 无限膨胀。"""
    if not sid:
        return
    with db() as c:
        n = c.execute("SELECT COUNT(*) FROM turns WHERE sid=? AND folded=0 AND role IN ('user','assistant')",
                      (sid,)).fetchone()[0]
        if n < CTX_FOLD_AT:
            return
        old = c.execute("""SELECT id,role,text FROM turns WHERE sid=? AND folded=0
                           AND role IN ('user','assistant') ORDER BY id ASC LIMIT ?""",
                        (sid, max(1, n - CTX_KEEP))).fetchall()
    if not old:
        return
    text = "\n".join(("用户：" if r == "user" else "magnet.ai：") + (t or "")[:300] for _i, r, t in old)
    sm = ai.summarize(text, cfg)
    with db() as c:
        if sm:
            c.execute("INSERT INTO turns(sid,ts,role,text) VALUES(?,?,'summary',?)",
                      (sid, int(time.time()), sm))
        c.execute("UPDATE turns SET folded=1 WHERE id IN (%s)" % ",".join("?" * len(old)),
                  [i for i, _r, _t in old])


def cache_get(key):
    with db() as c:
        row = c.execute("SELECT ts,payload FROM cache WHERE q=?", (key,)).fetchone()
    if row and time.time() - row[0] < CACHE_TTL:
        return json.loads(row[1])
    return None


def cache_put(key, payload):
    with db() as c:
        c.execute("INSERT OR REPLACE INTO cache(q,ts,payload) VALUES(?,?,?)",
                  (key, int(time.time()), json.dumps(payload, ensure_ascii=False)))
        c.execute("INSERT INTO log(ts,q,n,note) VALUES(?,?,?,?)",
                  (int(time.time()), key, len(payload.get("rows") or []),
                   (payload.get("note") or "")[:120]))


def blocks(path):
    tot = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                tot += os.stat(os.path.join(root, f)).st_blocks * 512
            except OSError:
                pass
    return tot


def torrent_meta(ih):
    base = bt_dir()
    if not base:
        return {}
    p = os.path.join(base, ih + ".fastresume")
    if not os.path.exists(p):
        return {}
    try:
        b = open(p, "rb").read()
    except OSError:
        return {}
    out = {}
    for key in ("qBt-name", "qBt-savePath"):
        m = re.search(rb"4:" + key.encode() + rb"(\d+):", b)
        if m:
            n = int(m.group(1))
            out[key] = b[m.end():m.end() + n].decode("utf-8", "ignore")
    return out


def do_add(magnet):
    if not magnet.startswith("magnet:"):
        return {"ok": False, "err": "not a magnet"}
    ok, how, log = providers.handoff(magnet)
    if not ok:
        return {"ok": False, "err": log}
    return {"ok": True, "ih": search._infohash(magnet), "via": how, "log": log}


def do_status(ih):
    meta = torrent_meta(ih)
    name = meta.get("qBt-name") or ""
    path = os.path.join(DOWNLOADS, name) if name else ""
    if not path or not os.path.exists(path):
        return {"found": bool(meta), "name": name, "pct": 0, "rate": 0, "bytes": 0}
    a = blocks(path)
    time.sleep(1.2)
    b = blocks(path)
    return {"found": True, "name": name, "bytes": b,
            "rate_mb": round((b - a) / 1.2 / 1e6, 2)}


def do_owned():
    names = []
    try:
        names = [n for n in os.listdir(DOWNLOADS) if not n.startswith(".")]
    except OSError:
        pass
    base, ihs = bt_dir(), []
    if base:
        try:
            ihs = [f[:-11] for f in os.listdir(base) if f.endswith(".fastresume")]
        except OSError:
            ihs = []
    return {"downloads": names[:400], "active": ihs}


def sse_events(q, sid="", fresh=False):
    """Yield pipeline stages: chat answer, or search cards."""
    def ev(obj):
        return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"

    cfg = ai.load_cfg()
    t0 = time.time()
    hist = history_for(sid)
    last = sess_state(sid)
    last_txt = ""
    if last:
        last_txt = "%s（%s）" % (last.get("subject") or "", last.get("cat") or "all")
        if last.get("want"):
            last_txt += "｜上轮意图：" + last["want"][:160]
    yield ev({"stage": "plan", "text": "理解你的意思"})
    pl = ai.plan(q, cfg, history=hist, last=last_txt)
    if pl.get("ai_error"):
        yield ev({"stage": "warn", "text": "AI 掉线，按原词直搜：" + pl["ai_error"]})
    # 接着上一轮说（「换一个」「要中文的」）→ 继承上一轮的作品，不要当成新搜索
    if pl.get("carry") and last:
        subj = last.get("subject") or last.get("want") or ""
        pl["queries"] = _merge_queries(last.get("queries") or [], pl["queries"])
        if pl.get("cat") in (None, "", "all") and last.get("cat"):
            pl["cat"] = last["cat"]
        pl["subject"] = subj or (pl["queries"] or [q])[0]
    else:
        pl["carry"] = False
        pl["subject"] = (pl["queries"] or [q])[0]

    if pl.get("intent") == "chat":
        yield ev({"stage": "plan_done", "intent": "chat", "carry": bool(pl.get("carry")),
                  "carry_from": pl.get("subject") if pl.get("carry") else ""})
        remember(sid, "user", q)
        txt = ai.chat_answer(q, hist, cfg, last=last_txt)
        txt = txt or "（没想出来）"
        remember(sid, "assistant", txt)
        yield ev({"stage": "done", "payload": {"kind": "chat", "q": q, "text": txt,
                                               "took": round(time.time() - t0, 1)}})
        maybe_fold(sid, cfg)
        return

    # 同一句追问（「换个版本」）跟原搜索不是同一个结果集，缓存键要带上主题
    ckey = ("%s :: %s" % (pl["subject"], q)) if pl.get("carry") else q
    cached = cache_get(ckey) if not fresh else None
    if cached:
        cached["cached"] = True
        cached["carry"] = bool(pl.get("carry"))
        cached["subject"] = pl["subject"]
        yield ev({"stage": "plan_done", "queries": cached.get("queries") or [],
                  "cat": cached.get("cat"), "carry": cached["carry"],
                  "carry_from": pl["subject"] if pl.get("carry") else ""})
        yield ev({"stage": "rows", "n": len(cached.get("rows") or [])})
        yield ev({"stage": "done", "payload": cached})
        # 缓存命中也算一轮：不记的话下一句追问就没有锚点了
        remember(sid, "user", q)
        remember(sid, "assistant", "找到 %d 条：%s" % (len(cached.get("rows") or []),
                                                    (cached.get("note") or "")[:80]))
        sess_save(sid, pl["subject"], pl.get("want") or q, pl["queries"], pl.get("cat"))
        maybe_fold(sid, cfg)
        return

    yield ev({"stage": "plan_done", "queries": pl["queries"], "cat": pl.get("cat"),
              "carry": bool(pl.get("carry")),
              "carry_from": pl["subject"] if pl.get("carry") else ""})
    yield ev({"stage": "search", "text": "在索引里翻"})
    disk = netdisk.search(pl["queries"] + [pl.get("want") or ""]) \
        if (cfg.get("sources") or {}).get("netdisk") else []
    rows = search.search(pl["queries"], pl.get("cat") or "all")
    rules.annotate(rows)
    yield ev({"stage": "rows", "n": len(rows) + len(disk)})
    if not rows and not disk:
        payload = {"kind": "search", "q": q, "queries": pl["queries"], "cat": pl.get("cat"),
                   "want": pl.get("want"), "note": "索引里没有这条资源。",
                   "rows": [], "disk": [], "took": round(time.time() - t0, 1),
                   "carry": bool(pl.get("carry")), "subject": pl["subject"]}
        remember(sid, "user", q)
        remember(sid, "assistant", payload["note"])
        sess_save(sid, pl["subject"], pl.get("want") or q, pl["queries"], pl.get("cat"))
        yield ev({"stage": "done", "payload": payload})
        maybe_fold(sid, cfg)
        return
    if not rows and disk:
        payload = {"kind": "search", "q": q, "queries": pl["queries"], "cat": pl.get("cat"),
                   "want": pl.get("want"), "rows": [], "disk": disk[:8],
                   "note": "索引里没有，但你的网盘库里有 %d 条。" % len(disk),
                   "took": round(time.time() - t0, 1),
                   "carry": bool(pl.get("carry")), "subject": pl["subject"]}
        remember(sid, "user", q)
        remember(sid, "assistant", payload["note"])
        sess_save(sid, pl["subject"], pl.get("want") or q, pl["queries"], pl.get("cat"))
        yield ev({"stage": "done", "payload": payload})
        maybe_fold(sid, cfg)
        return
    yield ev({"stage": "judge", "text": "挑能用的"})
    ai_out = ai.judge(pl.get("want") or q, rows, cfg)
    rank = {p["ih"]: p for p in ai_out.get("picks") or []}
    for r in rows:
        p = rank.get(r["ih"])
        r["pick"] = bool(p)
        if p:
            r["ai_reason"] = p["r"]
    rows.sort(key=lambda r: (not r.get("pick"), -r.get("seeds", 0)))
    payload = {
        "kind": "search",
        "q": q, "queries": pl["queries"], "cat": pl.get("cat"), "want": pl.get("want"),
        "note": ai_out.get("note") or "", "rows": rows[:60], "disk": disk[:8],
        "took": round(time.time() - t0, 1),
        "carry": bool(pl.get("carry")), "subject": pl["subject"],
        "ai_fallback": bool(pl.get("fallback") or ai_out.get("fallback")),
    }
    cache_put(ckey, payload)
    remember(sid, "user", q)
    remember(sid, "assistant", "找到 %d 条：%s" % (len(rows), payload["note"][:80]))
    sess_save(sid, pl["subject"], pl.get("want") or q, pl["queries"], pl.get("cat"))
    yield ev({"stage": "done", "payload": payload})
    maybe_fold(sid, cfg)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError:
            return {}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if u.path == "/api/settings":
            cfg = ai.load_cfg()
            k = cfg["ai"].get("api_key") or ""
            cfg["ai"]["api_key_set"] = bool(k)
            cfg["ai"]["api_key"] = ("…" + k[-4:]) if len(k) > 8 else ("set" if k else "")
            return self._send(200, json.dumps(cfg, ensure_ascii=False))
        if u.path == "/api/bootstrap":
            from . import bootstrap
            return self._send(200, json.dumps(bootstrap.load(), ensure_ascii=False))
        if u.path == "/api/bootstrap/run":
            from . import bootstrap
            return self._send(200, json.dumps(bootstrap.load(), ensure_ascii=False))
        if u.path == "/api/machine":
            m = detect.load()
            return self._send(200, json.dumps({"machine": m, "line": platforms_line(m)},
                                              ensure_ascii=False))
        if u.path == "/api/stream":
            qs = urllib.parse.parse_qs(u.query)
            q = (qs.get("q") or [""])[0].strip()
            sid = (qs.get("sid") or [""])[0].strip()[:40]
            if not q:
                return self._send(400, json.dumps({"err": "empty"}))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            try:
                self.wfile.write(b": start\n\n")
                self.wfile.flush()
                for chunk in sse_events(q, sid, (qs.get("fresh") or [""])[0] in ("1", "true")):
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:  # noqa: BLE001
                # 管线里任何一步炸掉，都要把原因推给前端，而不是让流无声断掉
                traceback.print_exc()
                try:
                    msg = json.dumps({"stage": "error", "text": str(e)[:300]}, ensure_ascii=False)
                    self.wfile.write(("data: " + msg + "\n\n").encode("utf-8"))
                    self.wfile.flush()
                except Exception:  # noqa: BLE001
                    pass
            return
        if u.path.startswith("/icons/"):
            name = os.path.basename(u.path)
            if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
                return self._send(404, json.dumps({"err": "bad name"}))
            p = os.path.join(HERE, "icons", name)
            if not os.path.exists(p):
                return self._send(404, json.dumps({"err": "no icon"}))
            ctype = "image/svg+xml" if name.endswith(".svg") else "image/png"
            with open(p, "rb") as f:
                return self._send(200, f.read(), ctype)
        if u.path == "/api/essentials":
            p = paths.essentials_path()
            try:
                with open(p, "rb") as f:
                    return self._send(200, f.read())
            except OSError:
                return self._send(200, json.dumps({"items": []}))
        if u.path == "/api/catalog":
            p = paths.catalog_path()
            try:
                with open(p, "rb") as f:
                    return self._send(200, f.read())
            except OSError:
                return self._send(200, json.dumps({"built": "", "cats": {}}))
        if u.path == "/api/owned":
            return self._send(200, json.dumps(do_owned(), ensure_ascii=False))
        if u.path == "/api/status":
            qs = urllib.parse.parse_qs(u.query)
            return self._send(200, json.dumps(do_status((qs.get("ih") or [""])[0]), ensure_ascii=False))
        return self._send(404, json.dumps({"err": "not found"}))

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        body = self._body()
        try:
            if u.path == "/api/settings":
                cfg = ai.load_cfg()
                inc = body.get("ai") or {}
                if inc.get("api_key") and not str(inc["api_key"]).startswith("…"):
                    cfg["ai"]["api_key"] = str(inc["api_key"]).strip()
                for k in ("mode", "provider", "base_url", "model", "judge_model"):
                    if inc.get(k) is not None:
                        cfg["ai"][k] = str(inc[k]).strip()
                if body.get("sources"):
                    cfg["sources"].update(body["sources"])
                ai.save_cfg(cfg)
                return self._send(200, json.dumps({"ok": True}))
            if u.path == "/api/settings/test":
                return self._send(200, json.dumps(ai.test(), ensure_ascii=False))
            if u.path == "/api/bootstrap/run":
                from . import bootstrap
                import threading as _th
                _th.Thread(target=bootstrap.run, kwargs={"agree": True, "force": True},
                           daemon=True).start()
                return self._send(200, json.dumps(bootstrap.load(), ensure_ascii=False))
            if u.path == "/api/machine/redetect":
                return self._send(200, json.dumps(detect.save(), ensure_ascii=False))
            if u.path == "/api/search":
                q = (body.get("q") or "").strip()
                if not q:
                    return self._send(400, json.dumps({"err": "empty"}))
                cached = cache_get(q)
                if cached and not body.get("fresh"):
                    cached["cached"] = True
                    return self._send(200, json.dumps(cached, ensure_ascii=False))
                return self._send(200, json.dumps(do_search(q), ensure_ascii=False))
            if u.path == "/api/catalog/rebuild":
                subprocess.Popen(["/usr/bin/python3", os.path.join(HERE, "catalog.py")],
                                 cwd=HERE, stdout=open(os.path.join(HERE, "catalog.log"), "ab"),
                                 stderr=subprocess.STDOUT, start_new_session=True)
                return self._send(200, json.dumps({"ok": True, "started": True}))
            if u.path == "/api/add":
                return self._send(200, json.dumps(do_add(body.get("magnet") or "")))
            if u.path == "/api/install/scan":
                from . import install as inst
                label = (body.get("label") or "").strip()
                d = inst.find_release(label)
                if not d:
                    return self._send(200, json.dumps({"ok": False, "why": "下载目录里没找到对应文件夹"}, ensure_ascii=False))
                return self._send(200, json.dumps({"ok": True, "dir": d, "files": inst.tree(d)}, ensure_ascii=False))
            if u.path == "/api/install/plan":
                from . import install as inst
                label = (body.get("label") or "").strip()
                d = body.get("dir") or inst.find_release(label)
                if not d or not os.path.isdir(d):
                    return self._send(200, json.dumps({"ok": False, "why": "找不到文件夹"}, ensure_ascii=False))
                pl = inst.plan(label, d, ai.load_cfg(), ai)
                pl.setdefault("ok", True)
                return self._send(200, json.dumps(pl, ensure_ascii=False))
            if u.path == "/api/install/auto":
                from . import install as inst
                d = body.get("dir") or ""
                steps = body.get("steps") or []
                bottle = body.get("bottle") or "Apps"
                if not d or not os.path.isdir(d) or not steps:
                    return self._send(200, json.dumps({"ok": False, "why": "没有可执行的安装计划"}, ensure_ascii=False))
                res = inst.run_all(steps, bottle, d,
                                   confirmer=(lambda *a: bool(body.get("confirm"))))
                if res.get("ok"):
                    inst.remember({"steps": steps, "key": body.get("key") or "unknown",
                                   "structure": body.get("structure") or "",
                                   "bottle": res.get("bottle"), "kind": body.get("kind") or ""})
                return self._send(200, json.dumps(res, ensure_ascii=False))
            if u.path == "/api/install/run":
                from . import install as inst
                step = body.get("step") or {}
                bottle = body.get("bottle") or "Apps"
                d = body.get("dir") or ""
                try:
                    ok, log = inst.run_step(step, bottle, d,
                                            confirmer=(lambda *a: bool(body.get("confirm"))))
                except Exception as e:  # noqa: BLE001
                    ok, log = False, f"{type(e).__name__}: {e}"
                return self._send(200, json.dumps({"ok": ok, "log": log[-1500:]}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            return self._send(500, json.dumps({"err": str(e)[:200]}, ensure_ascii=False))
        return self._send(404, json.dumps({"err": "not found"}))


def platforms_line(m):
    from . import platforms
    return platforms.machine_line(m)


def do_search(q):
    cfg = ai.load_cfg()
    t0 = time.time()
    pl = ai.plan(q, cfg)
    rows = search.search(pl["queries"], pl.get("cat") or "all")
    rules.annotate(rows)
    ai_out = ai.judge(pl.get("want") or q, rows, cfg)
    rank = {p["ih"]: p for p in ai_out.get("picks") or []}
    for r in rows:
        p = rank.get(r["ih"])
        r["pick"] = bool(p)
        if p:
            r["ai_reason"] = p["r"]
    rows.sort(key=lambda r: (not r.get("pick"), -r.get("seeds", 0)))
    payload = {
        "q": q, "queries": pl["queries"], "cat": pl.get("cat"), "want": pl.get("want"),
        "note": ai_out.get("note") or "", "rows": rows[:60],
        "took": round(time.time() - t0, 1),
        "ai_fallback": bool(pl.get("fallback") or ai_out.get("fallback")),
    }
    cache_put(q, payload)
    return payload


def main():
    """入口：起服务。pip 装的和仓库里跑的是同一个。"""
    import threading
    import webbrowser
    url = "http://127.0.0.1:%d/" % PORT
    print("magnet.ai on " + url, flush=True)
    # 第一次打开：后台把下载器装好、配好。不阻塞页面。
    def _boot():
        from . import bootstrap
        d = bootstrap.load()
        if d.get("state") not in bootstrap.DONE:
            bootstrap.run()

    threading.Thread(target=_boot, daemon=True).start()
    threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()


if __name__ == "__main__":
    main()