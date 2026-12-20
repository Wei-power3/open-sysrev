"""Canonical serialisation and SHA-256 hashing shared by every subpackage.

Hashes in open-sysrev are always computed over *canonical JSON*: keys sorted, no
insignificant whitespace, UTF-8, non-ASCII characters kept as-is. Two values that are
equal as JSON therefore always hash the same, regardless of how they were formatted on
disk (YAML layout, key order, indentation).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

#: Hash used as ``prev_hash`` of the first event in an audit log.
GENESIS_HASH = "0" * 64


def canonical_json(value: Any) -> bytes:
    """Serialise ``value`` to canonical JSON bytes.

    Raises ``TypeError`` for values JSON cannot represent and ``ValueError`` for NaN or
    infinity, which have no canonical JSON form.
    """
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_hex(data: bytes | str) -> str:
    """Return the hex SHA-256 digest of ``data`` (strings are encoded as UTF-8)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def hash_value(value: Any) -> str:
    """Return the SHA-256 of the canonical JSON form of ``value``."""
    return sha256_hex(canonical_json(value))


def is_sha256_hex(value: str) -> bool:
    """True if ``value`` looks like a lowercase hex SHA-256 digest."""
    return len(value) == 64 and all(c in "0123456789abcdef" for c in value)
