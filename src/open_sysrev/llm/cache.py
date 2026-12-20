"""Deterministic on-disk response cache.

A cache key is the SHA-256 of the canonical JSON of everything that determines a
response: the provider namespace (backend and endpoint, never credentials), model id,
prompt id/version/hash, template inputs, generation parameters (with secrets redacted)
and the exact messages sent (so validation-retry turns get their own keys). Re-running a
review with the same inputs replays the recorded responses instead of calling the model
again, which makes AI-assisted steps reproducible even though model outputs are not
deterministic. Entries are files under ``<root>/<k[:2]>/<k>.json``.

An entry stores the response and the minimum needed to check it: its key, provider,
model, prompt reference, the hash of the (redacted) request and the hash of the response
text. It does not store the messages, so prompt text such as abstracts is not copied
into the cache. The response text itself is stored, and model output can quote its
input, so treat ``llm_cache/`` as possibly holding copyrighted text: it is git-ignored
by default and should not be published with a review.

A cache entry is only a convenience copy. :class:`~open_sysrev.llm.client.LLMClient`
replays it only if the audit log recorded the same response hash for the same key.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from open_sysrev.audit.hashing import hash_value
from open_sysrev.llm.prompts import Prompt
from open_sysrev.llm.types import LLMRequest, LLMResponse

ENTRY_FORMAT = 2


def cache_key(
    request: LLMRequest,
    prompt: Prompt | None,
    inputs: dict[str, Any],
    provider: str = "",
) -> str:
    """Key for ``request``. Pass the request with secrets already redacted."""
    material = {
        "provider": provider,
        "model": request.model,
        "prompt": None
        if prompt is None
        else {"id": prompt.id, "version": prompt.version, "hash": prompt.hash},
        "inputs": {k: str(v) for k, v in inputs.items()},
        "params": request.params,
        "messages": [m.model_dump() for m in request.messages],
    }
    return hash_value(material)


@dataclass(frozen=True)
class CacheLookup:
    """Result of :meth:`ResponseCache.lookup`: a response, or why there is none."""

    response: LLMResponse | None
    problem: str | None = None  # set when an entry exists but cannot be used


class ResponseCache:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def lookup(self, key: str) -> CacheLookup:
        """Read the entry for ``key`` and check that it belongs to that key."""
        path = self._path(key)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return CacheLookup(None)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            return CacheLookup(None, f"unreadable entry ({type(exc).__name__})")
        if not isinstance(data, dict):
            return CacheLookup(None, "entry is not a JSON object")
        if data.get("key") != key:
            return CacheLookup(None, "entry was stored under a different key")
        try:
            response = LLMResponse.model_validate(data["response"])
        except (KeyError, TypeError, ValidationError):
            return CacheLookup(None, "entry has no valid response")
        if data.get("response_hash") != response.response_hash():
            return CacheLookup(None, "response does not match the hash stored with it")
        return CacheLookup(response)

    def get(self, key: str) -> LLMResponse | None:
        """The stored response for ``key``, or ``None`` if missing or inconsistent."""
        return self.lookup(key).response

    def put(
        self,
        key: str,
        request: LLMRequest,
        response: LLMResponse,
        *,
        provider: str = "",
        prompt: Prompt | None = None,
    ) -> None:
        """Store ``response``. Pass ``request`` with secrets already redacted."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "format": ENTRY_FORMAT,
            "key": key,
            "provider": provider,
            "model": request.model,
            "prompt": None if prompt is None else prompt.ref,
            "request_hash": request.request_hash(),
            "response": response.model_dump(mode="json"),
            "response_hash": response.response_hash(),
        }
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(entry, fh, ensure_ascii=False, indent=1, sort_keys=True)
            os.replace(tmp, path)  # atomic: readers never see a half-written entry
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def __contains__(self, key: str) -> bool:
        return self._path(key).exists()
