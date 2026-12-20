"""Command-line entry point for ``sysrev``.

Implemented commands (Phases 1-2)::

    sysrev init <dir>
    sysrev protocol validate | lock | amend | export
    sysrev audit verify
    sysrev search run | import | log | check | press | prisma-s | declare
    sysrev dedup run | review

Later pipeline stages (screen, extract, appraise, synthesize, report) are planned and
deliberately not stubbed, so the CLI never advertises a feature that does not exist.

Exit codes: 0 success, 1 the review data failed a check or an action was refused,
2 usage error.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from open_sysrev import __version__
from open_sysrev.audit import AuditError, Stage, hash_value, validate_actor
from open_sysrev.protocol import (
    ProtocolError,
    check_completeness,
    export_prospero_markdown,
)
from open_sysrev.protocol.completeness import REGISTRATION_CAVEAT
from open_sysrev.review_folder import ReviewFolder, ReviewFolderError
from open_sysrev.search.cli import ERRORS as SEARCH_ERRORS
from open_sysrev.search.cli import add_search_commands

ACTOR_ENV = "SYSREV_ACTOR"
_ERRORS: tuple[type[Exception], ...] = (
    ProtocolError,
    ReviewFolderError,
    AuditError,
    *SEARCH_ERRORS,
)


def _default_actor() -> str:
    return os.environ.get(ACTOR_ENV) or getpass.getuser()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sysrev",
        description=(
            "open-sysrev: AI-assisted, human-decided systematic reviews (pre-alpha). "
            "Protocol, audit, search and deduplication commands work; later pipeline "
            "stages are not built yet "
            "(see the roadmap in README.md)."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--dir", type=Path, default=Path("."), help="review folder (default: current folder)"
    )
    who = argparse.ArgumentParser(add_help=False)
    who.add_argument(
        "--actor",
        default=None,
        help=f"your id for the audit log (default: ${ACTOR_ENV} or your login name)",
    )

    p_init = sub.add_parser(
        "init", parents=[who], help="create a review folder with a protocol template"
    )
    p_init.add_argument("dir", type=Path, help="folder to create (may exist if empty)")
    p_init.add_argument("--title", help="review title to put in the protocol")
    p_init.add_argument("--seed", type=int, help="global random seed (default: generated)")
    p_init.set_defaults(func=_cmd_init)

    p_protocol = sub.add_parser("protocol", help="validate, lock, amend or export the protocol")
    psub = p_protocol.add_subparsers(dest="protocol_command", metavar="<action>", required=True)

    p_validate = psub.add_parser(
        "validate", parents=[common], help="check structure, lock integrity and completeness"
    )
    p_validate.add_argument(
        "--require-complete",
        action="store_true",
        help="also fail if items required for locking are missing",
    )
    p_validate.set_defaults(func=_cmd_validate)

    p_lock = psub.add_parser("lock", parents=[common, who], help="lock the protocol (version 1)")
    p_lock.set_defaults(func=_cmd_lock)

    p_amend = psub.add_parser(
        "amend",
        parents=[common, who],
        help="record the current edits to a locked protocol as a dated amendment",
    )
    p_amend.add_argument("--what", required=True, help="what changed")
    p_amend.add_argument("--why", required=True, help="why it changed")
    p_amend.set_defaults(func=_cmd_amend)

    p_export = psub.add_parser(
        "export", parents=[common, who], help="export a PROSPERO-style Markdown draft"
    )
    p_export.add_argument("--format", choices=["prospero"], default="prospero")
    p_export.add_argument("-o", "--output", type=Path, help="write to a file instead of stdout")
    p_export.set_defaults(func=_cmd_export)

    p_audit = sub.add_parser("audit", help="check the audit log")
    asub = p_audit.add_subparsers(dest="audit_command", metavar="<action>", required=True)
    p_verify = asub.add_parser("verify", parents=[common], help="verify the hash chain")
    p_verify.add_argument(
        "--expect-head",
        metavar="HASH",
        help="hash of the last event recorded elsewhere; detects removed trailing events",
    )
    p_verify.set_defaults(func=_cmd_verify)

    add_search_commands(sub, common, who)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return 0
    if hasattr(args, "actor"):
        try:
            args.actor = validate_actor(args.actor or _default_actor())
        except ValueError as exc:
            parser.error(str(exc))
        if args.actor.startswith("ai:"):
            parser.error("the CLI records human actions; 'ai:' actor ids are reserved")
    try:
        code: int = func(args)
    except _ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return code


# --- commands --------------------------------------------------------------------------


def _cmd_init(args: argparse.Namespace) -> int:
    folder = ReviewFolder.init(args.dir, actor=args.actor, seed=args.seed, title=args.title)
    print(f"Created review folder {folder.root}")
    print(f"  {folder.protocol_path.name}  protocol template: fill it in")
    print(f"  {folder.audit_path.name}    audit log (2 events)")
    print(f"  {folder.manifest_path.name}  run manifest")
    print("Next: edit protocol.yaml, then run 'sysrev protocol validate'.")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    protocol = folder.load_protocol()  # raises on structural or integrity problems
    report = check_completeness(protocol)
    state = f"locked, version {protocol.version}" if protocol.lock else "draft (not locked)"
    print(f"Protocol is valid: {state}")
    print(f"  content hash: {protocol.content_hash()}")
    if report.missing_required:
        print("Required before locking:")
        for item in report.missing_required:
            print(f"  - {item.label} ({item.path})")
    if report.missing_recommended:
        print("Recommended:")
        for item in report.missing_recommended:
            print(f"  - {item.label} ({item.path})")
    if report.ready_to_lock and not protocol.lock:
        print("Ready to lock: run 'sysrev protocol lock'.")
    print(f"PROSPERO registration readiness ({REGISTRATION_CAVEAT}):")
    if report.ready_for_registration:
        print("  no missing fields found")
    for item in report.missing_for_registration:
        print(f"  - missing: {item.prospero} ({item.path})")
    for note in report.registration_notes:
        print(f"  - {note}")
    if args.require_complete and not report.ready_to_lock:
        return 1
    return 0


def _cmd_lock(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    protocol = folder.lock(actor=args.actor)
    assert protocol.lock is not None
    print(f"Locked protocol version 1 (hash {protocol.lock.content_hash}).")
    print("From now on, record every change with 'sysrev protocol amend --what ... --why ...'.")
    return 0


def _cmd_amend(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    protocol = folder.amend(what=args.what, why=args.why, actor=args.actor)
    amendment = protocol.amendments[-1]
    print(f"Recorded amendment: protocol is now version {amendment.version}.")
    if amendment.changed_fields:
        print("Changed fields:")
        for path in amendment.changed_fields:
            print(f"  - {path}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    protocol = folder.load_protocol()
    text = export_prospero_markdown(protocol)
    if args.output is None:
        sys.stdout.write(text)
        return 0
    args.output.write_text(text, encoding="utf-8")
    folder.audit().append(
        actor=args.actor,
        stage=Stage.PROTOCOL,
        action="protocol.export",
        inputs_hash=protocol.content_hash(),
        outputs_hash=hash_value(text),
        details={"format": args.format, "file": args.output.name, "version": protocol.version},
    )
    print(f"Wrote {args.output}")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    report = folder.audit().verify(expect_head=args.expect_head)
    for warning in report.warnings:
        print(f"warning: {warning}")
    if not report.ok:
        print(f"Audit log FAILED verification ({report.path}):", file=sys.stderr)
        for error in report.errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    print(f"Audit log OK: {report.event_count} events, hash chain intact.")
    print(f"  head: {report.head_hash}")
    if args.expect_head is None:
        print("  Record the head hash elsewhere to detect removal of trailing events later.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
