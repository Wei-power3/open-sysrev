"""Locking a protocol and recording amendments.

Rules (see docs/user-guide/protocol-and-audit.md):

* An unlocked protocol can be edited freely.
* ``lock_protocol`` records the content hash; the protocol becomes version 1. It refuses
  to lock a protocol that lacks required items.
* After lock, the content may only change through ``amend_protocol``, which records
  what changed, why, when and by whom, and the hashes before and after.
* ``check_integrity`` reports any content change that has no amendment, and any break in
  the lock/amendment hash chain. Every command that reads a locked protocol calls it,
  so a silent change is always refused.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from open_sysrev.audit.log import utc_now
from open_sysrev.protocol.completeness import check_completeness
from open_sysrev.protocol.io import ProtocolError
from open_sysrev.protocol.schema import Amendment, LockInfo, Protocol


class UnrecordedChangeError(ProtocolError):
    """A locked protocol's content differs from its last recorded version."""


def check_record(protocol: Protocol) -> list[str]:
    """Problems with the lock and amendment record itself (not the content)."""
    if protocol.lock is None:
        return []
    problems: list[str] = []
    previous = protocol.lock.content_hash
    for index, amendment in enumerate(protocol.amendments):
        expected_version = index + 2
        if amendment.version != expected_version:
            problems.append(
                f"amendments[{index}]: version is {amendment.version}, expected {expected_version}"
            )
        if amendment.previous_hash != previous:
            problems.append(
                f"amendments[{index}]: previous_hash does not match the version before it "
                "(the amendment record has been edited)"
            )
        if amendment.when < protocol.lock.locked_at:
            problems.append(f"amendments[{index}]: dated before the protocol was locked")
        previous = amendment.new_hash
    return problems


def check_integrity(protocol: Protocol) -> list[str]:
    """Record problems plus any unrecorded content change. Empty list means consistent."""
    problems = check_record(protocol)
    previous = protocol.expected_hash
    if previous is None:
        return problems
    actual = protocol.content_hash()
    if actual != previous:
        problems.append(
            f"protocol content has changed since version {protocol.version} without a "
            f"recorded amendment (expected hash {previous[:12]}…, found {actual[:12]}…). "
            "Record the change with 'sysrev protocol amend --what ... --why ...', "
            "or revert the edit."
        )
    return problems


def require_integrity(protocol: Protocol) -> None:
    problems = check_integrity(protocol)
    if problems:
        raise UnrecordedChangeError("the locked protocol fails its integrity check", problems)


def lock_protocol(protocol: Protocol, *, by: str, now: datetime | None = None) -> Protocol:
    """Return a locked copy (version 1). Refuses if already locked or incomplete."""
    if protocol.lock is not None:
        raise ProtocolError(
            f"protocol is already locked (version {protocol.version}); "
            "change it with 'sysrev protocol amend'"
        )
    report = check_completeness(protocol)
    if not report.ready_to_lock:
        raise ProtocolError(
            "protocol is missing items required before locking",
            [f"{i.label} ({i.path})" for i in report.missing_required],
        )
    lock = LockInfo(locked_at=now or utc_now(), locked_by=by, content_hash=protocol.content_hash())
    return protocol.model_copy(update={"lock": lock})


def amend_protocol(
    protocol: Protocol,
    *,
    previous_content: dict[str, Any] | None,
    what: str,
    why: str,
    by: str,
    now: datetime | None = None,
) -> Protocol:
    """Record the current content of a locked protocol as a new version.

    ``protocol`` is the edited protocol as loaded from disk. ``previous_content`` is the
    content of the last recorded version (used only to list changed fields); pass
    ``None`` if it is not available.
    """
    if protocol.lock is None:
        raise ProtocolError("protocol is not locked; edit it directly, no amendment needed")
    expected = protocol.expected_hash
    assert expected is not None
    # The record itself must be intact; only the content may differ.
    record_problems = check_record(protocol)
    if record_problems:
        raise UnrecordedChangeError("the amendment record is inconsistent", record_problems)
    new_hash = protocol.content_hash()
    if new_hash == expected:
        raise ProtocolError(
            "protocol content is unchanged since the last version; edit protocol.yaml "
            "first, then record the amendment"
        )
    if not what.strip() or not why.strip():
        raise ProtocolError("an amendment needs both 'what' changed and 'why'")
    report = check_completeness(protocol)
    if not report.ready_to_lock:
        raise ProtocolError(
            "the amended protocol is missing items required for a locked protocol",
            [f"{i.label} ({i.path})" for i in report.missing_required],
        )
    changed = (
        diff_paths(previous_content, protocol.content()) if previous_content is not None else []
    )
    amendment = Amendment(
        version=protocol.version + 1,
        when=now or utc_now(),
        author=by,
        what=what.strip(),
        why=why.strip(),
        changed_fields=changed,
        previous_hash=expected,
        new_hash=new_hash,
    )
    return protocol.model_copy(update={"amendments": [*protocol.amendments, amendment]})


def diff_paths(old: Any, new: Any, prefix: str = "") -> list[str]:
    """Dotted paths of values that differ between two JSON-like structures."""
    if isinstance(old, dict) and isinstance(new, dict):
        paths: list[str] = []
        for key in sorted(set(old) | set(new)):
            child = f"{prefix}.{key}" if prefix else str(key)
            paths.extend(diff_paths(old.get(key), new.get(key), child))
        return paths
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        paths = []
        for index, (a, b) in enumerate(zip(old, new, strict=True)):
            paths.extend(diff_paths(a, b, f"{prefix}[{index}]"))
        return paths
    return [] if old == new else [prefix or "(root)"]
