"""LiteLLM backend (optional: ``pip install 'open-sysrev[litellm]'``).

LiteLLM translates one OpenAI-style call into many providers' APIs. It is imported lazily
so open-sysrev installs and its tests run without it. Model ids use LiteLLM's
``provider/model`` form, e.g. ``anthropic/claude-opus-5-5``. Credentials come from the
provider's usual environment variables (for Anthropic, ``ANTHROPIC_API_KEY``); open-sysrev
never stores them.
"""

from __future__ import annotations

import importlib
from typing import Any

from open_sysrev.audit.hashing import hash_value
from open_sysrev.llm.redact import sanitize_text, secret_values
from open_sysrev.llm.types import LLMRequest, LLMResponse, ProviderError

#: Settings that change *which* backend answers. They go into the cache namespace (as a
#: hash, so endpoint URLs are not written out); transport settings such as ``timeout``
#: do not.
_IDENTITY_KWARGS = (
    "api_base",
    "base_url",
    "api_version",
    "custom_llm_provider",
    "deployment_id",
    "organization",
    "region_name",
    "aws_region_name",
    "vertex_project",
    "vertex_location",
)


class LiteLLMProvider:
    name = "litellm"

    def __init__(self, **completion_kwargs: Any) -> None:
        """``completion_kwargs`` are passed to every ``litellm.completion`` call
        (e.g. ``api_base``, ``timeout``). Endpoint settings (``api_base`` and similar)
        are part of the cache namespace, so two endpoints never share cache entries;
        credentials are not, and are scrubbed from error messages."""
        try:
            self._litellm: Any = importlib.import_module("litellm")
        except ImportError as exc:
            raise ProviderError(
                "LiteLLM is not installed. Install it with: pip install 'open-sysrev[litellm]'"
            ) from exc
        self._kwargs = completion_kwargs
        identity = {
            k: str(completion_kwargs[k]) for k in _IDENTITY_KWARGS if k in completion_kwargs
        }
        self.cache_namespace = f"litellm:{hash_value(identity)[:16]}" if identity else "litellm"

    def complete(self, request: LLMRequest) -> LLMResponse:
        try:
            raw = self._litellm.completion(
                model=request.model,
                messages=[m.model_dump() for m in request.messages],
                **request.params,
                **self._kwargs,
            )
        except Exception as exc:  # LiteLLM raises many provider-specific types
            secrets = secret_values(request.params) + secret_values(self._kwargs)
            message = sanitize_text(f"{type(exc).__name__}: {exc}", secrets)
            raise ProviderError(message) from exc
        return _to_response(raw, request.model)


def _get(obj: Any, key: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _to_response(raw: Any, requested_model: str) -> LLMResponse:
    choices = _get(raw, "choices") or []
    if not choices:
        raise ProviderError("provider returned no choices")
    choice = choices[0]
    message = _get(choice, "message")
    text = _get(message, "content") if message is not None else None
    usage = _get(raw, "usage")
    return LLMResponse(
        text=text or "",
        model=_get(raw, "model") or requested_model,
        input_tokens=_get(usage, "prompt_tokens") if usage is not None else None,
        output_tokens=_get(usage, "completion_tokens") if usage is not None else None,
        finish_reason=_get(choice, "finish_reason"),
    )
