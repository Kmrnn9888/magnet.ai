"""Ask this machine what it is. One job: a fixed shape, nothing guessed.

The field names below are the contract. `platforms.py` reads them, `install.py`
reads them, the page reads them — so they change only on purpose, together.

Unknown stays None. A wrong value here is worse than a missing one: every
verdict downstream would inherit the lie.
"""
import json
import os
import platform
import subprocess
import sys

from . import paths
from . import providers
PATH = paths.machine_path()
FIELDS = ("platform", "arch", "chip", "model", "ram_gb", "macos", "cores",
          "free_gb", "wine", "wines", "downloader", "downloaders")


def _sh(cmd, timeout=8):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (p.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _gb(nbytes):
    try:
        return round(int(nbytes) / 1e9, 1)
    except (TypeError, ValueError):
        return None


def free_gb(path="~"):
    try:
        st = os.statvfs(os.path.expanduser(path))
        return round(st.f_bavail * st.f_frsize / 1e9, 1)
    except (OSError, AttributeError, ValueError):
        return None


def detect():
    is_mac = sys.platform == "darwin"
    m = {k: None for k in FIELDS}
    m["platform"] = "mac" if is_mac else ("win" if os.name == "nt" else "linux")
    m["arch"] = _sh(["uname", "-m"]) or platform.machine() or None
    m["model"] = _sh(["sysctl", "-n", "hw.model"]) or None
    m["chip"] = (_sh(["sysctl", "-n", "machdep.cpu.brand_string"])
                 or ("Apple Silicon" if m["arch"] == "arm64" and is_mac else None))
    m["ram_gb"] = _gb(_sh(["sysctl", "-n", "hw.memsize"]))
    m["cores"] = _int(_sh(["sysctl", "-n", "hw.ncpu"]))
    m["macos"] = _sh(["sw_vers", "-productVersion"]) or None
    m["free_gb"] = free_gb()

    dl = providers.downloaders()
    m["downloaders"] = [d["id"] for d in dl]
    m["downloader"] = dl[0]["id"] if dl else None

    ws = providers.wines()
    m["wines"] = [w["id"] for w in ws]
    m["wine"] = ws[0]["id"] if ws else None
    return m


def save(m=None):
    m = m or detect()
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)
    return m


def load():
    """Read what we recorded last time; detect once if there is nothing yet."""
    try:
        with open(PATH, encoding="utf-8") as f:
            m = json.load(f)
        if all(k in m for k in FIELDS):
            return m
    except (OSError, ValueError):
        pass
    return save()


if __name__ == "__main__":
    print(json.dumps(save(), ensure_ascii=False, indent=2))