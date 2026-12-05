"""AI layer with two interchangeable backends: the local hermes agent, or a user API key."""
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request

from . import paths
HOME = os.path.expanduser("~")
CFG = paths.config_path()
DATA = paths.usage_dir()

# mode:  none  → 关掉 AI，搜索按原词直搜，安装走本地规则（开箱就能用）
#        agent → 本机一个带 terminal 的 CLI（hermes / claude / codex ...），
#                能自己 cd 进发布文件夹看，安装方案质量最高
#        api   → 任何 OpenAI 兼容接口；只能看文字，看不到 dmg 里面
DEFAULT = {
    "ai": {
        "mode": "none",
        "provider": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "api_key": "",
        "judge_model": "",
        "cmd": "",
    },
    "sources": {
        "engines": "",
        "netdisk": False,
        "prowlarr": {"url": "", "api_key": ""},
        "jackett": {"url": "", "api_key": ""},
    },
    "wine": {"prefer": ""},
    "downloader": {"prefer": "", "cmd": "", "clipboard": True},
}


def load_cfg():
    try:
        with open(CFG, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    out = json.loads(json.dumps(DEFAULT))
    for k, v in (cfg or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def save_cfg(cfg):
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.chmod(CFG, 0o600)


# --- hermes CLI 定位 ---------------------------------------------------------
# 这个服务通常由 .app / launchd 拉起，那里的 PATH 只有 /usr/bin:/bin:/usr/sbin:/sbin，
# 直接 spawn "hermes" 会 FileNotFoundError。先按绝对路径找，再退回 PATH 搜索。
_HERMES_CANDIDATES = [
    os.path.expanduser("~/.local/bin/hermes"),
    os.path.expanduser("~/.hermes/hermes-agent/.hermes/bin/hermes"),
    "/opt/homebrew/bin/hermes",
    "/usr/local/bin/hermes",
]
_EXTRA_PATH = [
    os.path.expanduser("~/.local/bin"),
    os.path.expanduser("~/.hermes/hermes-agent/.hermes/bin"),
]
_HERMES_BIN = None


def _agent_env():
    env = os.environ.copy()
    parts = [p for p in (env.get("PATH") or "").split(":") if p]
    for p in _EXTRA_PATH:
        if p not in parts:
            parts.append(p)
    env["PATH"] = ":".join(parts)
    env.setdefault("HOME", HOME)
    return env


def hermes_bin():
    global _HERMES_BIN
    if _HERMES_BIN:
        return _HERMES_BIN
    for p in _HERMES_CANDIDATES:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            _HERMES_BIN = p
            return p
    w = shutil.which("hermes", path=_agent_env()["PATH"])
    if w:
        _HERMES_BIN = w
        return w
    raise RuntimeError("找不到 hermes 可执行文件（试过 %s）" % ", ".join(_HERMES_CANDIDATES))


def _run_agent(prompt, usage_file, timeout, cwd=None):
    os.makedirs(os.path.dirname(usage_file), exist_ok=True)
    cmd = [hermes_bin(), "-z", prompt, "-t", "terminal", "--usage-file", usage_file]
    try:
        p = subprocess.run(cmd, cwd=cwd or HOME, capture_output=True, text=True,
                           timeout=timeout, env=_agent_env())
    except FileNotFoundError:
        raise RuntimeError("hermes 起不来：%s 不存在" % cmd[0])
    except subprocess.TimeoutExpired:
        raise RuntimeError("hermes 超时（%ds）" % timeout)
    out = (p.stdout or "").strip()
    if p.returncode != 0 and not out:
        eb = (p.stderr or "").strip().splitlines()[-3:]
        raise RuntimeError("hermes 退出码 %s：%s" % (p.returncode, " / ".join(eb)))
    return p.stdout or ""


def _extract_json(text):
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(t[i:j + 1])
    except ValueError:
        return None


def _via_agent(prompt, timeout=240, cwd=None):
    import time as _t
    os.makedirs(DATA, exist_ok=True)
    uf = os.path.join(DATA, "usage-%d.json" % int(_t.time() * 1000))
    return _run_agent(prompt, uf, timeout, cwd=cwd)


def _via_api(prompt, cfg, timeout=180):
    ai = cfg["ai"]
    key = (ai.get("api_key") or "").strip()
    if not key:
        raise RuntimeError("api mode without key")
    base = (ai.get("base_url") or "").rstrip("/")
    model = ai.get("model") or "gpt-4o-mini"
    anthropic = "anthropic" in base or ai.get("provider") == "anthropic"
    if anthropic:
        url = base + "/messages"
        body = {"model": model, "max_tokens": 1500,
                "messages": [{"role": "user", "content": prompt}]}
        hdrs = {"x-api-key": key, "anthropic-version": "2023-06-01",
                "content-type": "application/json"}
    else:
        url = base + "/chat/completions"
        body = {"model": model, "temperature": 0.2,
                "messages": [{"role": "user", "content": prompt}]}
        hdrs = {"Authorization": "Bearer " + key, "content-type": "application/json"}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    if anthropic:
        return "".join(c.get("text", "") for c in d.get("content", []))
    return d["choices"][0]["message"]["content"]


def _via_cmd(template, prompt, timeout, cwd):
    """任意命令模板：{prompt} 会被替换。cwd 传进去，能自己看文件的才看得见。"""
    import shlex
    line = template.replace("{prompt}", shlex.quote(prompt))
    try:
        p = subprocess.run(["/bin/sh", "-c", line], capture_output=True, text=True,
                           timeout=timeout, cwd=cwd or HOME, env=_agent_env())
    except subprocess.TimeoutExpired:
        raise RuntimeError("命令超时（%ds）" % timeout)
    if p.returncode != 0 and not (p.stdout or "").strip():
        tail = (p.stderr or "").strip().splitlines()[-2:]
        raise RuntimeError("命令退出 %s：%s" % (p.returncode, " / ".join(tail)))
    return p.stdout or ""


def complete(prompt, cfg=None, timeout=240, cwd=None):
    cfg = cfg or load_cfg()
    mode = (cfg["ai"].get("mode") or "none").lower()
    if mode in ("none", "off", "disabled", ""):
        raise RuntimeError("AI 关掉了（mode=none）")
    if mode == "api":
        return _via_api(prompt, cfg, timeout=timeout)
    tmpl = (cfg["ai"].get("cmd") or "").strip()
    if tmpl:
        return _via_cmd(tmpl, prompt, timeout, cwd)
    return _via_agent(prompt, timeout=timeout, cwd=cwd)


def ask_json(system, user, cfg=None, timeout=240):
    """system+user 两段式的 JSON 调用，解析失败返回 {}。"""
    text = complete(system + "\n\n" + user, cfg, timeout=timeout)
    try:
        out = _extract_json(text)
        return out if isinstance(out, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


PLAN_PROMPT = """你是资源检索助手，同时也能正常聊天。判断用户这句话的意图。
只输出 JSON，不要解释，不要 markdown：
{{"intent":"search|chat","carry":true|false,"queries":["英文名","中文名或别名","year 或 edition"],"cat":"movies|tv|games|software|books|music|all","want":"一句话说明用户真正想要什么"}}

判断规则：
- 只有「找/下载/有没有/来一个」某个资源（游戏、电影、剧、软件、书、音乐）时 intent=search。
- 闲聊、问问题、问「这个能不能跑」「你叫什么」之类一律 intent=chat，此时 queries 给空数组、cat 给 all。
- intent=search 时 queries 用搜索引擎友好的短词，最多 4 条；中文请求必须给出英文原名（战地5 → "Battlefield V"；辛德勒的名单 → "Schindler's List"）。
- 资源只从 BT 索引器取，不要给出网页/网盘/在线观看之类的来源，也不要在 want 里写「去某网站」。

## 上下文（必读，优先于上面的举例）
下面是同一会话里之前的对话和「上一轮检索对象」。用户这句话经常是**接着上一轮说的**，
例如「换个版本」「太小了/太大了」「要中文的」「有种子吗」「那战地1呢」「还有别的吗」。
遇到这类指代/省略：
- carry=true，并把上一轮的对象继承下来，queries 仍然要写出**完整作品名**的英文原名（不要只写「换一个」）。
- 用户只是对结果提意见（「不要重打包」「要能联机的」）也 carry=true，queries 沿用上一轮对象，want 里写清新的筛选条件。
- 只有当用户明确提到另一部作品（「那战地1呢」）时，queries 换成新作品，carry=false。
- 和上一轮完全无关的新请求，carry=false。
- queries 里**只能出现真实的作品名/年份/版本词**。禁止输出 TARGET、PLACEHOLDER、示例、query、作品名 这类占位符；拿不准就照抄上一轮给的英文原名，再补一个别名。
- carry=true 表示这句话本身不成句（「换个小的」「要中文的」），此时 queries 必须是**上一轮作品的完整名字**，不能是这句话里的词。

{history}

上一轮检索对象：{last}

用户输入：{q}"""

CHAT_PROMPT = """你是 magnet.ai，用户本机的资源助手。回答要短、直给、不说客套话。
- 用户问的是电脑/游戏/软件相关的问题时，可以直接用命令查本机（跑 ps/df/ls、读日志）。
- 你没有任何联网能力，也不要给网页链接、网盘链接或在线观看地址。
- 用户要是想找/下资源，就让他直接说出名字（「说名字，我去 BT 索引里搜」），不要自己给来源。
- 不要凭空编造；不确定就说不知道。
- 中文回答，最多 120 字，除非用户要求细节。
- 用户在追问上文时（「这个」「它」「刚刚那个」），指的就是「上一轮检索对象」，不要反问他要找什么。

{history}
上一轮检索对象：{last}
用户：{q}"""

JUDGE_PROMPT = """你是下载前的判定员。下面是真实搜到的条目（已由本地规则标注 verdict）。
任务：挑出最多 8 条最值得下的，按优先级排序，给每条一句中文理由（≤30 字）。
只输出 JSON，不要解释，不要 markdown：
{{"note":"一句话总结（≤40 字）","picks":[{{"ih":"条目里的 ih","v":"ok|warn|no","r":"理由"}}]}}

规则：
- 只能引用列表里出现过的 ih，禁止编造条目。
- 只选与用户要的**同一部作品**的条目；同系列的前作/续作（例如要战地5却给战地3、战地1）算不相关，不要选，也不要当成替代品推荐。
- 列表里没有同一作品的条目时，picks 返回空数组，并在 note 里直说「没搜到」。
- verdict=no 的条目除非用户明确要，否则不要选。
- 优先种子多、体积合理、画质/版本好的。

用户想要：{want}

条目：
{rows}"""


_JUNK_Q = {"target", "placeholder", "example", "query", "search", "keyword",
           "作品名", "示例", "占位符", "资源名", "名称", "xxx", "todo", "n/a"}


def _clean_queries(qs, q=""):
    """丢掉占位符 / 空词 / 原句复读，plan 的 queries 不许比用户瞎。"""
    out = []
    raw = (q or "").strip().lower()
    for x in qs:
        s = str(x).strip().strip("[]\"'`")
        if not s or len(s) < 2:
            continue
        if s.lower() in _JUNK_Q:
            continue
        if s.lower() == raw:
            continue
        if len(s) == 1:
            continue
        out.append(s)
    return out


def plan(q, cfg=None, timeout=180, history="", last=""):
    cfg = cfg or load_cfg()
    hist = (history or "").strip()[-2400:]
    last = (last or "").strip()[:300]
    prompt = PLAN_PROMPT.format(q=q,
                               history=("## 之前几轮对话\n" + hist) if hist else "## 之前几轮对话\n（无）",
                               last=(last or "（无，这是新会话的第一句）"))
    try:
        txt = complete(prompt, cfg, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        # AI 掉线也要能搜：按原词直搜，并把原因带回前端
        return {"intent": "search", "queries": [q], "cat": "all", "want": q,
                "carry": False, "fallback": True, "ai_error": str(e)[:200]}
    d = _extract_json(txt)
    if not d:
        return {"intent": "search", "queries": [q], "cat": "all", "want": q,
                "carry": False, "fallback": True}
    qs = _clean_queries(d.get("queries") or [], q)
    cat = str(d.get("cat") or "all")
    if cat not in ("movies", "tv", "games", "software", "books", "music", "all"):
        cat = "all"
    intent = "chat" if str(d.get("intent") or "").lower() == "chat" else "search"
    carry = bool(d.get("carry")) and bool(last)
    if intent == "search" and not qs:
        qs = [q]
    return {"intent": intent, "queries": qs[:4], "cat": cat, "want": d.get("want") or q,
            "carry": carry}


SUMMARY_PROMPT = """把下面这段资源检索对话压缩成要点，给下一次对话当背景用。
只输出纯文本，不超过 150 字，保留：用户找过哪些作品（中英文名）、他的偏好（体积/画质/语言/重打包/能联机）、
明确拒绝过什么。不要客套话，不要 markdown。

{turns}"""


def summarize(turns_text, cfg=None, timeout=180):
    """把旧对话折成一段摘要，用于长会话压缩（替代无上限的历史堆叠）。"""
    txt = turns_text.strip()
    if not txt:
        return ""
    try:
        out = complete(SUMMARY_PROMPT.format(turns=txt[-3000:]), cfg, timeout=timeout)
    except Exception:  # noqa: BLE001
        return ""
    return " ".join((out or "").split())[:300]



def chat_answer(q, history="", cfg=None, timeout=300, last=""):
    cfg = cfg or load_cfg()
    prompt = CHAT_PROMPT.format(history=("## 之前几轮对话\n" + history.strip()[-1800:]) if history.strip()
                                else "## 之前几轮对话\n（无）",
                                last=(last or "").strip()[:300] or "（无）", q=q)
    try:
        if cfg["ai"].get("mode") == "api":
            txt = _via_api(prompt, cfg, timeout=timeout)
        else:
            txt = _via_agent_chat(prompt, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        return "AI 后端没起来：%s" % str(e)[:200]
    return (txt or "").strip()


def _via_agent_chat(prompt, timeout=300):
    # terminal only: chat may inspect this Mac, but it must never fetch resources
    # from the web — every resource lookup has to go through the BT search path.
    uf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                      "usage-chat-%d.json" % int(__import__("time").time() * 1000))
    return _run_agent(prompt, uf, timeout)


def judge(want, rows, cfg=None, timeout=240):
    cfg = cfg or load_cfg()
    slim = [{"ih": r["ih"], "name": r["name"][:110], "gb": round((r.get("size") or 0) / 1e9, 1),
             "seeds": r.get("seeds"), "verdict": r.get("verdict")} for r in rows[:40]]
    try:
        txt = complete(JUDGE_PROMPT.format(want=want, rows=json.dumps(slim, ensure_ascii=False)),
                       cfg, timeout=timeout)
    except Exception:  # noqa: BLE001
        return {"note": "", "picks": [], "fallback": True}
    d = _extract_json(txt)
    if not d:
        return {"note": "", "picks": [], "fallback": True}
    picks = []
    for p in d.get("picks") or []:
        ih = str(p.get("ih") or "").strip().lower()
        if ih:
            picks.append({"ih": ih, "v": str(p.get("v") or "ok"), "r": str(p.get("r") or "")[:80]})
    return {"note": str(d.get("note") or "")[:120], "picks": picks}


def test(cfg=None):
    import time
    cfg = cfg or load_cfg()
    t0 = time.time()
    out = complete('只输出 JSON：{"ok":true}', cfg, timeout=90)
    ok = '"ok"' in (out or "")
    return {"ok": ok, "mode": cfg["ai"].get("mode"), "ms": int((time.time() - t0) * 1000),
            "sample": (out or "")[:120]}
