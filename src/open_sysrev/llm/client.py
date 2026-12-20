"""The LLM client: prompt rendering, caching, audit logging and structured output.

Every call, whether answered by the provider or from the cache, writes one ``llm.call``
event to the audit log with the model id, prompt id/version/hash, parameters (secrets
redacted), token counts and the response hash. A provider failure of any kind writes an
``llm.error`` event (exception type, HTTP status if the exception carries one, and the
hash of the message) before it is re-raised; the message itself is never written,
because it can echo request text. Response bodies are stored in the cache, not in the
audit log; a cache entry
is replayed only if the audit log recorded the same response hash for its key, otherwise
an ``llm.cache_rejected`` event is written and the provider is called again. A failed
cache write does not lose the call: it is still logged, with ``cache_error``.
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
from open_sysrev.llm.redact import redact_params
from open_sysrev.llm.types import LLMRequest, LLMResponse, Message, Provider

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
        #: Cache namespace: backend plus endpoint identity, never credentials.
        self.provider_namespace: str = getattr(provider, "cache_namespace", None) or provider.name
        self._recorded: dict[str, str] = {}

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

    def _recorded_response_hash(self, key: str) -> str | None:
        """Response hash the audit log recorded for ``key``, if any (the trusted copy)."""
        if key not in self._recorded:
            self._recorded = {
                e.details["cache_key"]: e.details["response_hash"]
                for e in self.audit.events()
                if e.action == "llm.call"
                and isinstance(e.details.get("cache_key"), str)
                and isinstance(e.details.get("response_hash"), str)
            }
        return self._recorded.get(key)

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
        # Everything written down (key, hashes, audit details, cache) uses the redacted
        # copy; only the provider sees the real parameters.
        recorded = request.model_copy(update={"params": redact_params(merged)})
        key = cache_key(recorded, prompt, inputs, self.provider_namespace)
        actor = ai_actor(request.model)
        inputs_hash = recorded.request_hash()
        details: dict[str, Any] = {
            "provider": self.provider.name,
            "provider_namespace": self.provider_namespace,
            "model": request.model,
            "prompt_id": prompt.id,
            "prompt_version": prompt.version,
            "prompt_hash": prompt.hash,
            "params": recorded.params,
            "template_inputs_hash": hash_value({k: str(v) for k, v in inputs.items()}),
            "cache_key": key,
            **(extra_details or {}),
        }

        response: LLMResponse | None = None
        if self.cache is not None:
            found = self.cache.lookup(key)
            problem = found.problem
            if found.response is not None:
                trusted = self._recorded_response_hash(key)
                if trusted is None:
                    problem = "no llm.call event in the audit log records this entry"
                elif trusted != found.response.response_hash():
                    problem = "response differs from the one recorded in the audit log"
                else:
                    response = found.response
            if problem is not None:
                self.audit.append(
                    actor=actor,
                    stage=stage,
                    action="llm.cache_rejected",
                    inputs_hash=inputs_hash,
                    details={"cache_key": key, "reason": problem},
                )

        hit = response is not None
        extra: dict[str, Any] = {}
        if response is None:
            try:
                response = self.provider.complete(request)
            except Exception as exc:
                self.audit.append(
                    actor=actor,
                    stage=stage,
                    action="llm.error",
                    inputs_hash=inputs_hash,
                    details={**details, **_error_details(exc)},
                )
                raise
            if self.cache is not None:
                try:
                    self.cache.put(
                        key, recorded, response, provider=self.provider_namespace, prompt=prompt
                    )
                except Exception as exc:  # the response is paid for: audit it regardless
                    extra["cache_error"] = _error_details(exc)

        event = self.audit.append(
            actor=actor,
            stage=stage,
            action="llm.call",
            inputs_hash=inputs_hash,
            outputs_hash=response.response_hash(),
            details={
                **details,
                "cache_hit": hit,
                "response_model": response.model,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "finish_reason": response.finish_reason,
                "response_hash": response.response_hash(),
                **extra,
            },
        )
        self._recorded[key] = response.response_hash()
        return LLMResult(response=response, cache_hit=hit, cache_key=key, event=event)


_STATUS_ATTRS = ("status_code", "status", "http_status")


def _error_details(exc: BaseException) -> dict[str, Any]:
    """What is recorded about a failure: never the message text, which can echo the
    request (abstracts, credentials). Its hash lets a team match a log entry to an error
    they kept elsewhere."""
    status: int | None = None
    for candidate in (exc, exc.__cause__):
        for attr in _STATUS_ATTRS:
            value = getattr(candidate, attr, None)
            if isinstance(value, int) and not isinstance(value, bool) and 100 <= value <= 599:
                status = value
                break
        if status is not None:
            break
    cause = exc.__cause__
    return {
        "error_type": type(exc).__name__,
        "error_cause_type": type(cause).__name__ if cause is not None else None,
        "error_status": status,
        "error_message_hash": hash_value(str(exc)),
    }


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
