"""open-sysrev: AI-assisted, human-decided systematic reviews.

Pre-alpha. Only the package skeleton and CLI entry point exist in this release.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("open-sysrev")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without install
    __version__ = "0.0.0.dev0"

__all__ = ["__version__"]
