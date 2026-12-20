"""Load and save protocols as YAML, with readable error messages."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from open_sysrev.protocol.schema import Protocol

_PATTERN_HELP = {
    r"^[A-Za-z][A-Za-z0-9_.-]{0,31}$": (
        "ids must start with a letter and use only letters, digits, '_', '.' or '-' "
        "(at most 32 characters)"
    ),
    r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$": "ORCID must look like 0000-0002-1825-0097",
}


class ProtocolError(Exception):
    """A protocol could not be loaded, validated or changed. ``problems`` lists why."""

    def __init__(self, message: str, problems: list[str] | None = None) -> None:
        super().__init__(message)
        self.problems = problems or []

    def __str__(self) -> str:
        base = super().__str__()
        if not self.problems:
            return base
        return base + "\n" + "\n".join(f"  - {p}" for p in self.problems)


def format_validation_error(error: ValidationError) -> list[str]:
    """Turn a pydantic error into one plain-language line per problem.

    Example: ``outcomes[0].kind: Input should be 'primary' or 'secondary' (got 'main')``.
    """
    lines: list[str] = []
    for item in error.errors():
        location = _format_location(item.get("loc", ()))
        message = str(item.get("msg", "invalid value"))
        message = message.removeprefix("Value error, ")
        kind = item.get("type", "")
        if kind == "extra_forbidden":
            message = "unknown field (check the spelling; see the protocol template)"
        elif kind == "missing":
            message = "required field is missing"
        elif kind == "string_pattern_mismatch":
            message = _PATTERN_HELP.get(str(item.get("ctx", {}).get("pattern", "")), message)
        text = f"{location}: {message}" if location else message
        if kind not in ("missing", "extra_forbidden", "value_error") and "input" in item:
            shown = repr(item["input"])
            if len(shown) <= 60:
                text += f" (got {shown})"
        lines.append(text)
    return lines


def _format_location(loc: tuple[Any, ...] | list[Any]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}" if out else str(part)
    return out


def parse_protocol(data: Any, source: str = "protocol") -> Protocol:
    """Validate already-parsed YAML/JSON data."""
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ProtocolError(f"{source}: the top level must be a mapping of field names")
    try:
        return Protocol.model_validate(data)
    except ValidationError as exc:
        raise ProtocolError(
            f"{source} is not a valid protocol", format_validation_error(exc)
        ) from exc


def load_protocol(path: Path | str) -> Protocol:
    """Read and validate a protocol YAML file (structure only; see ``integrity``)."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ProtocolError(f"{path} not found (run 'sysrev init <dir>' first)") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc)
        raise ProtocolError(f"{path} is not valid YAML{where}: {problem}") from exc
    return parse_protocol(data, source=str(path))


def dump_protocol(protocol: Protocol) -> str:
    """Serialise to YAML in schema field order. Comments in the original are not kept."""
    data = protocol.model_dump(mode="json")
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=88)


def save_protocol(protocol: Protocol, path: Path | str) -> None:
    Path(path).write_text(dump_protocol(protocol), encoding="utf-8")
