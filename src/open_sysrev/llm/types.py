"""Provider-neutral request/response types and the provider interface.

Everything above this interface (prompt registry, cache, audit logging, structured
output) is ours; everything below it is a replaceable backend. See
``docs/adr/0003-llm-adapter.md``.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from open_sysrev.audit.hashing import hash_value

Role = Literal["system", "user", "assistant"]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Role
    content: str


class LLMRequest(BaseModel):
    """One completion request, fully specified (no hidden defaults added later)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str = Field(description="Backend model id, e.g. 'anthropic/claude-opus-5-5'.")
    messages: tuple[Message, ...]
    params: dict[str, Any] = Field(
        default_factory=dict, description="Generation parameters passed to the provider."
    )

    def request_hash(self) -> str:
        return hash_value(self.model_dump(mode="json"))


class LLMResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    model: str = Field(description="Model id reported by the provider (may be more specific).")
    input_tokens: int | None = None
    output_tokens: int | None = None
    finish_reason: str | None = None

    def response_hash(self) -> str:
        """Hash of the whole canonical response: text, model, token counts, finish reason.

        Covering every stored field means a cache entry whose metadata was edited no
        longer matches the hash the audit log recorded for it.
        """
        return hash_value(self.model_dump(mode="json"))


class ProviderError(Exception):
    """The backend failed to produce a response."""


@runtime_checkable
class Provider(Protocol):
    """A backend that turns an :class:`LLMRequest` into an :class:`LLMResponse`."""

    name: str

    def complete(self, request: LLMRequest) -> LLMResponse: ...
