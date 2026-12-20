"""Deterministic on-disk response cache.

A cache key is the SHA-256 of the canonical JSON of everything that determines a
response: model id, prompt id/version/hash, template inputs, generation parameters and
the exact messages sent (so validation-retry turns get their own keys). Re-running a
review with the same inputs replays the recorded responses instead of calling the
model again, which makes AI-assisted steps reproducible even though model outputs are
not deterministic. Entries are content-addressed files under ``<root>/<k[:2]>/<k>.json``.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from open_sysrev.audit.hashing import hash_value
from open_sysrev.llm.prompts import Prompt
from open_sysrev.llm.types import LLMRequest, LLMResponse


def cache_key(request: LLMRequest, prompt: Prompt | None, inputs: dict[str, Any]) -> str:
    material = {
        "model": request.model,
        "prompt": None
        if prompt is None
        else {"id": prompt.id, "version": prompt.version, "hash": prompt.hash},
        "inputs": {k: str(v) for k, v in inputs.items()},
        "params": request.params,
        "messages": [m.model_dump() for m in request.messages],
    }
    return hash_value(material)


class ResponseCache:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> LLMResponse | None:
        path = self._path(key)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return LLMResponse.model_validate(data["response"])
        except FileNotFoundError:
            return None
        except (json.JSONDecodeError, KeyError, TypeError, ValidationError):
            # A damaged entry is treated as a miss and overwritten by the next put.
            return None

    def put(self, key: str, request: LLMRequest, response: LLMResponse) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "key": key,
            "request": request.model_dump(mode="json"),
            "response": response.model_dump(mode="json"),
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
