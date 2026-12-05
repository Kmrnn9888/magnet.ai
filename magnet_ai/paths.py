"""Where magnet.ai keeps its state — one answer, one place.

Before 0.5 every module hard-coded ``~/.radar``. Now they all ask here, so the
directory can move (and did: ``~/.magnet-ai``) without editing call sites.

Resolution order:

  1. ``$MAGNET_AI_HOME`` — tests, and anyone who wants the state elsewhere
  2. ``~/.magnet-ai``
  3. legacy ``~/.radar`` — copied over **once**, then left untouched, so an
     older install (or an .app built from it) keeps working after the upgrade

Nothing here is created until someone asks for it with ``create=True``; the
read-only setup check must never leave a directory behind just by looking.
"""
import os
import shutil

APP_DIR = ".magnet-ai"
LEGACY_DIR = ".radar"
MARKER = ".migrated-from-radar"

_DONE = False


def home():
    """The one directory everything lives under. No side effects."""
    env = (os.environ.get("MAGNET_AI_HOME") or "").strip()
    if env:
        return os.path.abspath(os.path.expanduser(env))
    return os.path.expanduser("~/" + APP_DIR)


def legacy_home():
    return os.path.expanduser("~/" + LEGACY_DIR)


def migrated():
    """Copy ``~/.radar`` into ``~/.magnet-ai`` the first time we are asked.

    Copy, not move: an old .app bundle still points at ``~/.radar`` and users
    would rather keep both than lose the config the copy was meant to save.
    Idempotent, best-effort, never raises — a failed migration must not stop
    the app from starting.
    """
    global _DONE
    if _DONE:
        return False
    _DONE = True
    new, old = home(), legacy_home()
    if not os.path.isdir(old) or os.path.exists(os.path.join(new, MARKER)):
        return False
    try:
        os.makedirs(new, exist_ok=True)
        for name in os.listdir(old):
            if name in ("tmp", "logs"):      # scratch, not state
                continue
            src, dst = os.path.join(old, name), os.path.join(new, name)
            if os.path.exists(dst):
                continue
            if os.path.isdir(src):
                shutil.copytree(src, dst, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("tmp", "logs"))
            else:
                shutil.copy2(src, dst)
        with open(os.path.join(new, MARKER), "w", encoding="utf-8") as f:
            f.write("copied from %s\n" % old)
    except OSError:
        pass
    return True


def data_dir(create=False):
    migrated()
    d = home()
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def path(*parts, create=False):
    """``path("config.json")`` → ``<home>/config.json``; makes the parent if asked."""
    d = data_dir(create=create)
    return os.path.join(d, *parts)


def config_path():
    return path("config.json")


def machine_path():
    return path("machine.json")


def learned_path():
    return path("learned.json")


def catalog_path():
    return path("catalog.json")


def essentials_path():
    return path("essentials.json")


def db_path():
    """Search cache / conversation state. Lives with the rest of the state.

    (It used to sit inside the package directory, i.e. in site-packages once
    installed — wiped by the next upgrade, and not writable for a system
    Python. Anything that must survive an upgrade belongs here.)
    """
    return path("state.db")


def bootstrap_path():
    return path("bootstrap.json")


def vendor_dir():
    return path("vendor")


def tmp_dir(create=False):
    d = path("tmp")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def log_dir(create=False):
    d = path("logs")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def usage_dir(create=False):
    d = path("usage")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def downloads():
    return os.path.expanduser("~/Downloads")


def save_dir():
    """Where magnet.ai-side copies of a finished download go."""
    return os.path.join(downloads(), "magnet-ai")


def release_roots():
    """Every directory that may hold a downloaded release, newest layout first.

    ``~/RadarReleases`` is the pre-0.5 location; it stays in the list so people
    who upgrade mid-download can still find the folder they just finished.
    """
    roots = [save_dir(), downloads(), os.path.expanduser("~/RadarReleases")]
    out = []
    for r in roots:
        if r and r not in out:
            out.append(r)
    return out
