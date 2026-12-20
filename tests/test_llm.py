"""LLM layer: prompt registry, cache, audit logging, structured output retries.

Everything runs against FakeProvider or a stub LiteLLM module; no network is used.
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, Field

from open_sysrev.audit import AuditLog, hash_value
from open_sysrev.llm import (
    DEFAULT_MODEL,
    FakeProvider,
    LiteLLMProvider,
    LLMClient,
    LLMRequest,
    Message,
    Prompt,
    PromptError,
    PromptRegistry,
    Provider,
    ProviderError,
    ResponseCache,
    StructuredOutputError,
    cache_key,
    default_model,
    parse_prompt,
)
from tests.conftest import Clock

PROMPT_V1 = """---
id: screening.title_abstract
version: 1
description: Decide eligibility.
inputs: [criteria, title]
system: |
  You assist a systematic reviewer. The reviewer decides.
---
Criteria:
${criteria}

Title: $title (costs $$0)
"""

PROMPT_V2 = PROMPT_V1.replace("version: 1", "version: 2").replace("Title:", "Record title:")


class Decision(BaseModel):
    decision: str = Field(pattern="^(include|exclude|unsure)$")
    criterion_ids: list[str]
    quote: str


GOOD = json.dumps({"decision": "include", "criterion_ids": ["I1"], "quote": "adults"})


def write_prompts(root: Path) -> Path:
    folder = root / "prompts" / "screening.title_abstract"
    folder.mkdir(parents=True)
    (folder / "v1.md").write_text(PROMPT_V1, encoding="utf-8")
    (folder / "v2.md").write_text(PROMPT_V2, encoding="utf-8")
    (folder / "notes.txt").write_text("ignored", encoding="utf-8")
    return root / "prompts"


@pytest.fixture
def registry(tmp_path: Path) -> PromptRegistry:
    return PromptRegistry.from_directories(write_prompts(tmp_path))


@pytest.fixture
def audit(tmp_path: Path, clock: Clock) -> AuditLog:
    log = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    log.create()
    return log


INPUTS = {"criteria": "I1: adults", "title": "Exercise in knee OA"}


# --- prompts -------------------------------------------------------------------------


def test_registry_loads_versions_and_hashes(registry: PromptRegistry) -> None:
    assert len(registry) == 2
    latest = registry.get("screening.title_abstract")
    assert latest.version == 2
    v1 = registry.get("screening.title_abstract", 1)
    assert v1.ref == "screening.title_abstract@v1"
    assert v1.hash != latest.hash
    assert len(v1.hash) == 64
    assert set(registry.hashes()) == {"screening.title_abstract@v1", "screening.title_abstract@v2"}
    assert [p.version for p in registry] == [1, 2]


def test_render_produces_system_and_user_messages(registry: PromptRegistry) -> None:
    messages = registry.get("screening.title_abstract", 1).render(INPUTS)
    assert messages[0] == Message(
        role="system", content="You assist a systematic reviewer. The reviewer decides."
    )
    assert messages[1].role == "user"
    assert "I1: adults" in messages[1].content
    assert "Title: Exercise in knee OA (costs $0)" in messages[1].content


def test_render_requires_exact_inputs(registry: PromptRegistry) -> None:
    prompt = registry.get("screening.title_abstract", 1)
    with pytest.raises(PromptError, match="missing title"):
        prompt.render({"criteria": "x"})
    with pytest.raises(PromptError, match="unexpected extra"):
        prompt.render({**INPUTS, "extra": 1})


def test_hash_ignores_line_endings() -> None:
    assert parse_prompt(PROMPT_V1).hash == parse_prompt(PROMPT_V1.replace("\n", "\r\n")).hash


def test_check_hashes_detects_edited_version(tmp_path: Path) -> None:
    root = write_prompts(tmp_path)
    recorded = PromptRegistry.from_directories(root).hashes()
    path = root / "screening.title_abstract" / "v1.md"
    path.write_text(PROMPT_V1.replace("decides", "always decides"), encoding="utf-8")
    problems = PromptRegistry.from_directories(root).check_hashes(recorded)
    assert problems == [
        "screening.title_abstract@v1: content changed since it was recorded "
        "(make a new version instead)"
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("no front matter", "must start with"),
        ("---\nid: a\n", "not closed"),
        ("---\n[unclosed\n---\nbody\n", "not valid YAML"),
        ("---\n- a\n---\nbody\n", "must be a mapping"),
        ("---\nid: a\nversion: 1\ncolour: red\n---\nx\n", "unknown front matter key"),
        ("---\nid: Bad Id\nversion: 1\n---\nx\n", "'id' must be"),
        ("---\nid: a\nversion: 0\n---\nx\n", "positive integer"),
        ("---\nid: a\nversion: true\n---\nx\n", "positive integer"),
        ("---\nid: a\nversion: 1\ninputs: x\n---\nx\n", "list of names"),
        ("---\nid: a\nversion: 1\nsystem: [1]\n---\nx\n", "'system' must be text"),
        ("---\nid: a\nversion: 1\n---\ncosts $5\n", "stray '\\$'"),
        ("---\nid: a\nversion: 1\ninputs: [x]\n---\n${y}\n", "do not match declared"),
    ],
)
def test_malformed_prompts_are_rejected(text: str, message: str) -> None:
    with pytest.raises(PromptError, match=message):
        parse_prompt(text)


def test_registry_errors(tmp_path: Path) -> None:
    with pytest.raises(PromptError, match="does not exist"):
        PromptRegistry.from_directories(tmp_path / "nope")
    root = tmp_path / "p"
    (root / "other.id").mkdir(parents=True)
    (root / "other.id" / "v1.md").write_text(PROMPT_V1, encoding="utf-8")
    with pytest.raises(PromptError, match="do not match its location"):
        PromptRegistry.from_directories(root)
    registry = PromptRegistry()
    registry.add(parse_prompt(PROMPT_V1))
    registry.add(parse_prompt(PROMPT_V1))  # identical duplicate is fine
    with pytest.raises(PromptError, match="defined twice"):
        registry.add(parse_prompt(PROMPT_V1.replace("decides.", "decides!")))
    with pytest.raises(PromptError, match="@v9 not found"):
        registry.get("screening.title_abstract", 9)
    with pytest.raises(PromptError, match="not found"):
        registry.get("nothing")


# --- client: logging and cache ---------------------------------------------------------


def test_call_is_audited_with_full_provenance(
    registry: PromptRegistry, audit: AuditLog, tmp_path: Path
) -> None:
    provider = FakeProvider(["Looks eligible."])
    client = LLMClient(provider, audit, cache=ResponseCache(tmp_path / "cache"), model="test/m")
    prompt = registry.get("screening.title_abstract", 1)
    result = client.complete(prompt, INPUTS, stage="screening", params={"max_tokens": 50})
    assert result.text == "Looks eligible."
    assert not result.cache_hit

    event = result.event
    assert event.actor == "ai:test/m"
    assert event.stage == "screening"
    assert event.action == "llm.call"
    assert event.outputs_hash == result.response.response_hash()
    assert event.inputs_hash == provider.requests[0].request_hash()
    d = event.details
    assert d["provider"] == "fake"
    assert d["model"] == "test/m"
    assert (d["prompt_id"], d["prompt_version"], d["prompt_hash"]) == (
        "screening.title_abstract",
        1,
        prompt.hash,
    )
    assert d["params"] == {"max_tokens": 50}
    assert d["input_tokens"] > 0
    assert d["output_tokens"] > 0
    assert d["cache_hit"] is False
    assert d["response_hash"] == event.outputs_hash
    assert audit.verify().ok


def test_cache_hit_replays_without_calling_provider(
    registry: PromptRegistry, audit: AuditLog, tmp_path: Path
) -> None:
    cache = ResponseCache(tmp_path / "cache")
    prompt = registry.get("screening.title_abstract", 1)
    first = LLMClient(FakeProvider(["answer A"]), audit, cache=cache, model="test/m")
    a = first.complete(prompt, INPUTS, stage="screening")

    replay_provider = FakeProvider([])  # would raise if called
    second = LLMClient(replay_provider, audit, cache=cache, model="test/m")
    b = second.complete(prompt, INPUTS, stage="screening")
    assert b.cache_hit
    assert b.text == "answer A"
    assert replay_provider.calls == 0
    assert b.cache_key == a.cache_key
    assert b.event.details["cache_hit"] is True
    assert b.event.outputs_hash == a.event.outputs_hash
    assert audit.verify().event_count == 2  # cache hits are logged too


@pytest.mark.parametrize(
    "change",
    ["model", "params", "inputs", "prompt_version"],
)
def test_cache_key_changes_with_each_component(
    registry: PromptRegistry, audit: AuditLog, tmp_path: Path, change: str
) -> None:
    cache = ResponseCache(tmp_path / "cache")
    provider = FakeProvider(lambda r: "reply")
    client = LLMClient(provider, audit, cache=cache, model="test/m")
    prompt = registry.get("screening.title_abstract", 1)
    base = client.complete(prompt, INPUTS, stage="screening")
    kwargs: dict[str, Any] = {}
    inputs = dict(INPUTS)
    if change == "model":
        kwargs["model"] = "test/other"
    elif change == "params":
        kwargs["params"] = {"max_tokens": 10}
    elif change == "inputs":
        inputs["title"] = "Another title"
    else:
        prompt = registry.get("screening.title_abstract", 2)
    other = client.complete(prompt, inputs, stage="screening", **kwargs)
    assert other.cache_key != base.cache_key
    assert not other.cache_hit
    assert provider.calls == 2


def test_cache_key_is_deterministic(registry: PromptRegistry) -> None:
    prompt = registry.get("screening.title_abstract", 1)
    request = LLMRequest(model="m", messages=prompt.render(INPUTS), params={"b": 1, "a": 2})
    same = LLMRequest(model="m", messages=prompt.render(INPUTS), params={"a": 2, "b": 1})
    assert cache_key(request, prompt, INPUTS) == cache_key(same, prompt, INPUTS)
    assert cache_key(request, None, INPUTS) != cache_key(request, prompt, INPUTS)


def test_damaged_cache_entry_is_a_miss(
    registry: PromptRegistry, audit: AuditLog, tmp_path: Path
) -> None:
    cache = ResponseCache(tmp_path / "cache")
    prompt = registry.get("screening.title_abstract", 1)
    client = LLMClient(FakeProvider(["one", "two"]), audit, cache=cache, model="m")
    first = client.complete(prompt, INPUTS, stage="screening")
    assert first.cache_key in cache
    entry = cache.root / first.cache_key[:2] / f"{first.cache_key}.json"
    entry.write_text("{broken", encoding="utf-8")
    second = client.complete(prompt, INPUTS, stage="screening")
    assert not second.cache_hit
    assert second.text == "two"
    assert cache.get(first.cache_key) is not None  # rewritten


def test_without_cache_every_call_hits_provider(registry: PromptRegistry, audit: AuditLog) -> None:
    provider = FakeProvider(["a", "b"])
    client = LLMClient(provider, audit, model="m")
    prompt = registry.get("screening.title_abstract", 1)
    client.complete(prompt, INPUTS, stage="screening")
    client.complete(prompt, INPUTS, stage="screening")
    assert provider.calls == 2


def test_provider_error_is_logged_and_raised(registry: PromptRegistry, audit: AuditLog) -> None:
    client = LLMClient(FakeProvider([]), audit, model="m")
    with pytest.raises(ProviderError):
        client.complete(registry.get("screening.title_abstract"), INPUTS, stage="screening")
    events = list(audit.events())
    assert [e.action for e in events] == ["llm.error"]
    assert events[0].details["error_type"] == "ProviderError"
    assert events[0].details["error_message_hash"] == hash_value(
        "FakeProvider has no scripted replies left"
    )


def test_default_model_and_params(
    registry: PromptRegistry, audit: AuditLog, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SYSREV_LLM_MODEL", raising=False)
    assert default_model() == DEFAULT_MODEL == "anthropic/claude-opus-5-5"
    provider = FakeProvider(["x"])
    LLMClient(provider, audit).complete(
        registry.get("screening.title_abstract"), INPUTS, stage="screening"
    )
    request = provider.requests[0]
    assert request.model == DEFAULT_MODEL
    assert request.params == {"max_tokens": 16000}
    assert "temperature" not in request.params
    monkeypatch.setenv("SYSREV_LLM_MODEL", "openai/some-model")
    assert LLMClient(provider, audit).model == "openai/some-model"


def test_fake_provider_is_a_provider() -> None:
    assert isinstance(FakeProvider([]), Provider)


# --- structured output -------------------------------------------------------------------


def test_structured_output_first_try(registry: PromptRegistry, audit: AuditLog) -> None:
    provider = FakeProvider(["```json\n" + GOOD + "\n```"])
    client = LLMClient(provider, audit, model="m")
    result = client.complete_structured(
        registry.get("screening.title_abstract"), INPUTS, Decision, stage="screening"
    )
    assert result.value == Decision(decision="include", criterion_ids=["I1"], quote="adults")
    assert result.attempts == 1
    sent = provider.requests[0].messages[-1].content
    assert "JSON Schema" in sent
    assert '"criterion_ids"' in sent
    event = result.results[0].event
    assert event.details["attempt"] == 1
    assert event.details["output_schema"] == "Decision"


def test_structured_output_retries_with_errors_then_succeeds(
    registry: PromptRegistry, audit: AuditLog
) -> None:
    provider = FakeProvider(["not json at all", '{"decision": "maybe"}', GOOD])
    client = LLMClient(provider, audit, model="m")
    result = client.complete_structured(
        registry.get("screening.title_abstract"),
        INPUTS,
        Decision,
        stage="screening",
        max_retries=2,
    )
    assert result.attempts == 3
    assert result.value.decision == "include"
    # The second request carries the bad reply and the validation errors.
    second = provider.requests[1].messages
    assert second[-2] == Message(role="assistant", content="not json at all")
    assert "does not match the required schema" in second[-1].content
    third = provider.requests[2].messages[-1].content
    assert "decision" in third
    assert "criterion_ids" in third
    actions = [e.action for e in audit.events()]
    assert actions == [
        "llm.call",
        "llm.output_invalid",
        "llm.call",
        "llm.output_invalid",
        "llm.call",
    ]
    assert audit.verify().ok


def test_structured_output_gives_up_after_budget(registry: PromptRegistry, audit: AuditLog) -> None:
    provider = FakeProvider(["{}", "{}"])
    client = LLMClient(provider, audit, model="m")
    with pytest.raises(StructuredOutputError) as info:
        client.complete_structured(
            registry.get("screening.title_abstract"),
            INPUTS,
            Decision,
            stage="screening",
            max_retries=1,
        )
    assert provider.calls == 2
    assert "after 2 attempt(s)" in str(info.value)
    assert any("decision" in e for e in info.value.errors)


def test_structured_output_replay_is_deterministic(
    registry: PromptRegistry, audit: AuditLog, tmp_path: Path
) -> None:
    cache = ResponseCache(tmp_path / "cache")
    prompt = registry.get("screening.title_abstract")
    first = LLMClient(FakeProvider(["{}", GOOD]), audit, cache=cache, model="m")
    a = first.complete_structured(prompt, INPUTS, Decision, stage="screening")
    replay = LLMClient(FakeProvider([]), audit, cache=cache, model="m")
    b = replay.complete_structured(prompt, INPUTS, Decision, stage="screening")
    assert (a.value, a.attempts) == (b.value, b.attempts) == (a.value, 2)
    assert all(r.cache_hit for r in b.results)


def test_structured_retry_budget_is_bounded(registry: PromptRegistry, audit: AuditLog) -> None:
    client = LLMClient(FakeProvider([]), audit, model="m")
    with pytest.raises(ValueError, match="between 0 and 5"):
        client.complete_structured(
            registry.get("screening.title_abstract"),
            INPUTS,
            Decision,
            stage="screening",
            max_retries=6,
        )


# --- LiteLLM backend (stubbed module, no network) ---------------------------------------


class _StubLiteLLM(types.ModuleType):
    def __init__(self, reply: Any = None, error: Exception | None = None) -> None:
        super().__init__("litellm")
        self.reply = reply
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def completion(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.reply


def _install(monkeypatch: pytest.MonkeyPatch, stub: _StubLiteLLM) -> None:
    monkeypatch.setitem(sys.modules, "litellm", stub)


def test_litellm_provider_maps_request_and_response(monkeypatch: pytest.MonkeyPatch) -> None:
    reply = {
        "model": "claude-opus-5-5",
        "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 3},
    }
    stub = _StubLiteLLM(reply)
    _install(monkeypatch, stub)
    provider = LiteLLMProvider(timeout=30)
    request = LLMRequest(
        model="anthropic/claude-opus-5-5",
        messages=(Message(role="user", content="hello"),),
        params={"max_tokens": 5},
    )
    response = provider.complete(request)
    assert stub.calls == [
        {
            "model": "anthropic/claude-opus-5-5",
            "messages": [{"role": "user", "content": "hello"}],
            "max_tokens": 5,
            "timeout": 30,
        }
    ]
    assert (response.text, response.model, response.input_tokens, response.output_tokens) == (
        "hi",
        "claude-opus-5-5",
        12,
        3,
    )
    assert response.finish_reason == "stop"


def test_litellm_provider_handles_object_responses(monkeypatch: pytest.MonkeyPatch) -> None:
    message = types.SimpleNamespace(content=None)
    choice = types.SimpleNamespace(message=message, finish_reason="length")
    reply = types.SimpleNamespace(choices=[choice], usage=None, model=None)
    _install(monkeypatch, _StubLiteLLM(reply))
    request = LLMRequest(model="m", messages=(Message(role="user", content="x"),))
    response = LiteLLMProvider().complete(request)
    assert (response.text, response.model, response.input_tokens) == ("", "m", None)


def test_litellm_provider_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    request = LLMRequest(model="m", messages=(Message(role="user", content="x"),))
    _install(monkeypatch, _StubLiteLLM(error=RuntimeError("rate limited")))
    with pytest.raises(ProviderError, match="RuntimeError: rate limited"):
        LiteLLMProvider().complete(request)
    _install(monkeypatch, _StubLiteLLM({"choices": []}))
    with pytest.raises(ProviderError, match="no choices"):
        LiteLLMProvider().complete(request)


def test_litellm_missing_gives_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "litellm", None)  # makes the import fail
    with pytest.raises(ProviderError, match=r"open-sysrev\[litellm\]"):
        LiteLLMProvider()


def test_prompt_dataclass_is_frozen() -> None:
    prompt: Prompt = parse_prompt(PROMPT_V1)
    with pytest.raises(AttributeError):
        prompt.version = 3  # type: ignore[misc]
