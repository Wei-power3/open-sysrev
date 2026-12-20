"""Running and importing searches, and the search log (PRISMA-S).

Every search, whether run through an API connector or imported from an exported file, is
one ``search.run`` or ``search.import`` event in the audit log. The event holds what
PRISMA-S asks to report (database, interface, the exact query as run, limits, filters,
date, record count, who ran it) plus the locked protocol's content hash and version, and
the SHA-256 of the stored records. The *search log* is read back from these events; there
is no second copy that could drift.

Files in the review folder::

    search/
      runs/S001.jsonl      normalised records, one JSON object per line (hash in the log)
      raw/S001/...         raw API pages or a copy of the imported file (git-ignored:
                           may contain copyrighted abstracts)

A search needs a locked protocol, and its query must be one of the protocol's
``search.strategies``. Changing a query therefore needs a protocol amendment first.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from open_sysrev.audit import AuditEvent, Stage, hash_value, sha256_hex
from open_sysrev.audit.log import format_timestamp, utc_now
from open_sysrev.protocol.schema import DatabaseStrategy, Protocol
from open_sysrev.review_folder import ReviewFolder
from open_sysrev.search.config import SearchConfig
from open_sysrev.search.connectors import CONNECTORS, Connector, SearchResult
from open_sysrev.search.http import Transport, loggable_params
from open_sysrev.search.imports import ImportFormat, read_export
from open_sysrev.search.records import Record

SEARCH_DIR = "search"
RUN_ACTIONS = ("search.run", "search.import")
#: Builds a connector; tests use it to replace sleeping and the clock.
ConnectorFactory = Callable[[type[Connector], Transport, SearchConfig], Connector]


class SearchError(Exception):
    """A search could not be run, imported or read back."""


@dataclass(frozen=True)
class SearchLogEntry:
    """One row of the search log, read from a ``search.run``/``search.import`` event."""

    run_id: str
    kind: str  # "api" or "import"
    strategy_id: str
    database: str
    interface: str
    query: str
    parameters: dict[str, str]
    limits: list[str]
    filters: list[str]
    date_searched: str  # ISO date (UTC for API runs; as stated for imports)
    record_count: int
    reported_total: int | None
    complete: bool
    actor: str
    protocol_version: int
    protocol_hash: str
    records_hash: str
    event_seq: int
    timestamp: str
    details: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_event(cls, event: AuditEvent) -> SearchLogEntry:
        d = event.details
        return cls(
            run_id=d["run_id"],
            kind="api" if event.action == "search.run" else "import",
            strategy_id=d["strategy_id"],
            database=d["database"],
            interface=d.get("interface") or "",
            query=d["query"],
            parameters=dict(d.get("parameters") or {}),
            limits=list(d.get("limits") or []),
            filters=list(d.get("filters") or []),
            date_searched=d["date_searched"],
            record_count=int(d["record_count"]),
            reported_total=d.get("reported_total"),
            complete=bool(d.get("complete", True)),
            actor=event.actor,
            protocol_version=int(d["protocol_version"]),
            protocol_hash=event.inputs_hash or "",
            records_hash=event.outputs_hash or "",
            event_seq=event.seq,
            timestamp=event.timestamp,
            details=d,
        )


# --- folder helpers --------------------------------------------------------------------


def search_dir(folder: ReviewFolder) -> Path:
    return folder.root / SEARCH_DIR


def records_path(folder: ReviewFolder, run_id: str) -> Path:
    return search_dir(folder) / "runs" / f"{run_id}.jsonl"


def index_path(folder: ReviewFolder, run_id: str) -> Path:
    return search_dir(folder) / "runs" / f"{run_id}.index.jsonl"


#: Written once, when ``search/runs/`` is first created. Deleting it is the explicit
#: opt-in to commit full records (see docs/user-guide/search-and-dedup.md).
RUNS_GITIGNORE = """\
# Full search records (titles, abstracts, authors) come from the databases and may be
# copyrighted, so they are not committed by default. The *.index.jsonl files (record ids
# and hashes) are committed, so counts and the audit log stay verifiable.
# To share full records, check the databases' terms, then delete this file.
*.jsonl
!*.index.jsonl
"""


def _runs_dir(folder: ReviewFolder) -> Path:
    path = search_dir(folder) / "runs"
    if not path.exists():
        path.mkdir(parents=True)
        (path / ".gitignore").write_text(RUNS_GITIGNORE, encoding="utf-8")
    return path


def index_bytes(records: list[Record]) -> bytes:
    """Slim index of a run: identifiers and hashes only, no titles or abstracts."""
    lines = [
        json.dumps(
            {
                "key": r.key,
                "source_db": r.source_db,
                "source_record_id": r.source_record_id,
                "doi": r.doi,
                "pmid": r.pmid,
                "pmcid": r.pmcid,
                "raw_hash": r.raw_hash,
                "record_hash": hash_value(r.model_dump(mode="json")),
            },
            sort_keys=True,
        )
        for r in records
    ]
    return ("\n".join(lines) + "\n").encode("utf-8") if lines else b""


def _save_records(folder: ReviewFolder, run_id: str, records: list[Record]) -> tuple[str, str]:
    """Write the full records and the slim index; return their hashes."""
    _runs_dir(folder)
    data, index = records_bytes(records), index_bytes(records)
    _write_atomic(records_path(folder, run_id), data)
    _write_atomic(index_path(folder, run_id), index)
    return sha256_hex(data), sha256_hex(index)


def raw_dir(folder: ReviewFolder, run_id: str) -> Path:
    path = search_dir(folder) / "raw" / run_id
    path.mkdir(parents=True, exist_ok=True)
    ignore = path.parent / ".gitignore"
    if not ignore.exists():
        ignore.write_text(
            "# Raw search results may contain copyrighted abstracts; not for publication.\n*\n",
            encoding="utf-8",
        )
    return path


def records_bytes(records: list[Record]) -> bytes:
    lines = [
        json.dumps(r.model_dump(mode="json"), sort_keys=True, ensure_ascii=False) for r in records
    ]
    return ("\n".join(lines) + "\n").encode("utf-8") if lines else b""


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def search_events(folder: ReviewFolder) -> list[AuditEvent]:
    return [e for e in folder.audit().events() if e.action in RUN_ACTIONS]


def search_log(folder: ReviewFolder) -> list[SearchLogEntry]:
    return [SearchLogEntry.from_event(e) for e in search_events(folder)]


def next_run_id(folder: ReviewFolder) -> str:
    return f"S{len(search_events(folder)) + 1:03d}"


def load_run_records(folder: ReviewFolder, entry: SearchLogEntry) -> list[Record]:
    """Read a run's records and check them against the hash in the audit log."""
    path = records_path(folder, entry.run_id)
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        hint = (
            " Full records are not committed by default; only the index is"
            f" ({index_path(folder, entry.run_id).name}). Get the records file from whoever ran"
            " the search, or re-run it."
            if index_path(folder, entry.run_id).exists()
            else ""
        )
        raise SearchError(f"{path} is missing (records of search {entry.run_id}).{hint}") from exc
    if sha256_hex(data) != entry.records_hash:
        raise SearchError(
            f"{path} does not match the hash recorded in the audit log for "
            f"{entry.run_id} (edited after the search?)"
        )
    return [Record.model_validate_json(line) for line in data.decode("utf-8").split("\n") if line]


def verify_index(folder: ReviewFolder, entry: SearchLogEntry) -> int:
    """Check a run's slim index against the audit log; return its record count.

    Works without the full records file, so a shared review folder stays verifiable.
    """
    path = index_path(folder, entry.run_id)
    expected = entry.details.get("index_hash")
    if expected is None:
        raise SearchError(f"search {entry.run_id} was logged without an index")
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise SearchError(f"{path} is missing (index of search {entry.run_id})") from exc
    if sha256_hex(data) != expected:
        raise SearchError(f"{path} does not match the hash recorded in the audit log")
    count = sum(1 for line in data.decode("utf-8").split("\n") if line)
    if count != entry.record_count:
        raise SearchError(f"{path} lists {count} records; the audit log says {entry.record_count}")
    return count


def load_all_records(folder: ReviewFolder) -> list[Record]:
    records: list[Record] = []
    for entry in search_log(folder):
        records.extend(load_run_records(folder, entry))
    return records


# --- protocol ------------------------------------------------------------------------


def locked_protocol(folder: ReviewFolder) -> Protocol:
    protocol = folder.load_protocol()  # refuses unrecorded changes
    if protocol.lock is None:
        raise SearchError(
            "the protocol is not locked; lock it ('sysrev protocol lock') before searching, "
            "so every search can be traced to a fixed protocol version"
        )
    return protocol


def find_strategy(protocol: Protocol, name: str, *, need_connector: bool) -> DatabaseStrategy:
    """Find a strategy by id, or by connector name when exactly one strategy uses it."""
    strategy = protocol.search.strategy(name)
    if strategy is None and need_connector:
        matches = [
            s for s in protocol.search.strategies if s.connector and s.connector.value == name
        ]
        if len(matches) == 1:
            strategy = matches[0]
        elif len(matches) > 1:
            ids = ", ".join(s.id for s in matches)
            raise SearchError(f"several strategies use connector {name!r} ({ids}); give the id")
    if strategy is None:
        known = ", ".join(s.id for s in protocol.search.strategies) or "none"
        raise SearchError(
            f"no search strategy {name!r} in the locked protocol (known: {known}). Add it to "
            "search.strategies and record the change with 'sysrev protocol amend'."
        )
    if need_connector and strategy.connector is None:
        raise SearchError(
            f"strategy {strategy.id!r} has no connector: run it on "
            f"{strategy.interface or 'the database platform'} and import the export with "
            f"'sysrev search import <file> --strategy {strategy.id}'"
        )
    return strategy


# --- running and importing -----------------------------------------------------------


def run_search(
    folder: ReviewFolder,
    name: str,
    *,
    actor: str,
    transport: Transport,
    config: SearchConfig,
    max_records: int | None = None,
    allow_incomplete: bool = False,
    connector_factory: ConnectorFactory | None = None,
    now: Callable[[], datetime] = utc_now,
) -> SearchLogEntry:
    protocol = locked_protocol(folder)
    strategy = find_strategy(protocol, name, need_connector=True)
    assert strategy.connector is not None
    cls = CONNECTORS[strategy.connector.value]
    connector = (
        connector_factory(cls, transport, config) if connector_factory else cls(transport, config)
    )
    run_id = next_run_id(folder)
    started = now()
    result: SearchResult = connector.search(
        strategy.query, strategy.parameters, key_prefix=run_id, max_records=max_records
    )
    if not result.complete and not allow_incomplete:
        raise SearchError(
            f"{connector.database} reported {result.reported_total} records but "
            f"{len(result.records)} were retrieved; nothing was saved. "
            + " ".join(result.notes)
            + " Re-run with --allow-incomplete to keep a partial result (it is logged as such)."
        )
    # Name records after the database as the protocol names it (e.g. "MEDLINE"), so the
    # PRISMA counts per database match the search log.
    records = [r.model_copy(update={"source_db": strategy.database}) for r in result.records]
    raw = raw_dir(folder, run_id)
    page_hashes = []
    for number, page in enumerate(result.raw_pages, start=1):
        (raw / f"page-{number:04d}.dat").write_bytes(page)
        page_hashes.append(sha256_hex(page))
    records_hash, index_hash = _save_records(folder, run_id, records)
    details: dict[str, Any] = {
        "run_id": run_id,
        "strategy_id": strategy.id,
        "database": strategy.database,
        "interface": strategy.interface or connector.interface,
        "api": connector.interface,
        "connector": connector.name,
        "connector_version": connector.version,
        "endpoint": result.endpoint,
        "query": strategy.query,
        "parameters": loggable_params(strategy.parameters),
        "request": result.request,
        "limits": list(strategy.limits),
        "filters": list(strategy.filters),
        "date_searched": started.date().isoformat(),
        "started_at": format_timestamp(started),
        "finished_at": format_timestamp(now()),
        "reported_total": result.reported_total,
        "record_count": len(result.records),
        "complete": result.complete,
        "max_records": max_records,
        "query_translation": result.query_translation,
        "raw_page_hashes": page_hashes,
        "requests_made": connector.client.request_count,
        "config": config.describe(),
        "notes": result.notes,
        "protocol_version": protocol.version,
        "index_hash": index_hash,
    }
    event = folder.audit().append(
        actor=actor,
        stage=Stage.SEARCH,
        action="search.run",
        inputs_hash=protocol.content_hash(),
        outputs_hash=records_hash,
        details=details,
    )
    return SearchLogEntry.from_event(event)


def import_search(
    folder: ReviewFolder,
    path: Path,
    *,
    strategy_id: str,
    actor: str,
    date_searched: date,
    export_date: date | None = None,
    fmt: ImportFormat | None = None,
    reported_total: int | None = None,
) -> SearchLogEntry:
    protocol = locked_protocol(folder)
    strategy = find_strategy(protocol, strategy_id, need_connector=False)
    run_id = next_run_id(folder)
    result = read_export(path, source_db=strategy.database, key_prefix=run_id, fmt=fmt)
    notes = list(result.notes)
    if result.count_required and reported_total != len(result.records):
        given = (
            "no --reported-total was given"
            if reported_total is None
            else f"the database reported {reported_total} but {len(result.records)} were read"
        )
        raise SearchError(
            f"{path.name}: record boundaries are uncertain ({result.count_required}), so two "
            f"records could have been read as one, and {given}. Nothing was imported. Give "
            "--reported-total with the hit count the database showed; the import is accepted "
            "only when the counts match."
        )
    complete = True
    if reported_total is None:
        notes.append(
            "no reported total given (--reported-total): the file's record count could not "
            "be checked against the number the database showed"
        )
    elif reported_total != len(result.records):
        complete = False
        notes.append(
            f"the platform reported {reported_total} records but the file holds "
            f"{len(result.records)}; check the export (incomplete or batched?)"
        )
    shutil.copyfile(path, raw_dir(folder, run_id) / path.name)
    records_hash, index_hash = _save_records(folder, run_id, result.records)
    details: dict[str, Any] = {
        "run_id": run_id,
        "strategy_id": strategy.id,
        "database": strategy.database,
        "interface": strategy.interface or "",
        "query": strategy.query,
        "parameters": loggable_params(strategy.parameters),
        "limits": list(strategy.limits),
        "filters": list(strategy.filters),
        "date_searched": date_searched.isoformat(),
        "export_date": (export_date or date_searched).isoformat(),
        "file": path.name,
        "file_hash": result.file_hash,
        "format": result.format.value,
        "encoding": result.encoding,
        "reported_total": reported_total,
        "record_count": len(result.records),
        "complete": complete,
        "count_checked": reported_total is not None,
        "notes": notes,
        "protocol_version": protocol.version,
        "index_hash": index_hash,
    }
    event = folder.audit().append(
        actor=actor,
        stage=Stage.SEARCH,
        action="search.import",
        inputs_hash=protocol.content_hash(),
        outputs_hash=records_hash,
        details=details,
    )
    return SearchLogEntry.from_event(event)


def log_markdown(entries: list[SearchLogEntry]) -> str:
    """The search log as Markdown: one section per search, query verbatim."""
    out = ["# Search log", ""]
    if not entries:
        return "\n".join([*out, "No searches recorded yet.", ""])
    out += [
        "| Run | Database | Interface | Date searched | Records | Reported | Complete | By |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for e in entries:
        out.append(
            f"| {e.run_id} | {e.database} | {e.interface} | {e.date_searched} | {e.record_count} "
            f"| {'' if e.reported_total is None else e.reported_total} "
            f"| {'yes' if e.complete else '**no**'} | {e.actor} |"
        )
    out.append("")
    for e in entries:
        out += [f"## {e.run_id}: {e.database} ({e.strategy_id})", ""]
        out.append(f"- Method: {'API search' if e.kind == 'api' else 'imported export file'}")
        out.append(f"- Interface: {e.interface}")
        out.append(f"- Date searched: {e.date_searched}")
        if e.kind == "import":
            out.append(
                f"- File: `{e.details.get('file')}` (SHA-256 `{e.details.get('file_hash')}`)"
            )
            out.append(f"- Export date: {e.details.get('export_date')}")
        else:
            out.append(f"- Endpoint: {e.details.get('endpoint')}")
        out.append(f"- Protocol version {e.protocol_version}, hash `{e.protocol_hash}`")
        out.append(f"- Records: {e.record_count} (SHA-256 `{e.records_hash}`)")
        if e.limits:
            out.append("- Limits: " + "; ".join(e.limits))
        if e.filters:
            out.append("- Search filters: " + "; ".join(e.filters))
        if e.parameters:
            out.append(
                "- Parameters: " + ", ".join(f"`{k}={v}`" for k, v in sorted(e.parameters.items()))
            )
        out += ["", "Query as run:", "", "```text", e.query, "```", ""]
        translation = e.details.get("query_translation")
        if translation:
            out += ["Query as interpreted by the database:", "", "```text", translation, "```", ""]
        for note in e.details.get("notes") or []:
            out.append(f"> Note: {note}")
        out.append("")
    return "\n".join(out)


def log_hash(entries: list[SearchLogEntry]) -> str:
    return hash_value([e.details for e in entries])


def declare(folder: ReviewFolder, item: int, status: str, text: str, *, actor: str) -> AuditEvent:
    """Record a person's PRISMA-S declaration (see :mod:`open_sysrev.search.prisma_s`)."""
    from open_sysrev.search.prisma_s import DECLARABLE, Status

    if item not in DECLARABLE:
        allowed = ", ".join(str(i) for i in sorted(DECLARABLE))
        raise SearchError(
            f"PRISMA-S item {item} is assessed from the audit log, not declared "
            f"(declarable items: {allowed})"
        )
    chosen = Status(status)
    if chosen is Status.UNMET:
        raise SearchError("declare 'met' or 'not_applicable'; an undeclared item is unmet")
    if not text.strip():
        raise SearchError("describe what was done (or why the item does not apply)")
    protocol = locked_protocol(folder)
    return folder.audit().append(
        actor=actor,
        stage=Stage.SEARCH,
        action="search.declare",
        inputs_hash=protocol.content_hash(),
        details={"item": item, "status": chosen.value, "text": text.strip()},
    )
