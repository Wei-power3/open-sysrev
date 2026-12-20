"""Deduplication in a review folder: runs and human decisions, both in the audit log.

* ``sysrev dedup run`` reads every search's records (checking each file against its
  hash in the audit log), applies all human decisions recorded so far, writes
  ``dedup/D001.json`` (groups, merges with reasons, review queue, counts) and logs a
  ``dedup.run`` event with the file's hash and the counts.
* ``sysrev dedup review`` lists the queue; ``--merge A B`` or ``--separate A B`` records a
  ``dedup.decision`` event by a person and runs deduplication again, so the decision
  takes effect at once. A later decision on the same pair replaces the earlier one.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from open_sysrev import __version__
from open_sysrev.audit import AuditEvent, Stage, canonical_json, sha256_hex
from open_sysrev.review_folder import ReviewFolder
from open_sysrev.search.dedup import (
    AUTO_RULES,
    METHOD_VERSION,
    Decision,
    DedupResult,
    HumanDecision,
    Settings,
    deduplicate,
)
from open_sysrev.search.log import SearchError, load_run_records, locked_protocol, search_log

DEDUP_DIR = "dedup"


@dataclass(frozen=True)
class DedupRun:
    dedup_id: str
    path: Path
    result: dict[str, Any]
    event: AuditEvent


def _events(folder: ReviewFolder, action: str) -> list[AuditEvent]:
    return [e for e in folder.audit().events() if e.action == action]


def human_decisions(folder: ReviewFolder) -> list[HumanDecision]:
    return [
        HumanDecision(
            a=e.details["a"],
            b=e.details["b"],
            decision=Decision(e.details["decision"]),
            actor=e.actor,
            reason=e.details["reason"],
            seq=e.seq,
        )
        for e in _events(folder, "dedup.decision")
    ]


def run_dedup(folder: ReviewFolder, *, actor: str, settings: Settings | None = None) -> DedupRun:
    protocol = locked_protocol(folder)
    entries = search_log(folder)
    if not entries:
        raise SearchError("no searches in the log; run or import searches first")
    records = []
    for entry in entries:
        records.extend(load_run_records(folder, entry))
    decisions = human_decisions(folder)
    settings = settings or Settings()
    result: DedupResult = deduplicate(records, decisions, settings)
    dedup_id = f"D{len(_events(folder, 'dedup.run')) + 1:03d}"
    payload = {"dedup_id": dedup_id, "package_version": __version__, **result.as_dict()}
    data = canonical_json(payload) + b"\n"
    path = folder.root / DEDUP_DIR / f"{dedup_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    event = folder.audit().append(
        actor=actor,
        stage=Stage.SEARCH,
        action="dedup.run",
        inputs_hash=protocol.content_hash(),
        outputs_hash=sha256_hex(data),
        details={
            "dedup_id": dedup_id,
            "file": f"{DEDUP_DIR}/{path.name}",
            "package_version": __version__,
            "method_version": METHOD_VERSION,
            "rules": [r.value for r in AUTO_RULES],
            "auto_threshold": settings.auto_threshold,
            "review_threshold": settings.review_threshold,
            "searches": {e.run_id: e.records_hash for e in entries},
            "human_decisions": len(decisions),
            "automatic_merges": sum(m.by == "rule" for m in result.merges),
            "human_merges": sum(m.by != "rule" for m in result.merges),
            "protocol_version": protocol.version,
            **result.counts(),
        },
    )
    return DedupRun(dedup_id, path, payload, event)


def latest_run(folder: ReviewFolder) -> DedupRun:
    runs = _events(folder, "dedup.run")
    if not runs:
        raise SearchError("deduplication has not been run yet ('sysrev dedup run')")
    event = runs[-1]
    path = folder.root / event.details["file"]
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise SearchError(f"{path} is missing") from exc
    if sha256_hex(data) != event.outputs_hash:
        raise SearchError(f"{path} does not match the hash in the audit log (edited?)")
    return DedupRun(event.details["dedup_id"], path, json.loads(data), event)


def decide(
    folder: ReviewFolder, a: str, b: str, decision: Decision, *, actor: str, reason: str
) -> DedupRun:
    """Record a person's decision on a pair, then re-run deduplication."""
    if a == b:
        raise SearchError("a decision needs two different records")
    if not reason.strip():
        raise SearchError("give a reason for the decision")
    known = {r.key for e in search_log(folder) for r in load_run_records(folder, e)}
    missing = [k for k in (a, b) if k not in known]
    if missing:
        raise SearchError(f"unknown record key(s): {', '.join(missing)}")
    folder.audit().append(
        actor=actor,
        stage=Stage.SEARCH,
        action="dedup.decision",
        details={"a": a, "b": b, "decision": decision.value, "reason": reason.strip()},
    )
    settings = None
    runs = _events(folder, "dedup.run")
    if runs:  # keep the thresholds of the last run
        last = runs[-1].details
        settings = Settings(last["auto_threshold"], last["review_threshold"])
    return run_dedup(folder, actor=actor, settings=settings)
