"""Protocol schema, YAML I/O, lock and amendment rules, PROSPERO-style export (Phase 1)."""

from importlib.resources import files

from open_sysrev.protocol.completeness import CompletenessReport, check_completeness
from open_sysrev.protocol.export import export_prospero_markdown
from open_sysrev.protocol.io import (
    ProtocolError,
    dump_protocol,
    format_validation_error,
    load_protocol,
    parse_protocol,
    save_protocol,
)
from open_sysrev.protocol.lock import (
    UnrecordedChangeError,
    amend_protocol,
    check_integrity,
    check_record,
    diff_paths,
    lock_protocol,
    require_integrity,
)
from open_sysrev.protocol.schema import SCHEMA_VERSION, Amendment, LockInfo, Protocol


def template_text() -> str:
    """The commented YAML template written by ``sysrev init``."""
    return files("open_sysrev.protocol").joinpath("template.yaml").read_text(encoding="utf-8")


__all__ = [
    "SCHEMA_VERSION",
    "Amendment",
    "CompletenessReport",
    "LockInfo",
    "Protocol",
    "ProtocolError",
    "UnrecordedChangeError",
    "amend_protocol",
    "check_completeness",
    "check_integrity",
    "check_record",
    "diff_paths",
    "dump_protocol",
    "export_prospero_markdown",
    "format_validation_error",
    "load_protocol",
    "lock_protocol",
    "parse_protocol",
    "require_integrity",
    "save_protocol",
    "template_text",
]
