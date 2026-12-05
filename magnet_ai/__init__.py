"""magnet.ai — 本机资源检索 + 一键安装（macOS）。"""
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _dist_version

try:  # installed: pyproject is the only place the version lives
    __version__ = _dist_version("magnet-ai")
except PackageNotFoundError:  # straight from a git checkout
    __version__ = "0.6.0"
