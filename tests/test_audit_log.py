"""Hash-chained audit log: appending, verification and tamper detection."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from open_sysrev.audit import (
    GENESIS_HASH,
    AuditError,
    AuditEvent,
    AuditLog,
    Stage,
    ai_actor,
    canonical_json,
    hash_value,
    is_ai_actor,
    sha256_hex,
    validate_actor,
)
from open_sysrev.audit.log import _tail, format_timestamp
from tests.conftest import Clock


def make_log(tmp_path: Path, clock: Clock, n: int = 3) -> AuditLog:
    log = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    log.create()
    for i in range(n):
        log.append(
            actor="alice",
            stage=Stage.SCREENING,
            action="screening.decide",
            inputs_hash=hash_value({"record": i}),
            outputs_hash=hash_value({"decision": "include"}),
            details={"record": i, "note": "naïve ✓"},
        )
    return log


def lines(log: AuditLog) -> list[str]:
    return log.path.read_text(encoding="utf-8").splitlines()


def write_lines(log: AuditLog, content: list[str]) -> None:
    log.path.write_text("".join(line + "\n" for line in content), encoding="utf-8")


def test_canonical_json_is_order_and_whitespace_independent() -> None:
    assert canonical_json({"b": 1, "a": [1, 2]}) == b'{"a":[1,2],"b":1}'
    assert hash_value({"a": 1, "b": 2}) == hash_value({"b": 2, "a": 1})
    assert canonical_json({"x": "ü"}) == '{"x":"ü"}'.encode()
    assert sha256_hex("abc") == sha256_hex(b"abc")
    with pytest.raises(ValueError, match="JSON compliant"):
        canonical_json({"x": float("nan")})


def test_append_builds_a_valid_chain(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock)
    events = list(log.events())
    assert [e.seq for e in events] == [0, 1, 2]
    assert events[0].prev_hash == GENESIS_HASH
    assert events[1].prev_hash == events[0].hash
    assert events[2].prev_hash == events[1].hash
    assert all(e.compute_hash() == e.hash for e in events)
    assert events[0].timestamp == "2027-01-01T09:00:00.000000Z"
    report = log.verify()
    assert report.ok
    assert report.event_count == 3
    assert report.head_hash == events[-1].hash
    # Each line is itself canonical JSON.
    first = lines(log)[0]
    assert first == canonical_json(json.loads(first)).decode()


def test_empty_log_verifies(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock, n=0)
    report = log.verify()
    assert report.ok
    assert report.event_count == 0
    assert report.head_hash is None
    assert log.head() is None


def test_create_refuses_to_overwrite(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock, n=1)
    with pytest.raises(AuditError, match="refusing to overwrite"):
        log.create()


def test_append_requires_existing_log(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "missing.jsonl")
    with pytest.raises(AuditError, match="does not exist"):
        log.append(actor="alice", stage="review", action="review.init")


def test_verify_missing_file(tmp_path: Path) -> None:
    report = AuditLog(tmp_path / "missing.jsonl").verify()
    assert not report.ok
    assert "does not exist" in str(report.errors[0])


def test_detects_edited_event(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock)
    content = lines(log)
    event = json.loads(content[1])
    event["details"]["record"] = 99
    content[1] = json.dumps(event)
    write_lines(log, content)
    report = log.verify()
    assert not report.ok
    assert any("line 2" in str(e) and "edited" in str(e) for e in report.errors)


def test_detects_edit_with_recomputed_own_hash(tmp_path: Path, clock: Clock) -> None:
    """Re-hashing an edited event still breaks the link to the next event."""
    log = make_log(tmp_path, clock)
    content = lines(log)
    event = AuditEvent.model_validate_json(content[1])
    forged = event.model_copy(update={"actor": "mallory"})
    forged = forged.model_copy(update={"hash": forged.compute_hash()})
    content[1] = forged.to_line()
    write_lines(log, content)
    report = log.verify()
    assert not report.ok
    assert any("line 3" in str(e) and "prev_hash" in str(e) for e in report.errors)


def test_detects_deleted_event(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock)
    content = lines(log)
    del content[1]
    write_lines(log, content)
    messages = [str(e) for e in log.verify().errors]
    assert any("seq is 2, expected 1" in m for m in messages)
    assert any("prev_hash" in m for m in messages)


def test_detects_reordered_events(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock)
    content = lines(log)
    content[1], content[2] = content[2], content[1]
    write_lines(log, content)
    assert not log.verify().ok


def test_detects_inserted_event(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock)
    content = lines(log)
    content.insert(1, content[0])
    write_lines(log, content)
    assert not log.verify().ok


def test_trailing_truncation_needs_expected_head(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock)
    head = log.verify().head_hash
    assert head is not None
    write_lines(log, lines(log)[:-1])
    assert log.verify().ok  # a shorter chain is still a valid chain ...
    report = log.verify(expect_head=head)  # ... but not the one recorded earlier
    assert not report.ok
    assert "removed from the end" in str(report.errors[-1])
    assert log.verify(expect_head=report.head_hash).ok


def test_detects_garbage_and_blank_lines(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock)
    content = lines(log)
    content[1] = "{not json"
    content.insert(2, "")
    write_lines(log, content)
    messages = [str(e) for e in log.verify().errors]
    assert any("line 2: not a valid event" in m for m in messages)
    assert any("blank line" in m for m in messages)


def test_detects_unknown_field(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock, n=1)
    event = json.loads(lines(log)[0])
    event["extra"] = 1
    write_lines(log, [json.dumps(event)])
    assert not log.verify().ok


def test_partial_last_line_blocks_append(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock, n=2)
    with log.path.open("a", encoding="utf-8") as fh:
        fh.write('{"seq": 2, "timest')
    report = log.verify()
    assert any("newline" in str(e) for e in report.errors)
    with pytest.raises(AuditError, match="newline"):
        log.append(actor="alice", stage="review", action="review.note")


def test_corrupt_last_line_blocks_append(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock, n=2)
    content = lines(log)
    content[-1] = content[-1].replace('"alice"', '"bob"')
    write_lines(log, content)
    with pytest.raises(AuditError, match="fails verification"):
        log.append(actor="alice", stage="review", action="review.note")
    write_lines(log, [*content[:-1], '{"seq": "x"}'])
    with pytest.raises(AuditError, match="not a valid event"):
        log.append(actor="alice", stage="review", action="review.note")


def test_events_raises_on_invalid_line(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock, n=1)
    write_lines(log, [*lines(log), "", "[]"])
    with pytest.raises(AuditError, match=":3: invalid event"):
        list(log.events())


def test_backwards_timestamp_is_a_warning(tmp_path: Path) -> None:
    times = iter([datetime(2027, 1, 2, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)])
    log = AuditLog(tmp_path / "audit.jsonl", clock=lambda: next(times))
    log.create()
    log.append(actor="alice", stage="review", action="review.a")
    log.append(actor="alice", stage="review", action="review.b")
    report = log.verify()
    assert report.ok
    assert "earlier" in str(report.warnings[0])


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"actor": "has space"}, "without spaces"),
        ({"actor": "ai:"}, "must name a model"),
        ({"actor": ""}, "non-empty"),
        ({"action": "Bad Action"}, "dotted lowercase"),
        ({"stage": "nonsense"}, "nonsense"),
        ({"inputs_hash": "abc"}, "SHA-256"),
        ({"details": {"x": float("inf")}}, "invalid audit event"),
    ],
)
def test_append_rejects_invalid_events(
    tmp_path: Path, clock: Clock, kwargs: dict[str, object], message: str
) -> None:
    log = make_log(tmp_path, clock, n=0)
    base: dict[str, object] = {"actor": "alice", "stage": "review", "action": "review.note"}
    base.update(kwargs)
    with pytest.raises((AuditError, ValueError), match=message):
        log.append(**base)  # type: ignore[arg-type]
    assert log.path.read_text() == ""


def test_actor_helpers() -> None:
    assert ai_actor("anthropic/claude-opus-5-5") == "ai:anthropic/claude-opus-5-5"
    assert is_ai_actor("ai:x")
    assert not is_ai_actor("orcid:0000-0002-1825-0097")
    assert validate_actor("orcid:0000-0002-1825-0097")
    with pytest.raises(ValueError, match="200"):
        validate_actor("a" * 201)


def test_event_model_rejects_non_utc_timestamp() -> None:
    with pytest.raises(ValueError, match="UTC"):
        AuditEvent(
            seq=0,
            timestamp="2027-01-01T09:00:00+01:00",
            actor="alice",
            stage=Stage.REVIEW,
            action="review.init",
            prev_hash=GENESIS_HASH,
            hash=GENESIS_HASH,
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        format_timestamp(datetime(2027, 1, 1))


def test_tail_reads_last_line_across_chunks(tmp_path: Path) -> None:
    path = tmp_path / "f"
    path.write_bytes(b"a" * 100 + b"\n" + b"b" * 50 + b"\n")
    assert _tail(path, chunk=8).rstrip(b"\n").rsplit(b"\n", 1)[-1] == b"b" * 50
    path.write_bytes(b"only\n")
    assert _tail(path, chunk=2) == b"only\n"


def test_many_appends_stay_consistent(tmp_path: Path, clock: Clock) -> None:
    log = make_log(tmp_path, clock, n=0)
    for i in range(200):
        log.append(actor="alice", stage="screening", action="screening.decide", details={"i": i})
    report = log.verify()
    assert report.ok
    assert report.event_count == 200


# --- QC review findings 8-10 ---------------------------------------------------------


def test_unicode_line_breaks_in_details_verify(tmp_path: Path, clock: Clock) -> None:
    """Regression: U+2028/U+2029/U+0085/U+001C are written raw or escaped, never split on."""
    log = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    log.create()
    text = "page 1\u2028line\u2029para\u0085next\u001cfield"
    log.append(actor="alice", stage=Stage.EXTRACTION, action="extract.quote", details={"q": text})
    log.append(actor="alice", stage=Stage.EXTRACTION, action="extract.quote", details={"q": "b"})
    raw = log.path.read_bytes()
    assert "\u2028".encode() in raw  # written raw, so a str.splitlines reader would break
    report = log.verify()
    assert report.ok, [str(e) for e in report.errors]
    assert report.event_count == 2
    events = list(log.events())
    assert [e.seq for e in events] == [0, 1]
    assert events[0].details["q"] == text
    # And the log can still be extended.
    log.append(actor="alice", stage=Stage.EXTRACTION, action="extract.quote")
    assert AuditLog(log.path).verify().event_count == 3


def test_invalid_utf8_line_is_reported_not_raised(tmp_path: Path, clock: Clock) -> None:
    """Regression: a 0xFF byte used to raise UnicodeDecodeError from verify()."""
    log = make_log(tmp_path, clock, n=2)
    with log.path.open("ab") as fh:
        fh.write(b"\xff\n")
    report = log.verify()
    assert not report.ok
    assert any("UTF-8" in issue.message and issue.line == 3 for issue in report.errors)
    with pytest.raises(AuditError):
        list(log.events())
    with pytest.raises(AuditError):
        AuditLog(log.path, clock=clock).append(actor="a", stage=Stage.REVIEW, action="x")


def test_mid_log_damage_blocks_append(tmp_path: Path, clock: Clock) -> None:
    """Finding 10: append verifies the whole chain, not only the last line."""
    log = make_log(tmp_path, clock, n=3)
    content = lines(log)
    content[0] = content[0].replace('"alice"', '"mallory"')
    write_lines(log, content)
    fresh = AuditLog(log.path, clock=clock)
    with pytest.raises(AuditError, match="fails verification"):
        fresh.append(actor="alice", stage=Stage.REVIEW, action="review.note")
    # The same object, which had already verified the log, notices the file changed.
    with pytest.raises(AuditError, match="fails verification"):
        log.append(actor="alice", stage=Stage.REVIEW, action="review.note")
