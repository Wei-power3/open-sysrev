"""Keep credentials out of the audit log, the cache and error messages.

Credentials belong in the provider's environment (for Anthropic, ``ANTHROPIC_API_KEY``),
not in generation parameters. If one is passed as a parameter anyway (``api_key``, an
``Authorization`` header, a token), it still reaches the provider, but everything
open-sysrev writes down (audit events, cache entries, hashes, error text) sees
``[REDACTED]`` in its place.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

REDACTED = "[REDACTED]"

#: Parameter names treated as secret, matched case-insensitively anywhere in the name
#: (so ``api_key``, ``x-api-key``, ``aws_secret_access_key`` and ``Authorization`` match).
_SECRET_NAME = re.compile(
    r"(api[_-]?key|apikey|secret|token|password|passwd|authorization|auth|credential"
    r"|bearer|cookie|private[_-]?key|access[_-]?key|session[_-]?key)",
    re.IGNORECASE,
)

#: Credential-shaped substrings scrubbed from free text such as provider error messages.
_SECRET_TEXT = (
    re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_\-]{8,}"),  # sk-..., sk-ant-...
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"),  # Google API keys
    re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{12,}"),  # AWS access key ids
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{8,}"),
    re.compile(
        r"(?i)\b(api[_-]?key|x-api-key|token|secret|password|authorization)"
        r"(\s*[\"']?\s*[:=]\s*[\"']?)([^\s\"',;&}]+)"
    ),
)

#: Token *counts* and budgets are not secrets (``max_tokens``, ``budget_tokens``).
_NOT_SECRET_NAME = re.compile(r"(?i)(tokens$|^(max|min)_|budget)")

MAX_ERROR_CHARS = 500


def is_secret_name(name: str) -> bool:
    return bool(_SECRET_NAME.search(name)) and not _NOT_SECRET_NAME.search(name)


def redact_params(value: Any) -> Any:
    """Return a copy of ``value`` with values under secret-looking keys replaced.

    Recurses into mappings and lists, so headers nested under ``extra_headers`` are
    covered too.
    """
    if isinstance(value, Mapping):
        return {
            k: REDACTED if is_secret_name(str(k)) and v is not None else redact_params(v)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact_params(v) for v in value]
    return value


def secret_values(value: Any) -> list[str]:
    """All string values found under secret-looking keys (to scrub from free text)."""
    found: list[str] = []
    if isinstance(value, Mapping):
        for k, v in value.items():
            if is_secret_name(str(k)) and isinstance(v, str) and v:
                found.append(v)
            else:
                found += secret_values(v)
    elif isinstance(value, list | tuple):
        for v in value:
            found += secret_values(v)
    return found


def sanitize_text(text: str, secrets: Iterable[str] = (), limit: int = MAX_ERROR_CHARS) -> str:
    """Scrub known secret values and credential-shaped substrings, then truncate."""
    for secret in sorted({s for s in secrets if len(s) >= 4}, key=len, reverse=True):
        text = text.replace(secret, REDACTED)
    for pattern in _SECRET_TEXT:
        if pattern.groups >= 3:
            text = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
        else:
            text = pattern.sub(REDACTED, text)
    if len(text) > limit:
        text = text[:limit] + "... [truncated]"
    return text
