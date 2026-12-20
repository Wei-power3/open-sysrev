"""End-to-end: review folder and the `sysrev` CLI (init, protocol, audit)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from open_sysrev.audit import AuditLog, load_manifest
from open_sysrev.audit.manifest import build_manifest, dependency_versions
from open_sysrev.cli import main
from open_sysrev.protocol import load_protocol
from open_sysrev.review_folder import ReviewFolder, ReviewFolderError
from tests.conftest import write_content

pytestmark = pytest.mark.usefixtures("no_actor_env")


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


@pytest.fixture
def review(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    root = tmp_path / "review"
    code, out, _ = run(capsys, "init", str(root), "--seed", "42", "--title", "Knee: exercise")
    assert code == 0, out
    return root


@pytest.fixture
def filled(review: Path, complete_data: dict[str, Any]) -> Path:
    write_content(review / "protocol.yaml", complete_data)
    return review


@pytest.fixture
def locked(filled: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    code, _, err = run(capsys, "protocol", "lock", "--dir", str(filled))
    assert code == 0, err
    return filled


def actions(root: Path) -> list[str]:
    return [e.action for e in AuditLog(root / "audit.jsonl").events()]


# --- init ------------------------------------------------------------------------------


def test_init_creates_folder(review: Path) -> None:
    assert (review / "protocol.yaml").read_text().startswith("# open-sysrev protocol")
    protocol = load_protocol(review / "protocol.yaml")
    assert protocol.title == "Knee: exercise"
    manifest = load_manifest(review / "manifest.json")
    assert manifest.seeds == {"global": 42}
    assert manifest.llm_default_model == "anthropic/claude-opus-5-5"
    assert manifest.protocol_hash is None
    assert "pydantic" in manifest.dependencies
    events = list(AuditLog(review / "audit.jsonl").events())
    assert [e.action for e in events] == ["review.init", "protocol.create"]
    assert events[0].actor == "tester"
    assert events[0].outputs_hash == manifest.content_hash()
    assert events[0].details["seed_source"] == "user"
    assert events[1].outputs_hash == protocol.content_hash()


def test_init_generates_seed_and_refuses_overwrite(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "r"
    assert run(capsys, "init", str(root))[0] == 0
    seed = load_manifest(root / "manifest.json").seeds["global"]
    assert 0 <= seed < 2**31
    code, _, err = run(capsys, "init", str(root))
    assert code == 1
    assert "refusing to overwrite" in err
    with pytest.raises(ReviewFolderError):
        ReviewFolder.init(root, actor="x")


# --- validate ------------------------------------------------------------------------------


def test_validate_draft_lists_missing_items(
    review: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, "protocol", "validate", "--dir", str(review))
    assert code == 0
    assert "Protocol is valid: draft (not locked)" in out
    assert "Required before locking:" in out
    assert "- Review question (review_question)" in out
    code, _, _ = run(capsys, "protocol", "validate", "--dir", str(review), "--require-complete")
    assert code == 1


def test_validate_complete_protocol(filled: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "protocol", "validate", "--dir", str(filled), "--require-complete")
    assert code == 0
    assert "Ready to lock" in out
    assert "Recommended:" in out


def test_validate_reports_readable_errors(review: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_content(review / "protocol.yaml", {"outcomes": [{"id": "O1", "kind": "main"}]})
    code, _, err = run(capsys, "protocol", "validate", "--dir", str(review))
    assert code == 1
    assert "outcomes[0].name: required field is missing" in err
    assert "outcomes[0].kind: Input should be 'primary' or 'secondary' (got 'main')" in err


# --- lock and amend ------------------------------------------------------------------------


def test_lock_refuses_incomplete(review: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "protocol", "lock", "--dir", str(review))
    assert code == 1
    assert "missing items required before locking" in err
    assert actions(review) == ["review.init", "protocol.create"]


def test_lock_writes_lock_snapshot_audit_and_manifest(locked: Path) -> None:
    protocol = load_protocol(locked / "protocol.yaml")
    assert protocol.lock is not None
    assert protocol.lock.locked_by == "tester"
    snapshot = json.loads((locked / "protocol_history" / "v1.json").read_text())
    assert snapshot["content_hash"] == protocol.lock.content_hash
    assert actions(locked)[-1] == "protocol.lock"
    last = list(AuditLog(locked / "audit.jsonl").events())[-1]
    assert last.outputs_hash == protocol.lock.content_hash
    manifest = load_manifest(locked / "manifest.json")
    assert (manifest.protocol_hash, manifest.protocol_version) == (protocol.lock.content_hash, 1)
    assert last.details["manifest_hash"] == manifest.content_hash()


def test_lock_twice_is_refused(locked: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "protocol", "lock", "--dir", str(locked))
    assert code == 1
    assert "already locked" in err


def test_unrecorded_edit_after_lock_is_refused_everywhere(
    locked: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_content(locked / "protocol.yaml", {"review_question": "Silently changed?"})
    for command in (["validate"], ["export"]):
        code, _, err = run(capsys, "protocol", *command, "--dir", str(locked))
        assert code == 1
        assert "without a recorded amendment" in err


def test_amend_records_change(locked: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_content(locked / "protocol.yaml", {"review_question": "Refined question?"})
    code, out, err = run(
        capsys,
        "protocol", "amend", "--dir", str(locked),
        "--what", "Refined the review question",
        "--why", "Feedback from PROSPERO",
        "--actor", "orcid:0000-0002-1825-0097",
    )  # fmt: skip
    assert code == 0, err
    assert "protocol is now version 2" in out
    assert "- review_question" in out
    protocol = load_protocol(locked / "protocol.yaml")
    amendment = protocol.amendments[0]
    assert amendment.author == "orcid:0000-0002-1825-0097"
    assert amendment.changed_fields == ["review_question"]
    assert (locked / "protocol_history" / "v2.json").exists()
    events = list(AuditLog(locked / "audit.jsonl").events())
    assert events[-1].action == "protocol.amend"
    assert events[-1].inputs_hash == amendment.previous_hash
    assert events[-1].outputs_hash == amendment.new_hash
    assert events[-1].details["why"] == "Feedback from PROSPERO"
    assert load_manifest(locked / "manifest.json").protocol_version == 2
    assert run(capsys, "protocol", "validate", "--dir", str(locked))[0] == 0
    assert run(capsys, "audit", "verify", "--dir", str(locked))[0] == 0


def test_amend_without_change_or_lock_is_refused(
    filled: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["protocol", "amend", "--dir", str(filled), "--what", "x", "--why", "y"]
    code, _, err = run(capsys, *args)
    assert code == 1
    assert "not locked" in err
    assert run(capsys, "protocol", "lock", "--dir", str(filled))[0] == 0
    code, _, err = run(capsys, *args)
    assert code == 1
    assert "unchanged" in err


def test_amend_without_snapshot_still_works(
    locked: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (locked / "protocol_history" / "v1.json").write_text("{}", encoding="utf-8")
    write_content(locked / "protocol.yaml", {"country": "France"})
    code, out, _ = run(
        capsys, "protocol", "amend", "--dir", str(locked), "--what", "c", "--why", "w"
    )
    assert code == 0
    assert "Changed fields" not in out


def test_removing_the_lock_by_hand_is_detected(
    locked: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_content(locked / "protocol.yaml", {"lock": None, "review_question": "Changed?"})
    code, _, err = run(capsys, "protocol", "validate", "--dir", str(locked))
    assert code == 1
    assert "audit log records a lock, but protocol.yaml has none" in err
    code, _, err = run(
        capsys, "protocol", "amend", "--dir", str(locked), "--what", "a", "--why", "b"
    )
    assert code == 1
    assert "audit cross-check failed" in err


def test_forged_lock_hash_is_detected(locked: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Editing content and the lock hash together still fails against the audit log."""
    write_content(locked / "protocol.yaml", {"review_question": "Changed?"})
    data = yaml.safe_load((locked / "protocol.yaml").read_text())
    forged = load_protocol(locked / "protocol.yaml").content_hash()
    data["lock"]["content_hash"] = forged
    (locked / "protocol.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    code, _, err = run(capsys, "protocol", "validate", "--dir", str(locked))
    assert code == 1
    assert "hashes differ" in err


def test_lock_not_in_audit_is_detected(locked: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log = locked / "audit.jsonl"
    log.write_text("".join(log.read_text().splitlines(keepends=True)[:2]))
    code, _, err = run(capsys, "protocol", "validate", "--dir", str(locked))
    assert code == 1
    assert "does not record" in err


def test_unreadable_or_missing_audit_log(locked: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log = locked / "audit.jsonl"
    log.write_text(log.read_text() + "garbage\n")
    code, _, err = run(capsys, "protocol", "validate", "--dir", str(locked))
    assert code == 1
    assert "cannot read the audit log" in err
    log.unlink()
    code, _, err = run(capsys, "protocol", "validate", "--dir", str(locked))
    assert "audit.jsonl is missing" in err


def test_missing_manifest_is_rebuilt_on_lock(
    filled: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (filled / "manifest.json").unlink()
    assert run(capsys, "protocol", "lock", "--dir", str(filled))[0] == 0
    assert load_manifest(filled / "manifest.json").protocol_version == 1


# --- export ----------------------------------------------------------------------------------


def test_export_to_stdout_and_file(locked: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "protocol", "export", "--dir", str(locked))
    assert code == 0
    assert out.startswith("# PROSPERO registration draft")
    assert actions(locked)[-1] == "protocol.lock"  # stdout export is not logged
    target = locked / "prospero.md"
    code, out, _ = run(capsys, "protocol", "export", "--dir", str(locked), "-o", str(target))
    assert code == 0
    assert target.read_text().startswith("# PROSPERO registration draft")
    assert actions(locked)[-1] == "protocol.export"


# --- audit verify ----------------------------------------------------------------------------


def test_audit_verify_ok_and_tampered(locked: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "audit", "verify", "--dir", str(locked))
    assert code == 0
    assert "Audit log OK: 3 events" in out
    head = out.split("head: ")[1].split()[0]
    code, out, _ = run(capsys, "audit", "verify", "--dir", str(locked), "--expect-head", head)
    assert code == 0
    assert "Record the head hash" not in out

    log = locked / "audit.jsonl"
    content = log.read_text().splitlines(keepends=True)
    log.write_text("".join(content[:-1]))
    code, _, err = run(capsys, "audit", "verify", "--dir", str(locked), "--expect-head", head)
    assert code == 1
    assert "removed from the end" in err

    log.write_text("".join(content).replace('"tester"', '"mallory"', 1))
    code, _, err = run(capsys, "audit", "verify", "--dir", str(locked))
    assert code == 1
    assert "FAILED verification" in err


def test_audit_verify_prints_warnings(review: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log = review / "audit.jsonl"
    first, second = log.read_text().splitlines()
    # Rebuild a chain whose second timestamp goes backwards.
    from open_sysrev.audit import AuditEvent

    e0 = AuditEvent.model_validate_json(first)
    e1 = AuditEvent.model_validate_json(second)
    e1 = e1.model_copy(update={"timestamp": "2000-01-01T00:00:00.000000Z"})
    e1 = e1.model_copy(update={"hash": e1.compute_hash()})
    log.write_text(e0.to_line() + "\n" + e1.to_line() + "\n")
    code, out, _ = run(capsys, "audit", "verify", "--dir", str(review))
    assert code == 0
    assert "warning: line 2: timestamp is earlier" in out


# --- argument handling -----------------------------------------------------------------------


def test_actor_validation(review: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(["protocol", "lock", "--dir", str(review), "--actor", "ai:claude"])
    assert info.value.code == 2
    assert "reserved" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["protocol", "lock", "--dir", str(review), "--actor", "two words"])


def test_default_actor_falls_back_to_login(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SYSREV_ACTOR")
    monkeypatch.setattr("getpass.getuser", lambda: "loginname")
    assert run(capsys, "init", str(tmp_path / "r"))[0] == 0
    assert next(AuditLog(tmp_path / "r" / "audit.jsonl").events()).actor == "loginname"


def test_subcommand_required(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(["protocol"])
    assert info.value.code == 2


def test_manifest_helpers() -> None:
    versions = dependency_versions()
    assert versions["litellm"] in {"not installed"} or versions["litellm"][0].isdigit()
    assert "pytest" not in versions  # dev extras are not recorded
    manifest = build_manifest(seeds={"global": 1})
    assert manifest.content_hash() == manifest.model_copy().content_hash()
