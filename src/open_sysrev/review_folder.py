"""The review folder: where a review's protocol, audit log and manifest live.

::

    my-review/
      protocol.yaml        # the protocol (edit this)
      audit.jsonl          # append-only, hash-chained event log
      manifest.json        # environment, seeds, protocol hash
      protocol_history/    # content snapshot of every locked version (v1.json, v2.json, ...)
      llm_cache/           # recorded LLM responses (used from later phases)

This module ties the ``protocol`` and ``audit`` subpackages together for the CLI. It
records every protocol lock and amendment in the audit log and cross-checks the two, so
that removing a lock or editing the amendment record by hand is detected.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from open_sysrev.audit import (
    AuditError,
    AuditLog,
    RunManifest,
    Stage,
    build_manifest,
    hash_value,
    load_manifest,
    refresh_environment,
    write_manifest,
)
from open_sysrev.audit.log import utc_now
from open_sysrev.llm.client import default_model
from open_sysrev.protocol import (
    Protocol,
    ProtocolError,
    UnrecordedChangeError,
    amend_protocol,
    check_integrity,
    load_protocol,
    lock_protocol,
    parse_protocol,
    save_protocol,
    template_text,
)

PROTOCOL_FILE = "protocol.yaml"
AUDIT_FILE = "audit.jsonl"
MANIFEST_FILE = "manifest.json"
HISTORY_DIR = "protocol_history"
LLM_CACHE_DIR = "llm_cache"

#: Written by ``init`` if the folder has no .gitignore. Cached model responses can quote
#: the records they were given (abstracts, full texts), which may be copyrighted, so the
#: cache is kept out of version control unless the review team decides otherwise.
GITIGNORE_TEXT = (
    "# Cached LLM responses may contain copyrighted text quoted from records.\n"
    "# Do not publish them with the review unless you have checked that you may.\n"
    f"{LLM_CACHE_DIR}/\n"
)


class ReviewFolderError(Exception):
    pass


@dataclass
class ReviewFolder:
    root: Path

    @property
    def protocol_path(self) -> Path:
        return self.root / PROTOCOL_FILE

    @property
    def audit_path(self) -> Path:
        return self.root / AUDIT_FILE

    @property
    def manifest_path(self) -> Path:
        return self.root / MANIFEST_FILE

    @property
    def history_dir(self) -> Path:
        return self.root / HISTORY_DIR

    @property
    def llm_cache_dir(self) -> Path:
        return self.root / LLM_CACHE_DIR

    def audit(self) -> AuditLog:
        return AuditLog(self.audit_path)

    # -- creation ---------------------------------------------------------------------

    @classmethod
    def init(
        cls,
        root: Path | str,
        *,
        actor: str,
        seed: int | None = None,
        title: str | None = None,
        now: datetime | None = None,
    ) -> ReviewFolder:
        folder = cls(Path(root))
        for path in (folder.protocol_path, folder.audit_path, folder.manifest_path):
            if path.exists():
                raise ReviewFolderError(f"{path} already exists; refusing to overwrite it")
        folder.root.mkdir(parents=True, exist_ok=True)

        text = template_text()
        if title:
            text = text.replace("\ntitle: null\n", f"\ntitle: {_yaml_scalar(title)}\n", 1)
        protocol = parse_protocol(yaml.safe_load(text), source="protocol template")
        folder.protocol_path.write_text(text, encoding="utf-8")
        gitignore = folder.root / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text(GITIGNORE_TEXT, encoding="utf-8")

        seeds = {"global": seed if seed is not None else secrets.randbelow(2**31)}
        manifest = build_manifest(seeds=seeds, llm_default_model=default_model(), now=now)
        write_manifest(manifest, folder.manifest_path)

        log = folder.audit()
        log.create()
        log.append(
            actor=actor,
            stage=Stage.REVIEW,
            action="review.init",
            outputs_hash=manifest.content_hash(),
            details={
                "package_version": manifest.package_version,
                "seeds": seeds,
                "seed_source": "user" if seed is not None else "generated",
            },
        )
        log.append(
            actor=actor,
            stage=Stage.PROTOCOL,
            action="protocol.create",
            outputs_hash=protocol.content_hash(),
            details={"version": 0, "from_template": True},
        )
        return folder

    # -- protocol ---------------------------------------------------------------------

    def load_protocol(self) -> Protocol:
        """Load, validate, and refuse a locked protocol that changed without amendment."""
        protocol = load_protocol(self.protocol_path)
        problems = check_integrity(protocol) + self.audit_cross_check(protocol)
        if problems:
            raise UnrecordedChangeError(f"{self.protocol_path} fails its integrity check", problems)
        return protocol

    def audit_cross_check(self, protocol: Protocol) -> list[str]:
        """Compare the protocol's lock/amendment hashes with the audit log's record."""
        if not self.audit_path.exists():
            return [f"{self.audit_path} is missing"]
        recorded: list[str] = []
        try:
            for event in self.audit().events():
                if event.action in ("protocol.lock", "protocol.amend") and event.outputs_hash:
                    recorded.append(event.outputs_hash)
        except AuditError as exc:
            return [f"cannot read the audit log ({exc}); run 'sysrev audit verify'"]
        declared: list[str] = []
        if protocol.lock is not None:
            declared = [protocol.lock.content_hash, *(a.new_hash for a in protocol.amendments)]
        if declared == recorded:
            return []
        if not declared:
            return [
                "the audit log records a lock, but protocol.yaml has none "
                "(was the lock removed by hand?)"
            ]
        if not recorded:
            return ["protocol.yaml has a lock that the audit log does not record"]
        return [
            f"protocol.yaml records {len(declared)} locked version(s) but the audit log "
            f"records {len(recorded)}, or their hashes differ (edited by hand?)"
        ]

    def lock(self, *, actor: str, now: datetime | None = None) -> Protocol:
        protocol = self.load_protocol()
        locked = lock_protocol(protocol, by=actor, now=now)
        assert locked.lock is not None
        self._snapshot(locked)
        save_protocol(locked, self.protocol_path)
        manifest = self._update_manifest(locked, now)
        self.audit().append(
            actor=actor,
            stage=Stage.PROTOCOL,
            action="protocol.lock",
            outputs_hash=locked.lock.content_hash,
            details={"version": 1, "manifest_hash": manifest.content_hash()},
        )
        return locked

    def amend(self, *, what: str, why: str, actor: str, now: datetime | None = None) -> Protocol:
        protocol = load_protocol(self.protocol_path)
        cross = self.audit_cross_check(protocol)
        if cross:
            raise UnrecordedChangeError("cannot amend: audit cross-check failed", cross)
        previous = self._read_snapshot(protocol.version, protocol.expected_hash)
        amended = amend_protocol(
            protocol, previous_content=previous, what=what, why=why, by=actor, now=now
        )
        amendment = amended.amendments[-1]
        self._snapshot(amended)
        save_protocol(amended, self.protocol_path)
        manifest = self._update_manifest(amended, now)
        self.audit().append(
            actor=actor,
            stage=Stage.PROTOCOL,
            action="protocol.amend",
            inputs_hash=amendment.previous_hash,
            outputs_hash=amendment.new_hash,
            details={
                "version": amendment.version,
                "what": amendment.what,
                "why": amendment.why,
                "changed_fields": amendment.changed_fields,
                "manifest_hash": manifest.content_hash(),
            },
        )
        return amended

    # -- internals --------------------------------------------------------------------

    def _snapshot(self, protocol: Protocol) -> None:
        self.history_dir.mkdir(exist_ok=True)
        path = self.history_dir / f"v{protocol.version}.json"
        payload = {
            "version": protocol.version,
            "content_hash": protocol.content_hash(),
            "content": protocol.content(),
        }
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def _read_snapshot(self, version: int, expected_hash: str | None) -> dict[str, Any] | None:
        path = self.history_dir / f"v{version}.json"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None
        content = payload.get("content")
        if not isinstance(content, dict) or hash_value(content) != expected_hash:
            return None  # snapshot missing or altered: amend still works, without a diff
        return content

    def _update_manifest(self, protocol: Protocol, now: datetime | None) -> RunManifest:
        try:
            manifest = load_manifest(self.manifest_path)
        except FileNotFoundError:
            manifest = build_manifest(seeds={}, llm_default_model=default_model(), now=now)
        manifest = refresh_environment(manifest, now=now or utc_now()).model_copy(
            update={"protocol_hash": protocol.content_hash(), "protocol_version": protocol.version}
        )
        write_manifest(manifest, self.manifest_path)
        return manifest


def _yaml_scalar(value: str) -> str:
    return (
        yaml.safe_dump(value, default_flow_style=True, width=10_000).strip().removesuffix("\n...")
    )


__all__ = ["ProtocolError", "ReviewFolder", "ReviewFolderError"]
