"""Append-only, hash-chained JSONL audit log.

Each line of ``audit.jsonl`` is one :class:`AuditEvent` in canonical JSON. Every event
stores the SHA-256 of the previous event (``prev_hash``) and its own SHA-256 (``hash``),
computed over all of its other fields. Changing, inserting, deleting or reordering any
event breaks the chain, which :meth:`AuditLog.verify` reports.

Removing events from the *end* of the log leaves a valid but shorter chain. That can only
be detected against a head hash recorded somewhere else (a git commit, a report, a
registry entry); pass it to :meth:`AuditLog.verify` as ``expect_head``. See
``docs/adr/0002-audit-hash-chain.md``.

Lines are separated by ``\n`` only. Event text is written as UTF-8 without escaping
non-ASCII characters, so a string may legitimately contain U+2028, U+2029 or U+0085;
every reader here splits the raw bytes on ``\n`` and never uses ``str.splitlines``.

The log assumes a single writer at a time. It is not safe for concurrent appends from
several processes.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from open_sysrev.audit.hashing import GENESIS_HASH, canonical_json, is_sha256_hex, sha256_hex

_ACTION_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
_AI_PREFIX = "ai:"


class Stage(StrEnum):
    """Review stage an event belongs to."""

    REVIEW = "review"  # folder creation, manifest, configuration
    PROTOCOL = "protocol"
    SEARCH = "search"
    SCREENING = "screening"
    FULLTEXT = "fulltext"
    EXTRACTION = "extraction"
    APPRAISAL = "appraisal"
    SYNTHESIS = "synthesis"
    CERTAINTY = "certainty"
    REPORTING = "reporting"


class AuditError(Exception):
    """Raised when the audit log cannot be read or appended to safely."""


def utc_now() -> datetime:
    """Current time in UTC (the default clock)."""
    return datetime.now(UTC)


def format_timestamp(moment: datetime) -> str:
    """Format an aware datetime as ISO 8601 UTC with microseconds and a ``Z`` suffix."""
    if moment.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return moment.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def ai_actor(model: str) -> str:
    """Actor id for an AI system, e.g. ``ai:anthropic/claude-opus-5-5``."""
    return f"{_AI_PREFIX}{model}"


def is_ai_actor(actor: str) -> bool:
    """True if ``actor`` identifies an AI system rather than a human."""
    return actor.startswith(_AI_PREFIX)


def validate_actor(actor: str) -> str:
    """Check an actor id and return it unchanged.

    Humans are identified by any id without whitespace (a username, an e-mail address,
    ``orcid:0000-...``). AI systems are ``ai:<model>``.
    """
    if not actor or any(c.isspace() for c in actor):
        raise ValueError(f"actor must be a non-empty id without spaces, got {actor!r}")
    if len(actor) > 200:
        raise ValueError("actor id is longer than 200 characters")
    if is_ai_actor(actor) and len(actor) == len(_AI_PREFIX):
        raise ValueError("AI actor must name a model, e.g. 'ai:anthropic/claude-opus-5-5'")
    return actor


class AuditEvent(BaseModel):
    """One entry in the audit log."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seq: int = Field(ge=0, description="0-based position in the log.")
    timestamp: str = Field(description="ISO 8601 UTC, e.g. 2026-12-20T10:00:00.000000Z.")
    actor: str = Field(description="Human id, or ai:<model> for an AI system.")
    stage: Stage
    action: str = Field(description="Dotted lowercase verb, e.g. 'protocol.lock'.")
    inputs_hash: str | None = None
    outputs_hash: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    hash: str

    @field_validator("timestamp")
    @classmethod
    def _utc_timestamp(cls, value: str) -> str:
        if not value.endswith("Z"):
            raise ValueError("timestamp must be UTC and end with 'Z'")
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value

    @field_validator("actor")
    @classmethod
    def _actor(cls, value: str) -> str:
        return validate_actor(value)

    @field_validator("action")
    @classmethod
    def _action(cls, value: str) -> str:
        if not _ACTION_RE.match(value):
            raise ValueError(f"action must be dotted lowercase words, got {value!r}")
        return value

    @field_validator("inputs_hash", "outputs_hash", "prev_hash", "hash")
    @classmethod
    def _hex(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256_hex(value):
            raise ValueError("must be a lowercase hex SHA-256 digest")
        return value

    def body(self) -> dict[str, Any]:
        """All fields except ``hash``: the content the event hash covers."""
        return self.model_dump(mode="json", exclude={"hash"})

    def compute_hash(self) -> str:
        return sha256_hex(canonical_json(self.body()))

    def to_line(self) -> str:
        return canonical_json(self.model_dump(mode="json")).decode("utf-8")


@dataclass(frozen=True)
class VerificationIssue:
    line: int  # 1-based line number in the file, 0 for whole-log issues
    message: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.message}" if self.line else self.message


@dataclass
class VerificationReport:
    path: Path
    event_count: int = 0
    head_hash: str | None = None
    errors: list[VerificationIssue] = field(default_factory=list)
    warnings: list[VerificationIssue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


class AuditLog:
    """Append-only, hash-chained event log stored as JSON Lines."""

    def __init__(self, path: Path | str, clock: Callable[[], datetime] = utc_now) -> None:
        self.path = Path(path)
        self._clock = clock
        # (size, mtime_ns, head hash) of the file when this object last verified the
        # whole chain or appended to it; lets repeated appends skip re-verifying.
        self._verified: tuple[int, int, str | None] | None = None

    # -- writing -------------------------------------------------------------------

    def create(self) -> None:
        """Create an empty log. Refuses to overwrite an existing one."""
        if self.path.exists():
            raise AuditError(f"{self.path} already exists; refusing to overwrite an audit log")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch()

    def append(
        self,
        *,
        actor: str,
        stage: Stage | str,
        action: str,
        inputs_hash: str | None = None,
        outputs_hash: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        """Append one event and return it.

        Before the first append through this object, and again whenever the file has
        changed since this object last verified or wrote it (different size or
        modification time), the whole chain is verified; the append is refused if
        :meth:`verify` reports any error. A damaged log is therefore not extended by this
        class. (A same-size, same-mtime edit made between two appends by another program
        is not re-checked until the next full :meth:`verify`.)
        """
        if not self.path.exists():
            raise AuditError(f"audit log {self.path} does not exist (run 'sysrev init')")
        if self._verified is None or self._verified[:2] != self._stat():
            report = self.verify()
            if not report.ok:
                first = report.errors[0]
                raise AuditError(
                    f"{self.path} fails verification ({first}); "
                    "run 'sysrev audit verify' and repair the log before appending"
                )
        head = self.head()
        seq = 0 if head is None else head.seq + 1
        prev_hash = GENESIS_HASH if head is None else head.hash
        fields: dict[str, Any] = {
            "seq": seq,
            "timestamp": format_timestamp(self._clock()),
            "actor": actor,
            "stage": Stage(stage),
            "action": action,
            "inputs_hash": inputs_hash,
            "outputs_hash": outputs_hash,
            "details": details or {},
            "prev_hash": prev_hash,
            "hash": GENESIS_HASH,  # placeholder, replaced below
        }
        try:
            draft = AuditEvent(**fields)
            # Round-trip through JSON so the hash covers exactly what is written.
            canonical_json(draft.details)
        except (ValidationError, TypeError, ValueError) as exc:
            raise AuditError(f"invalid audit event: {exc}") from exc
        event = draft.model_copy(update={"hash": draft.compute_hash()})
        line = event.to_line() + "\n"
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
        self._verified = (*self._stat(), event.hash)
        return event

    def _stat(self) -> tuple[int, int]:
        st = self.path.stat()
        return st.st_size, st.st_mtime_ns

    # -- reading -------------------------------------------------------------------

    def head(self) -> AuditEvent | None:
        """The last event, or ``None`` for an empty log.

        Checks that the last line is complete and that its own hash is correct.
        """
        raw = _tail(self.path)
        if not raw.strip():
            return None
        if not raw.endswith(b"\n"):
            raise AuditError(
                f"{self.path} does not end with a newline (interrupted write?); "
                "run 'sysrev audit verify' before appending"
            )
        last_bytes = raw.rstrip(b"\n").rsplit(b"\n", 1)[-1]
        try:
            event = AuditEvent.model_validate_json(last_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValidationError) as exc:
            raise AuditError(f"last line of {self.path} is not a valid event: {exc}") from exc
        if event.compute_hash() != event.hash:
            raise AuditError(f"last event in {self.path} fails its hash check")
        return event

    def events(self) -> Iterator[AuditEvent]:
        """Iterate over events without verifying the chain (use :meth:`verify` for that)."""
        for number, line in enumerate(_lines(self.path.read_bytes()), start=1):
            if not line.strip():
                continue
            try:
                yield AuditEvent.model_validate_json(line.decode("utf-8"))
            except (UnicodeDecodeError, ValidationError) as exc:
                raise AuditError(f"{self.path}:{number}: invalid event: {exc}") from exc

    def verify(self, expect_head: str | None = None) -> VerificationReport:
        """Check every event and the hash chain; never raises for a damaged log."""
        report = VerificationReport(path=self.path)
        if not self.path.exists():
            report.errors.append(VerificationIssue(0, f"{self.path} does not exist"))
            return report

        expected_prev: str | None = GENESIS_HASH
        expected_seq = 0
        last_time: datetime | None = None
        try:
            raw = self.path.read_bytes()
        except OSError as exc:
            report.errors.append(VerificationIssue(0, f"cannot read {self.path}: {exc}"))
            return report
        if raw and not raw.endswith(b"\n"):
            report.errors.append(
                VerificationIssue(0, "file does not end with a newline (interrupted write?)")
            )
        for number, line_bytes in enumerate(_lines(raw), start=1):
            if not line_bytes.strip():
                report.errors.append(VerificationIssue(number, "blank line inside the log"))
                continue
            try:
                line = line_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                report.errors.append(VerificationIssue(number, f"not valid UTF-8: {exc}"))
                expected_prev = None
                expected_seq += 1
                continue
            try:
                payload = json.loads(line)
                event = AuditEvent.model_validate(payload)
            except (json.JSONDecodeError, ValidationError) as exc:
                report.errors.append(VerificationIssue(number, f"not a valid event: {exc}"))
                expected_prev = None  # chain position unknown after a broken line
                expected_seq += 1
                continue

            if event.seq != expected_seq:
                report.errors.append(
                    VerificationIssue(number, f"seq is {event.seq}, expected {expected_seq}")
                )
            if expected_prev is not None and event.prev_hash != expected_prev:
                report.errors.append(
                    VerificationIssue(
                        number,
                        "prev_hash does not match the previous event "
                        "(an event was changed, removed, inserted or reordered)",
                    )
                )
            if event.compute_hash() != event.hash:
                report.errors.append(
                    VerificationIssue(number, "hash does not match the event content (edited)")
                )
            moment = datetime.fromisoformat(event.timestamp.replace("Z", "+00:00"))
            if last_time is not None and moment < last_time:
                report.warnings.append(
                    VerificationIssue(number, "timestamp is earlier than the previous event")
                )
            last_time = moment
            expected_prev = event.hash
            expected_seq = event.seq + 1
            report.event_count += 1
            report.head_hash = event.hash

        if expect_head is not None and report.head_hash != expect_head:
            report.errors.append(
                VerificationIssue(
                    0,
                    f"head hash is {report.head_hash}, expected {expect_head} "
                    "(events may have been removed from the end, or added since)",
                )
            )
        return report


def _lines(raw: bytes) -> list[bytes]:
    """Split on ``\n`` only (never on other Unicode line breaks)."""
    if not raw:
        return []
    parts = raw.split(b"\n")
    if raw.endswith(b"\n"):
        parts.pop()
    return parts


def _tail(path: Path, chunk: int = 65536) -> bytes:
    """Return the end of ``path`` containing at least its last complete line.

    Reads backwards in chunks so appending stays cheap on large logs.
    """
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        pos = size
        data = b""
        while pos > 0:
            step = min(chunk, pos)
            pos -= step
            fh.seek(pos)
            data = fh.read(step) + data
            # Need a newline before the last line's content (or the start of the file).
            if data.rstrip(b"\n").count(b"\n") >= 1:
                break
        return data
