"""``sysrev search ...`` and ``sysrev dedup ...`` commands."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from open_sysrev.audit import Stage, hash_value
from open_sysrev.review_folder import ReviewFolder
from open_sysrev.search.config import SearchConfigError, load_search_config
from open_sysrev.search.connectors import ConnectorError
from open_sysrev.search.dedup import Decision, Settings
from open_sysrev.search.dedup_log import decide, latest_run, run_dedup
from open_sysrev.search.http import SearchHTTPError, Transport, UrllibTransport
from open_sysrev.search.imports import ExportFileError, ImportFormat
from open_sysrev.search.log import (
    ConnectorFactory,
    SearchError,
    declare,
    import_search,
    load_run_records,
    locked_protocol,
    log_markdown,
    records_path,
    run_search,
    search_log,
    verify_index,
)
from open_sysrev.search.press import press_worksheet
from open_sysrev.search.prisma_s import DECLARABLE, assess, render
from open_sysrev.search.syntax import Severity, check_query

ERRORS: tuple[type[Exception], ...] = (
    SearchError,
    SearchConfigError,
    SearchHTTPError,
    ConnectorError,
    ExportFileError,
    ValueError,
)

#: Replaced in tests so that no command touches the network.
TRANSPORT: Transport = UrllibTransport()
CONNECTOR_FACTORY: ConnectorFactory | None = None


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected a date as YYYY-MM-DD, got {value!r}") from exc


def add_search_commands(
    sub: Any, common: argparse.ArgumentParser, who: argparse.ArgumentParser
) -> None:
    p_search = sub.add_parser("search", help="run, import and report searches (PRISMA-S)")
    ssub = p_search.add_subparsers(dest="search_command", metavar="<action>", required=True)

    p_run = ssub.add_parser(
        "run",
        parents=[common, who],
        help="run one of the locked protocol's strategies through its API connector",
    )
    p_run.add_argument("strategy", help="strategy id, or connector name if only one uses it")
    p_run.add_argument("--max-records", type=int, help="stop after this many records")
    p_run.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="keep a result with fewer records than the database reported (logged as such)",
    )
    p_run.set_defaults(func=_cmd_run)

    p_import = ssub.add_parser(
        "import", parents=[common, who], help="import results exported from a database"
    )
    p_import.add_argument("file", type=Path, help="RIS, MEDLINE/NBIB or CSV/TSV export")
    p_import.add_argument("--strategy", required=True, help="the protocol strategy that was run")
    p_import.add_argument(
        "--date-searched", required=True, type=_date, help="date the search was run (YYYY-MM-DD)"
    )
    p_import.add_argument("--export-date", type=_date, help="date of export, if different")
    p_import.add_argument("--format", choices=[f.value for f in ImportFormat])
    p_import.add_argument(
        "--reported-total", type=int, help="hit count shown by the database, to check the file"
    )
    p_import.set_defaults(func=_cmd_import)

    p_log = ssub.add_parser("log", parents=[common], help="show the search log")
    p_log.add_argument("--format", choices=["table", "markdown", "json"], default="table")
    p_log.set_defaults(func=_cmd_log)

    p_verify = ssub.add_parser(
        "verify",
        parents=[common],
        help="check every search's index (and full records, where present) against the audit log",
    )
    p_verify.set_defaults(func=_cmd_verify)

    p_check = ssub.add_parser(
        "check", parents=[common], help="syntax-check the protocol's search strategies"
    )
    p_check.set_defaults(func=_cmd_check)

    p_press = ssub.add_parser(
        "press", parents=[common, who], help="export a PRESS 2015 worksheet for a peer reviewer"
    )
    p_press.add_argument("-o", "--output", type=Path, help="write to a file instead of stdout")
    p_press.set_defaults(func=_cmd_press)

    p_prisma = ssub.add_parser(
        "prisma-s", parents=[common, who], help="PRISMA-S checklist report from the search log"
    )
    p_prisma.add_argument("-o", "--output", type=Path, help="write to a file instead of stdout")
    p_prisma.set_defaults(func=_cmd_prisma_s)

    p_declare = ssub.add_parser(
        "declare",
        parents=[common, who],
        help="declare a PRISMA-S item done outside the tool (e.g. citation searching)",
    )
    p_declare.add_argument("item", type=int, choices=sorted(DECLARABLE))
    p_declare.add_argument("--status", required=True, choices=["met", "not_applicable"])
    p_declare.add_argument("--text", required=True, help="what was done, or why it does not apply")
    p_declare.set_defaults(func=_cmd_declare)

    p_dedup = sub.add_parser("dedup", help="deduplicate search results")
    dsub = p_dedup.add_subparsers(dest="dedup_command", metavar="<action>", required=True)
    p_drun = dsub.add_parser("run", parents=[common, who], help="deduplicate all search results")
    p_drun.add_argument("--auto-threshold", type=float, default=Settings.auto_threshold)
    p_drun.add_argument("--review-threshold", type=float, default=Settings.review_threshold)
    p_drun.set_defaults(func=_cmd_dedup_run)
    p_review = dsub.add_parser(
        "review", parents=[common, who], help="list uncertain pairs, or decide one"
    )
    group = p_review.add_mutually_exclusive_group()
    group.add_argument("--merge", nargs=2, metavar=("A", "B"), help="these are duplicates")
    group.add_argument("--separate", nargs=2, metavar=("A", "B"), help="these are different")
    p_review.add_argument("--reason", default="", help="why (required with a decision)")
    p_review.set_defaults(func=_cmd_dedup_review)


# --- search ---------------------------------------------------------------------------


def _cmd_run(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    entry = run_search(
        folder,
        args.strategy,
        actor=args.actor,
        transport=TRANSPORT,
        config=load_search_config(),
        max_records=args.max_records,
        allow_incomplete=args.allow_incomplete,
        connector_factory=CONNECTOR_FACTORY,
    )
    print(
        f"{entry.run_id}: {entry.database} returned {entry.record_count} record(s)"
        + (f" of {entry.reported_total} reported" if entry.reported_total is not None else "")
        + ("" if entry.complete else " (INCOMPLETE)")
    )
    for note in entry.details.get("notes") or []:
        print(f"  note: {note}")
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    entry = import_search(
        folder,
        args.file,
        strategy_id=args.strategy,
        actor=args.actor,
        date_searched=args.date_searched,
        export_date=args.export_date,
        fmt=ImportFormat(args.format) if args.format else None,
        reported_total=args.reported_total,
    )
    print(
        f"{entry.run_id}: imported {entry.record_count} record(s) for {entry.database} "
        f"({entry.details['format']})" + ("" if entry.complete else " (COUNT MISMATCH)")
    )
    for note in entry.details.get("notes") or []:
        print(f"  note: {note}")
    if not entry.details.get("count_checked"):
        print(
            "WARNING: record count not checked. Re-import with --reported-total <hits shown "
            "by the database> to confirm the export is complete.",
            file=sys.stderr,
        )
    return 0


def _cmd_log(args: argparse.Namespace) -> int:
    entries = search_log(ReviewFolder(args.dir))
    if args.format == "json":
        print(json.dumps([e.details | {"actor": e.actor} for e in entries], indent=2))
    elif args.format == "markdown":
        sys.stdout.write(log_markdown(entries))
    elif not entries:
        print("No searches recorded yet.")
    else:
        for e in entries:
            flag = "" if e.complete else "  INCOMPLETE"
            print(
                f"{e.run_id}  {e.date_searched}  {e.database:<20} {e.record_count:>7}  "
                f"{e.kind:<6} {e.strategy_id} ({e.actor}){flag}"
            )
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    entries = search_log(folder)
    for entry in entries:
        count = verify_index(folder, entry)
        if records_path(folder, entry.run_id).exists():
            load_run_records(folder, entry)
            status = "index and full records OK"
        else:
            status = "index OK; full records not present"
        print(f"{entry.run_id}: {count} record(s), {status}")
    if not entries:
        print("No searches recorded yet.")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    protocol = ReviewFolder(args.dir).load_protocol()
    if not protocol.search.strategies:
        print("No strategies in search.strategies.")
        return 0
    errors = 0
    for s in protocol.search.strategies:
        findings = check_query(s.query, dialect=s.connector.value if s.connector else None)
        print(f"{s.id} ({s.database}): " + ("no problems found" if not findings else ""))
        for f in findings:
            print(f"  {f}")
        errors += sum(f.severity is Severity.ERROR for f in findings)
    print("Syntax checks only: a clean result is not a peer review of the search.")
    return 1 if errors else 0


def _write_report(
    args: argparse.Namespace, folder: ReviewFolder, text: str, action: str, inputs: str
) -> int:
    if args.output is None:
        sys.stdout.write(text)
        return 0
    args.output.write_text(text, encoding="utf-8")
    folder.audit().append(
        actor=args.actor,
        stage=Stage.SEARCH,
        action=action,
        inputs_hash=inputs,
        outputs_hash=hash_value(text),
        details={"file": args.output.name},
    )
    print(f"Wrote {args.output}")
    return 0


def _cmd_press(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    protocol = folder.load_protocol()
    return _write_report(
        args, folder, press_worksheet(protocol), "search.press_export", protocol.content_hash()
    )


def _cmd_prisma_s(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    protocol = locked_protocol(folder)
    events = list(folder.audit().events())
    entries = search_log(folder)
    text = render(assess(protocol, entries, events), entries, protocol)
    head = events[-1].hash if events else ""
    return _write_report(args, folder, text, "search.prisma_s_export", hash_value(head))


def _cmd_declare(args: argparse.Namespace) -> int:
    declare(ReviewFolder(args.dir), args.item, args.status, args.text, actor=args.actor)
    print(f"Recorded PRISMA-S item {args.item} as {args.status}.")
    return 0


# --- dedup ----------------------------------------------------------------------------


def _print_counts(result: dict[str, Any]) -> None:
    c = result["counts"]
    print(f"  identified: {c['identified']}")
    for source, n in c["identified_by_source"].items():
        print(f"    {source}: {n}")
    print(f"  duplicates removed: {c['duplicates_removed']}")
    print(f"  unique records: {c['unique']}")
    print(f"  pairs awaiting human review: {c['pending_review']}")


def _cmd_dedup_run(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    run = run_dedup(
        folder,
        actor=args.actor,
        settings=Settings(args.auto_threshold, args.review_threshold),
    )
    print(f"{run.dedup_id}: wrote {run.path.relative_to(folder.root)}")
    _print_counts(run.result)
    if run.result["counts"]["pending_review"]:
        print("Review the uncertain pairs with 'sysrev dedup review'.")
    return 0


def _cmd_dedup_review(args: argparse.Namespace) -> int:
    folder = ReviewFolder(args.dir)
    if args.merge or args.separate:
        a, b = args.merge or args.separate
        decision = Decision.MERGE if args.merge else Decision.SEPARATE
        run = decide(folder, a, b, decision, actor=args.actor, reason=args.reason)
        print(f"Recorded: {a} and {b} -> {decision.value}. Re-ran deduplication ({run.dedup_id}).")
        _print_counts(run.result)
        return 0
    run = latest_run(folder)
    queue = run.result["queue"]
    if not queue:
        print(f"{run.dedup_id}: no pairs await review.")
        return 0
    records = _records_by_key(folder)
    print(f"{run.dedup_id}: {len(queue)} pair(s) await review")
    for item in queue:
        print(f"\n{item['a']}  vs  {item['b']}   ({item['reason']})")
        for key in (item["a"], item["b"]):
            r = records.get(key, {})
            print(
                f"  {key}: {r.get('title')!s:.110}\n"
                f"      {', '.join(r.get('authors', [])[:3])} ({r.get('year')}); "
                f"{r.get('journal')}; doi {r.get('doi')}; pmid {r.get('pmid')}"
            )
    print("\nDecide with: sysrev dedup review --merge A B --reason '...'  (or --separate)")
    return 0


def _records_by_key(folder: ReviewFolder) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for entry in search_log(folder):
        for r in load_run_records(folder, entry):
            out[r.key] = r.model_dump(mode="json")
    return out


__all__ = ["ERRORS", "add_search_commands"]
