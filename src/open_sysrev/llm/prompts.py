"""Versioned prompt registry.

Prompts are plain files laid out as ``<root>/<prompt_id>/v<version>.md``::

    ---
    id: screening.title_abstract
    version: 1
    description: Title/abstract screening against the protocol's eligibility criteria.
    inputs: [criteria, title, abstract]
    system: |
      You are assisting a systematic reviewer ...
    ---
    Criteria:
    ${criteria}

    Title: ${title}
    Abstract: ${abstract}

The front matter is YAML; the body is the user message, with ``${name}`` placeholders
(Python ``string.Template`` syntax, so JSON braces need no escaping; write ``$$`` for a
literal ``$``). Each prompt's identity is ``id``, ``version`` and the SHA-256 of the file.
A published version must never be edited: make a new version instead. ``check_hashes``
compares the registry with hashes recorded earlier (for example in the audit log) to
catch an edited version.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from open_sysrev.audit.hashing import sha256_hex
from open_sysrev.llm.types import Message

_ID_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
_FILE_RE = re.compile(r"^v([1-9][0-9]*)\.md$")


class PromptError(Exception):
    """A prompt file is malformed, missing, or rendered with the wrong inputs."""


@dataclass(frozen=True)
class Prompt:
    id: str
    version: int
    description: str
    inputs: tuple[str, ...]
    template: str
    system: str | None
    hash: str = field(repr=False)
    path: Path | None = None

    @property
    def ref(self) -> str:
        return f"{self.id}@v{self.version}"

    def render(self, inputs: dict[str, Any]) -> tuple[Message, ...]:
        """Fill the template. Inputs must match the declared ``inputs`` exactly."""
        given = set(inputs)
        declared = set(self.inputs)
        if given != declared:
            missing = sorted(declared - given)
            extra = sorted(given - declared)
            parts = []
            if missing:
                parts.append(f"missing {', '.join(missing)}")
            if extra:
                parts.append(f"unexpected {', '.join(extra)}")
            raise PromptError(f"{self.ref}: wrong inputs ({'; '.join(parts)})")
        values = {k: str(v) for k, v in inputs.items()}
        user = string.Template(self.template).substitute(values)
        messages: list[Message] = []
        if self.system:
            messages.append(Message(role="system", content=self.system))
        messages.append(Message(role="user", content=user))
        return tuple(messages)


def parse_prompt(text: str, path: Path | None = None) -> Prompt:
    """Parse one prompt file's text."""
    where = str(path) if path else "prompt"
    normalised = text.replace("\r\n", "\n")
    if not normalised.startswith("---\n"):
        raise PromptError(f"{where}: must start with a '---' YAML front matter block")
    try:
        _, front, body = normalised.split("---\n", 2)
    except ValueError as exc:
        raise PromptError(f"{where}: front matter is not closed with '---'") from exc
    try:
        meta = yaml.safe_load(front) or {}
    except yaml.YAMLError as exc:
        raise PromptError(f"{where}: front matter is not valid YAML: {exc}") from exc
    if not isinstance(meta, dict):
        raise PromptError(f"{where}: front matter must be a mapping")

    unknown = set(meta) - {"id", "version", "description", "inputs", "system"}
    if unknown:
        raise PromptError(f"{where}: unknown front matter key(s) {', '.join(sorted(unknown))}")
    prompt_id = meta.get("id")
    version = meta.get("version")
    if not isinstance(prompt_id, str) or not _ID_RE.match(prompt_id):
        raise PromptError(f"{where}: 'id' must be dotted lowercase words, got {prompt_id!r}")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise PromptError(f"{where}: 'version' must be a positive integer, got {version!r}")
    inputs = meta.get("inputs", [])
    if not isinstance(inputs, list) or not all(isinstance(i, str) for i in inputs):
        raise PromptError(f"{where}: 'inputs' must be a list of names")
    system = meta.get("system")
    if system is not None and not isinstance(system, str):
        raise PromptError(f"{where}: 'system' must be text")

    template = body.strip("\n") + "\n"
    matches = list(string.Template.pattern.finditer(template))
    invalid = [m for m in matches if m.group("invalid") is not None]
    placeholders = {m.group("named") or m.group("braced") for m in matches} - {None}
    if invalid:
        raise PromptError(f"{where}: stray '$' in template (write '$$' for a literal '$')")
    if placeholders != set(inputs):
        raise PromptError(
            f"{where}: placeholders {sorted(placeholders)} do not match "
            f"declared inputs {sorted(inputs)}"
        )
    return Prompt(
        id=prompt_id,
        version=version,
        description=str(meta.get("description") or ""),
        inputs=tuple(inputs),
        template=template,
        system=system.strip() if system else None,
        hash=sha256_hex(normalised),
        path=path,
    )


class PromptRegistry:
    """All prompt versions found under one or more root directories."""

    def __init__(self, prompts: dict[tuple[str, int], Prompt] | None = None) -> None:
        self._prompts: dict[tuple[str, int], Prompt] = dict(prompts or {})

    @classmethod
    def from_directories(cls, *roots: Path | str) -> PromptRegistry:
        registry = cls()
        for root in roots:
            root = Path(root)
            if not root.is_dir():
                raise PromptError(f"prompt directory {root} does not exist")
            for path in sorted(root.glob("*/v*.md")):
                match = _FILE_RE.match(path.name)
                if not match:
                    continue
                prompt = parse_prompt(path.read_text(encoding="utf-8"), path)
                if prompt.id != path.parent.name or prompt.version != int(match.group(1)):
                    raise PromptError(
                        f"{path}: id/version in the file ({prompt.ref}) do not match its "
                        f"location ({path.parent.name}@v{match.group(1)})"
                    )
                registry.add(prompt)
        return registry

    def add(self, prompt: Prompt) -> None:
        key = (prompt.id, prompt.version)
        existing = self._prompts.get(key)
        if existing is not None and existing.hash != prompt.hash:
            raise PromptError(f"{prompt.ref} is defined twice with different content")
        self._prompts[key] = prompt

    def get(self, prompt_id: str, version: int | None = None) -> Prompt:
        """A specific version, or the latest one when ``version`` is None."""
        if version is not None:
            try:
                return self._prompts[(prompt_id, version)]
            except KeyError:
                raise PromptError(f"prompt {prompt_id}@v{version} not found") from None
        versions = [v for (pid, v) in self._prompts if pid == prompt_id]
        if not versions:
            raise PromptError(f"prompt {prompt_id!r} not found")
        return self._prompts[(prompt_id, max(versions))]

    def __iter__(self) -> Any:
        return iter(sorted(self._prompts.values(), key=lambda p: (p.id, p.version)))

    def __len__(self) -> int:
        return len(self._prompts)

    def hashes(self) -> dict[str, str]:
        """``{"id@vN": sha256}`` for every prompt, e.g. to store in a manifest."""
        return {p.ref: p.hash for p in self}

    def check_hashes(self, recorded: dict[str, str]) -> list[str]:
        """Prompts whose content differs from previously recorded hashes."""
        current = self.hashes()
        return [
            f"{ref}: content changed since it was recorded (make a new version instead)"
            for ref, digest in sorted(recorded.items())
            if ref in current and current[ref] != digest
        ]
