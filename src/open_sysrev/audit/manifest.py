"""Run manifest: the software environment and inputs needed to reproduce a review run."""

from __future__ import annotations

import platform
import re
import sys
from datetime import datetime
from importlib import metadata
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from open_sysrev import __version__
from open_sysrev.audit.hashing import canonical_json, sha256_hex
from open_sysrev.audit.log import format_timestamp, utc_now

#: Packages whose versions are recorded even though they are optional.
OPTIONAL_PACKAGES = ("litellm",)

_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


class RunManifest(BaseModel):
    """What a review was run with. Written to ``manifest.json`` in the review folder."""

    model_config = ConfigDict(extra="forbid")

    manifest_version: str = "1"
    created_at: str
    updated_at: str
    package: str = "open-sysrev"
    package_version: str
    python_version: str
    python_implementation: str
    platform: str
    dependencies: dict[str, str] = Field(
        default_factory=dict,
        description="Installed versions of runtime dependencies; 'not installed' if absent.",
    )
    protocol_hash: str | None = Field(
        default=None, description="Content hash of the locked (or latest amended) protocol."
    )
    protocol_version: int | None = None
    seeds: dict[str, int] = Field(default_factory=dict)
    llm_default_model: str | None = None

    def content_hash(self) -> str:
        return sha256_hex(canonical_json(self.model_dump(mode="json")))


def dependency_versions() -> dict[str, str]:
    """Installed versions of open-sysrev's declared runtime dependencies and extras."""
    names: set[str] = set(OPTIONAL_PACKAGES)
    try:
        requirements = metadata.requires("open-sysrev") or []
    except metadata.PackageNotFoundError:  # pragma: no cover - source tree without install
        requirements = []
    for requirement in requirements:
        # Skip development and documentation extras: they do not affect results.
        if "extra ==" in requirement and not any(
            f'extra == "{extra}"' in requirement for extra in ("litellm",)
        ):
            continue
        match = _REQ_NAME.match(requirement)
        if match:
            names.add(match.group(1))
    versions: dict[str, str] = {}
    for name in sorted(names, key=str.lower):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = "not installed"
    return versions


def build_manifest(
    *,
    seeds: dict[str, int],
    protocol_hash: str | None = None,
    protocol_version: int | None = None,
    llm_default_model: str | None = None,
    now: datetime | None = None,
) -> RunManifest:
    stamp = format_timestamp(now or utc_now())
    return RunManifest(
        created_at=stamp,
        updated_at=stamp,
        package_version=__version__,
        python_version=platform.python_version(),
        python_implementation=sys.implementation.name,
        platform=platform.platform(),
        dependencies=dependency_versions(),
        protocol_hash=protocol_hash,
        protocol_version=protocol_version,
        seeds=dict(seeds),
        llm_default_model=llm_default_model,
    )


def refresh_environment(manifest: RunManifest, now: datetime | None = None) -> RunManifest:
    """Return a copy with the current environment and ``updated_at`` (inputs unchanged)."""
    return manifest.model_copy(
        update={
            "updated_at": format_timestamp(now or utc_now()),
            "package_version": __version__,
            "python_version": platform.python_version(),
            "python_implementation": sys.implementation.name,
            "platform": platform.platform(),
            "dependencies": dependency_versions(),
        }
    )


def write_manifest(manifest: RunManifest, path: Path) -> None:
    path.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")


def load_manifest(path: Path) -> RunManifest:
    return RunManifest.model_validate_json(path.read_text(encoding="utf-8"))
