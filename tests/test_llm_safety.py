"""QC review fixes for the LLM layer: secrets, cache namespacing, cache trust, gaps.

Findings 1-4 of the Phase 1 QC review on PR #2. No network is used.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from open_sysrev.audit import AuditLog
from open_sysrev.llm import (
    FakeProvider,
    LiteLLMProvider,
    LLMClient,
    LLMRequest,
    LLMResponse,
    Prompt,
    PromptRegistry,
    ProviderError,
    ResponseCache,
)
from open_sysrev.llm.redact import REDACTED, redact_params, sanitize_text
from tests.test_llm import GOOD, INPUTS, Decision, _install, _StubLiteLLM, write_prompts

SECRET = "sk-ant-SENTINEL0123456789abcdef"
TOKEN = "tok-SENTINEL-bearer-9876543210"
ABSTRACT = "ABSTRACT-SENTINEL: knee osteoarthritis trial with 412 participants"
SECRET_PARAMS: dict[str, Any] = {
    "max_tokens": 64,
    "api_key": SECRET,
    "extra_headers": {"Authorization": f"Bearer {TOKEN}", "anthropic-beta": "x"},
}


def _all_text(*roots: Path) -> str:
    chunks = []
    for root in roots:
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
        chunks += [p.read_text(encoding="utf-8") for p in files]
    return "\n".join(chunks)


@pytest.fixture
def prompt(tmp_path: Path) -> Prompt:
    return PromptRegistry.from_directories(write_prompts(tmp_path)).get(
        "screening.title_abstract", 1
    )


INPUTS_WITH_ABSTRACT = {**INPUTS, "title": ABSTRACT}


# --- finding 1: secrets and abstract text are not persisted ----------------------------


def test_redact_params_and_sanitize_text() -> None:
    redacted = redact_params(SECRET_PARAMS)
    assert redacted["api_key"] == REDACTED
    assert redacted["extra_headers"]["Authorization"] == REDACTED
    assert redacted["extra_headers"]["anthropic-beta"] == "x"
    assert redacted["max_tokens"] == 64  # token counts are not secrets
    assert redact_params({"thinking": {"budget_tokens": 5}}) == {"thinking": {"budget_tokens": 5}}

    text = sanitize_text(
        f"401 for key {SECRET}; Authorization: Bearer {TOKEN}; api_key=abc123xyz", [TOKEN]
    )
    assert SECRET not in text
    assert TOKEN not in text
    assert "abc123xyz" not in text
    assert len(sanitize_text("x" * 2000)) < 600


def test_success_and_retry_paths_persist_no_secret_or_abstract(
    prompt: Prompt, tmp_path: Path, clock: Any
) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    audit.create()
    cache_dir = tmp_path / "cache"
    provider = FakeProvider(["not json", GOOD])
    client = LLMClient(provider, audit, cache=ResponseCache(cache_dir), model="test/m")
    result = client.complete_structured(
        prompt, INPUTS_WITH_ABSTRACT, Decision, stage="screening", params=SECRET_PARAMS
    )
    assert result.attempts == 2
    # The provider still received the real credentials.
    assert provider.requests[0].params["api_key"] == SECRET
    written = _all_text(audit.path, cache_dir)
    assert SECRET not in written
    assert TOKEN not in written
    assert "ABSTRACT-SENTINEL" not in written  # prompts are not copied into cache or log
    calls = [e for e in audit.events() if e.action == "llm.call"]
    assert calls[0].details["params"]["api_key"] == REDACTED


class _HTTPError(Exception):
    status_code = 429


def test_error_text_is_never_persisted(prompt: Prompt, tmp_path: Path, clock: Any) -> None:
    """An error echoing the request text and a fake key leaves neither on disk."""
    audit = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    audit.create()
    cache_dir = tmp_path / "cache"
    fake_key = "plainkey-NOT-SHAPED-LIKE-A-KEY-42"  # not caught by any secret pattern

    def leaky(request: LLMRequest) -> str:
        echoed = " ".join(m.content for m in request.messages)
        message = f"rejected request {echoed} with key {fake_key}"
        raise ProviderError(message) from _HTTPError(message)

    client = LLMClient(FakeProvider(leaky), audit, cache=ResponseCache(cache_dir), model="m")
    with pytest.raises(ProviderError):
        client.complete(prompt, INPUTS_WITH_ABSTRACT, stage="screening", params=SECRET_PARAMS)
    (event,) = list(audit.events())
    written = _all_text(audit.path, *([cache_dir] if cache_dir.exists() else []))
    assert "ABSTRACT-SENTINEL" not in written
    assert fake_key not in written
    assert SECRET not in written
    assert event.action == "llm.error"
    assert event.details["error_type"] == "ProviderError"
    assert event.details["error_cause_type"] == "_HTTPError"
    assert event.details["error_status"] == 429
    assert "error" not in event.details


def test_litellm_error_text_is_sanitised(monkeypatch: pytest.MonkeyPatch) -> None:
    error = RuntimeError(f"AuthenticationError: invalid x-api-key {SECRET} at https://h")
    _install(monkeypatch, _StubLiteLLM(error=error))
    request = LLMRequest(model="m", messages=(), params={"api_key": SECRET})
    with pytest.raises(ProviderError) as info:
        LiteLLMProvider(api_key=SECRET).complete(request)
    assert SECRET not in str(info.value)


def test_review_folder_ignores_llm_cache(tmp_path: Path, no_actor_env: None) -> None:
    from open_sysrev.review_folder import ReviewFolder

    folder = ReviewFolder.init(tmp_path / "review", actor="tester", seed=1)
    ignore = (folder.root / ".gitignore").read_text(encoding="utf-8")
    assert "llm_cache/" in ignore.splitlines()


# --- finding 2: providers do not share cache entries -----------------------------------


class _OtherFake(FakeProvider):
    name = "other"


def test_providers_do_not_share_cache_entries(prompt: Prompt, tmp_path: Path, clock: Any) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    audit.create()
    cache = ResponseCache(tmp_path / "cache")
    a = LLMClient(FakeProvider(["from A"]), audit, cache=cache, model="m")
    b_provider = _OtherFake(["from B"])
    b = LLMClient(b_provider, audit, cache=cache, model="m")
    ra = a.complete(prompt, INPUTS, stage="screening")
    rb = b.complete(prompt, INPUTS, stage="screening")
    assert ra.cache_key != rb.cache_key
    assert (rb.text, rb.cache_hit, b_provider.calls) == ("from B", False, 1)
    assert rb.event.details["provider_namespace"] == "other"


def test_litellm_endpoints_get_distinct_namespaces(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, _StubLiteLLM())
    plain = LiteLLMProvider(timeout=10)
    one = LiteLLMProvider(api_base="https://one.example", api_key=SECRET)
    two = LiteLLMProvider(api_base="https://two.example", api_key="sk-other-key-0000000")
    same_endpoint = LiteLLMProvider(api_base="https://one.example", api_key="sk-x-000000000")
    assert plain.cache_namespace == "litellm"
    assert one.cache_namespace != two.cache_namespace
    assert one.cache_namespace == same_endpoint.cache_namespace  # credentials excluded
    assert "one.example" not in one.cache_namespace


# --- finding 3: altered cache entries are not trusted ----------------------------------


def _entry(cache: ResponseCache, key: str) -> Path:
    return cache.root / key[:2] / f"{key}.json"


def test_edited_cache_entry_is_rejected(prompt: Prompt, tmp_path: Path, clock: Any) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    audit.create()
    cache = ResponseCache(tmp_path / "cache")
    first = LLMClient(FakeProvider(["original"]), audit, cache=cache, model="m")
    key = first.complete(prompt, INPUTS, stage="screening").cache_key

    # A careful edit: valid JSON, and the stored response hash recomputed to match.
    path = _entry(cache, key)
    data = json.loads(path.read_text(encoding="utf-8"))
    forged = LLMResponse(**{**data["response"], "text": "forged"})
    data["response"] = forged.model_dump(mode="json")
    data["response_hash"] = forged.response_hash()
    path.write_text(json.dumps(data), encoding="utf-8")

    provider = FakeProvider(["fresh"])
    second = LLMClient(provider, audit, cache=cache, model="m")
    result = second.complete(prompt, INPUTS, stage="screening")
    assert (result.text, result.cache_hit, provider.calls) == ("fresh", False, 1)
    rejected = [e for e in audit.events() if e.action == "llm.cache_rejected"]
    assert rejected
    assert "audit log" in rejected[0].details["reason"]
    assert audit.verify().ok


def test_entry_copied_under_another_key_is_rejected(prompt: Prompt, tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path / "cache")
    request = LLMRequest(model="m", messages=())
    cache.put("a" * 64, request, LLMResponse(text="x", model="m"))
    target = _entry(cache, "b" * 64)
    target.parent.mkdir(parents=True)
    target.write_text(_entry(cache, "a" * 64).read_text(encoding="utf-8"), encoding="utf-8")
    found = cache.lookup("b" * 64)
    assert found.response is None
    assert "different key" in (found.problem or "")
    assert cache.get("a" * 64) is not None


def test_unrecorded_cache_entry_is_not_replayed(prompt: Prompt, tmp_path: Path, clock: Any) -> None:
    # An entry the audit log never recorded (e.g. copied in from elsewhere).
    cache = ResponseCache(tmp_path / "cache")
    old_audit = AuditLog(tmp_path / "old.jsonl", clock=clock)
    old_audit.create()
    key = (
        LLMClient(FakeProvider(["planted"]), old_audit, cache=cache, model="m")
        .complete(prompt, INPUTS, stage="screening")
        .cache_key
    )

    audit = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    audit.create()
    provider = FakeProvider(["fresh"])
    result = LLMClient(provider, audit, cache=cache, model="m").complete(
        prompt, INPUTS, stage="screening"
    )
    assert result.cache_key == key
    assert (result.text, result.cache_hit) == ("fresh", False)


# --- finding 4: no gaps in the call record ---------------------------------------------


def test_unexpected_provider_exception_is_logged(
    prompt: Prompt, tmp_path: Path, clock: Any
) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    audit.create()

    def boom(request: LLMRequest) -> str:
        raise KeyError("unexpected")

    with pytest.raises(KeyError):
        LLMClient(FakeProvider(boom), audit, model="m").complete(prompt, INPUTS, stage="screening")
    (event,) = list(audit.events())
    assert (event.action, event.details["error_type"]) == ("llm.error", "KeyError")


class _BrokenCache(ResponseCache):
    def put(self, *args: Any, **kwargs: Any) -> None:
        raise OSError("disk full")


def test_failed_cache_write_still_audits_the_call(
    prompt: Prompt, tmp_path: Path, clock: Any
) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    audit.create()
    client = LLMClient(FakeProvider(["paid for"]), audit, cache=_BrokenCache(tmp_path / "c"))
    result = client.complete(prompt, INPUTS, stage="screening")
    assert result.text == "paid for"
    (event,) = list(audit.events())
    assert event.action == "llm.call"
    assert event.details["cache_error"]["error_type"] == "OSError"
    assert "disk full" not in json.dumps(event.details)
    assert event.outputs_hash == result.response.response_hash()


@pytest.mark.parametrize(
    "field_update",
    [{"model": "other/model"}, {"input_tokens": 1}, {"output_tokens": 999}, {"finish_reason": "x"}],
)
def test_edited_response_metadata_is_rejected(
    prompt: Prompt, tmp_path: Path, clock: Any, field_update: dict[str, Any]
) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl", clock=clock)
    audit.create()
    cache = ResponseCache(tmp_path / "cache")
    key = (
        LLMClient(FakeProvider(["same text"]), audit, cache=cache, model="m")
        .complete(prompt, INPUTS, stage="screening")
        .cache_key
    )
    path = _entry(cache, key)
    data = json.loads(path.read_text(encoding="utf-8"))
    forged = LLMResponse(**{**data["response"], **field_update})  # text unchanged
    data["response"] = forged.model_dump(mode="json")
    data["response_hash"] = forged.response_hash()  # self-consistent forgery
    path.write_text(json.dumps(data), encoding="utf-8")

    provider = FakeProvider(["same text"])
    result = LLMClient(provider, audit, cache=cache, model="m").complete(
        prompt, INPUTS, stage="screening"
    )
    assert not result.cache_hit
    assert provider.calls == 1
    assert [e.action for e in audit.events()].count("llm.cache_rejected") == 1


def test_response_hash_covers_every_field() -> None:
    base = LLMResponse(text="t", model="m", input_tokens=1, output_tokens=2, finish_reason="stop")
    for update in ({"text": "u"}, {"model": "n"}, {"input_tokens": 3}, {"finish_reason": "x"}):
        assert base.model_copy(update=update).response_hash() != base.response_hash()
