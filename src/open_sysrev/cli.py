"""Command-line entry point for ``sysrev``.

Only ``--version`` and ``--help`` work in Phase 0. Pipeline subcommands
(init, search, screen, extract, appraise, synthesize, report, validate)
are planned for later phases and are deliberately not stubbed here, so the
CLI never advertises a feature that does not exist.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from open_sysrev import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sysrev",
        description=(
            "open-sysrev: AI-assisted, human-decided systematic reviews (pre-alpha). "
            "Pipeline commands are not implemented yet; see the roadmap in README.md."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
