"""A deterministic, offline provider for tests and dry runs. Never calls a network."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from open_sysrev.llm.types import LLMRequest, LLMResponse, ProviderError

Responder = Callable[[LLMRequest], str]


class FakeProvider:
    """Returns scripted replies.

    Pass either a list of reply strings (returned in order; an exhausted list raises
    :class:`ProviderError`) or a function from request to reply text. Every request is
    kept in :attr:`requests` so tests can inspect what would have been sent.
    """

    name = "fake"

    def __init__(self, replies: Iterable[str] | Responder) -> None:
        self._responder: Responder | None = None
        self._replies: list[str] = []
        if callable(replies):
            self._responder = replies
        else:
            self._replies = list(replies)
        self.requests: list[LLMRequest] = []

    @property
    def calls(self) -> int:
        return len(self.requests)

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._responder is not None:
            text = self._responder(request)
        elif self._replies:
            text = self._replies.pop(0)
        else:
            raise ProviderError("FakeProvider has no scripted replies left")
        prompt_chars = sum(len(m.content) for m in request.messages)
        return LLMResponse(
            text=text,
            model=request.model,
            # Rough stand-in counts so token accounting can be tested.
            input_tokens=max(1, prompt_chars // 4),
            output_tokens=max(1, len(text) // 4),
            finish_reason="stop",
        )
