"""Offline stand-ins for the network in search tests."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from open_sysrev.search.config import SearchConfig
from open_sysrev.search.connectors import Connector
from open_sysrev.search.http import HttpResponse, Transport

FIXTURES = Path(__file__).parent / "fixtures" / "search"

Handler = Callable[[str, dict[str, str]], HttpResponse]


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def ok(body: bytes | str) -> HttpResponse:
    return HttpResponse(200, body.encode("utf-8") if isinstance(body, str) else body)


class FakeTransport:
    """Answers each GET with ``handler(url, params)`` and records every call."""

    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.calls: list[tuple[str, dict[str, str], dict[str, str]]] = []

    def get(
        self, url: str, params: Mapping[str, str], headers: Mapping[str, str], timeout: float
    ) -> HttpResponse:
        self.calls.append((url, dict(params), dict(headers)))
        return self.handler(url, dict(params))


def no_sleep_factory(cls: type[Connector], transport: Transport, config: SearchConfig) -> Connector:
    return cls(transport, config, sleep=lambda _: None, monotonic=lambda: 0.0)


def fixture_handler(url: str, params: dict[str, str]) -> HttpResponse:
    """Route each API to its fixture file (single page per source)."""
    if "esearch.fcgi" in url:
        return ok(fixture("pubmed_esearch.json"))
    if "efetch.fcgi" in url:
        return ok(fixture("pubmed_efetch.xml"))
    if "europepmc" in url:
        name = "europepmc.json" if params.get("cursorMark") == "*" else "europepmc_last.json"
        return ok(fixture(name))
    if "openalex" in url:
        return ok(fixture("openalex.json"))
    if "semanticscholar" in url:
        return ok(fixture("semanticscholar.json"))
    if "crossref" in url:
        return ok(fixture("crossref.json"))
    if "clinicaltrials" in url:
        return ok(fixture("clinicaltrials.json"))
    return HttpResponse(404, b"not found")
