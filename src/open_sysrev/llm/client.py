"""The LLM client: prompt rendering, caching, audit logging and structured output.

Every call, whether answered by the provider or from the cache, writes one ``llm.call``
event to the audit log with the model id, prompt id/version/hash, parameters, token
counts and the response hash. Response bodies are stored in the cache (content-addressed),
not in the audit log.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from open_sysrev.audit.hashing import hash_value
from open_sysrev.audit.log import AuditEvent, AuditLog, Stage, ai_actor
from open_sysrev.llm.cache import ResponseCache, cache_key
from open_sysrev.llm.prompts import Prompt
from open_sysrev.llm.types import LLMRequest, LLMResponse, Message, Provider, ProviderError

#: Tested default. LiteLLM ``provider/model`` form; override per call, per client, or with
#: the SYSREV_LLM_MODEL environment variable.
DEFAULT_MODEL = "anthropic/claude-opus-5-5"
MODEL_ENV = "SYSREV_LLM_MODEL"

#: Default generation parameters. No temperature: current Claude models reject sampling
#: parameters, and reproducibility comes from the response cache, not from sampling.
DEFAULT_PARAMS: dict[str, Any] = {"max_tokens": 16000}

MAX_VALIDATION_RETRIES = 5

T = TypeVar("T", bound=BaseModel)


def default_model() -> str:
    return os.environ.get(MODEL_ENV) or DEFAULT_MODEL


class StructuredOutputError(Exception):
    """The model did not return valid structured output within the retry budget."""

    def __init__(self, message: str, errors: list[str]) -> None:
        super().__init__(message)
        self.errors = errors


@dataclass(frozen=True)
class LLMResult:
    response: LLMResponse
    cache_hit: bool
    cache_key: str
    event: AuditEvent

    @property
    def text(self) -> str:
        return self.response.text


@dataclass(frozen=True)
class StructuredResult(Generic[T]):
    value: T
    attempts: int
    results: list[LLMResult] = field(default_factory=list)


class LLMClient:
    def __init__(
        self,
        provider: Provider,
        audit: AuditLog,
        *,
        cache: ResponseCache | None = None,
        model: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> None:
        self.provider = provider
        self.audit = audit
        self.cache = cache
        self.model = model or default_model()
        self.params = dict(DEFAULT_PARAMS if params is None else params)

    # -- plain text -----------------------------------------------------------------

    def complete(
        self,
        prompt: Prompt,
        inputs: dict[str, Any],
        *,
        stage: Stage | str,
        model: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> LLMResult:
        """Render ``prompt`` with ``inputs`` and get a completion."""
        messages = prompt.render(inputs)
        return self._call(prompt, inputs, messages, stage=stage, model=model, params=params)

    # -- structured output ----------------------------------------------------------

    def complete_structured(
        self,
        prompt: Prompt,
        inputs: dict[str, Any],
        output_model: type[T],
        *,
        stage: Stage | str,
        model: str | None = None,
        params: dict[str, Any] | None = None,
        max_retries: int = 2,
    ) -> StructuredResult[T]:
        """Get output that validates against ``output_model``.

        The JSON Schema of ``output_model`` is appended to the prompt. If the reply does
        not validate, the validation errors are sent back and the model gets another try,
        at most ``max_retries`` times. Each attempt is logged; invalid attempts also log
        an ``llm.output_invalid`` event. Raises :class:`StructuredOutputError` when the
        budget is exhausted.
        """
        if not 0 <= max_retries <= MAX_VALIDATION_RETRIES:
            raise ValueError(f"max_retries must be between 0 and {MAX_VALIDATION_RETRIES}")
        schema = output_model.model_json_schema()
        messages = list(prompt.render(inputs))
        last = messages[-1]
        messages[-1] = Message(
            role=last.role, content=last.content + "\n\n" + _schema_instruction(schema)
        )
        results: list[LLMResult] = []
        errors: list[str] = []
        for attempt in range(1, max_retries + 2):
            result = self._call(
                prompt,
                inputs,
                tuple(messages),
                stage=stage,
                model=model,
                params=params,
                extra_details={
                    "attempt": attempt,
                    "output_schema": output_model.__name__,
                    "output_schema_hash": hash_value(schema),
                },
            )
            results.append(result)
            try:
                value = output_model.model_validate_json(_extract_json(result.text))
            except ValidationError as exc:
                problems = _validation_lines(exc)
                errors = problems
                self.audit.append(
                    actor=result.event.actor,
                    stage=stage,
                    action="llm.output_invalid",
                    inputs_hash=result.event.outputs_hash,
                    details={
                        "attempt": attempt,
                        "output_schema": output_model.__name__,
                        "errors": problems[:20],
                        "call_event": result.event.hash,
                    },
                )
                messages += [
                    Message(role="assistant", content=result.text),
                    Message(role="user", content=_retry_instruction(problems)),
                ]
                continue
            return StructuredResult(value=value, attempts=attempt, results=results)
        raise StructuredOutputError(
            f"{prompt.ref}: no valid {output_model.__name__} after {max_retries + 1} attempt(s)",
            errors,
        )

    # -- internals ------------------------------------------------------------------

    def _call(
        self,
        prompt: Prompt,
        inputs: dict[str, Any],
        messages: Sequence[Message],
        *,
        stage: Stage | str,
        model: str | None,
        params: dict[str, Any] | None,
        extra_details: dict[str, Any] | None = None,
    ) -> LLMResult:
        merged = {**self.params, **(params or {})}
        request = LLMRequest(model=model or self.model, messages=tuple(messages), params=merged)
        key = cache_key(request, prompt, inputs)
        actor = ai_actor(request.model)
        details: dict[str, Any] = {
            "provider": self.provider.name,
            "model": request.model,
            "prompt_id": prompt.id,
            "prompt_version": prompt.version,
            "prompt_hash": prompt.hash,
            "params": merged,
            "template_inputs_hash": hash_value({k: str(v) for k, v in inputs.items()}),
            "cache_key": key,
            **(extra_details or {}),
        }

        cached = self.cache.get(key) if self.cache is not None else None
        if cached is not None:
            response, hit = cached, True
        else:
            try:
                response = self.provider.complete(request)
            except ProviderError as exc:
                self.audit.append(
                    actor=actor,
                    stage=stage,
                    action="llm.error",
                    inputs_hash=request.request_hash(),
                    details={**details, "error": str(exc)[:1000]},
                )
                raise
            hit = False
            if self.cache is not None:
                self.cache.put(key, request, response)

        event = self.audit.append(
            actor=actor,
            stage=stage,
            action="llm.call",
            inputs_hash=request.request_hash(),
            outputs_hash=response.response_hash(),
            details={
                **details,
                "cache_hit": hit,
                "response_model": response.model,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "finish_reason": response.finish_reason,
                "response_hash": response.response_hash(),
            },
        )
        return LLMResult(response=response, cache_hit=hit, cache_key=key, event=event)


_FENCE = re.compile(r"^```[a-zA-Z0-9_-]*\s*\n(.*?)\n?```\s*$", re.DOTALL)


def _extract_json(text: str) -> str:
    """Strip a surrounding Markdown code fence, if any."""
    stripped = text.strip()
    match = _FENCE.match(stripped)
    return match.group(1).strip() if match else stripped


def _schema_instruction(schema: dict[str, Any]) -> str:
    return (
        "Reply with a single JSON object and nothing else. It must validate against this "
        "JSON Schema:\n```json\n" + json.dumps(schema, indent=2, sort_keys=True) + "\n```"
    )


def _retry_instruction(problems: list[str]) -> str:
    listed = "\n".join(f"- {p}" for p in problems[:20])
    return (
        "Your reply could not be accepted because it does not match the required schema:\n"
        f"{listed}\n"
        "Reply again with only the corrected JSON object."
    )


def _validation_lines(exc: ValidationError) -> list[str]:
    lines = []
    for item in exc.errors():
        loc = ".".join(str(p) for p in item.get("loc", ())) or "(root)"
        lines.append(f"{loc}: {item.get('msg', 'invalid')}")
    return lines
