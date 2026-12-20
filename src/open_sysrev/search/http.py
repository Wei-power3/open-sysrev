"""A small, polite HTTP client for the search connectors.

* **Transport** is an interface (``Transport.get``) so tests replay recorded responses and
  never touch the network. :class:`UrllibTransport` is the real one (standard library only).
* **Politeness**: at most one request per ``min_interval`` seconds per client, an
  identifying ``User-Agent``, and retries with exponential backoff on HTTP 429 and 5xx and
  on network errors, honouring a numeric ``Retry-After`` header.
* **Secrets**: :meth:`PoliteClient.loggable_params` returns the request parameters with
  API keys and e-mail addresses removed; only that form is ever written to the audit log.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

from open_sysrev import __version__
from open_sysrev.llm.redact import REDACTED, is_secret_name

PROJECT_URL = "https://github.com/Wei-power3/open-sysrev"

#: Request parameter names that carry personal contact details (not secrets, but not for
#: the audit log either).
CONTACT_PARAMS = frozenset({"email", "mailto"})


class SearchHTTPError(Exception):
    """A request failed after all retries, or returned an unusable response."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SearchHTTPError(f"response is not valid JSON: {exc}", self.status) from exc


class Transport(Protocol):
    def get(
        self, url: str, params: Mapping[str, str], headers: Mapping[str, str], timeout: float
    ) -> HttpResponse: ...


class UrllibTransport:
    """Real network transport. Returns error responses instead of raising for HTTP codes."""

    def get(
        self, url: str, params: Mapping[str, str], headers: Mapping[str, str], timeout: float
    ) -> HttpResponse:  # pragma: no cover - network
        full = url + ("?" + urllib.parse.urlencode(params) if params else "")
        request = urllib.request.Request(full, headers=dict(headers), method="GET")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return HttpResponse(response.status, response.read(), dict(response.headers))
        except urllib.error.HTTPError as exc:
            return HttpResponse(exc.code, exc.read() or b"", dict(exc.headers or {}))


def user_agent(contact_email: str | None = None) -> str:
    agent = f"open-sysrev/{__version__} (+{PROJECT_URL}"
    if contact_email:
        agent += f"; mailto:{contact_email}"
    return agent + ")"


def loggable_params(params: Mapping[str, str]) -> dict[str, str]:
    """Parameters safe to record: secrets and contact e-mails replaced by ``[REDACTED]``."""
    return {
        k: (REDACTED if is_secret_name(k) or k.lower() in CONTACT_PARAMS else v)
        for k, v in sorted(params.items())
    }


RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

#: Longest Retry-After the client waits for by default (seconds). A longer request stops
#: the search with a message instead of retrying early.
MAX_RETRY_AFTER = 600.0


class PoliteClient:
    """Rate-limited, retrying GET client used by every connector."""

    def __init__(
        self,
        transport: Transport,
        *,
        min_interval: float,
        contact_email: str | None = None,
        max_retries: int = 4,
        backoff: float = 2.0,
        timeout: float = 60.0,
        max_retry_after: float = MAX_RETRY_AFTER,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        wallclock: Callable[[], float] = time.time,
    ) -> None:
        if min_interval < 0 or max_retries < 0:
            raise ValueError("min_interval and max_retries must not be negative")
        self.transport = transport
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.backoff = backoff
        self.timeout = timeout
        self.max_retry_after = max_retry_after
        self._wallclock = wallclock
        self._sleep = sleep
        self._monotonic = monotonic
        self._last: float | None = None
        self.headers = {"User-Agent": user_agent(contact_email), "Accept": "*/*"}
        self.request_count = 0

    def _wait_turn(self) -> None:
        if self._last is not None:
            gap = self.min_interval - (self._monotonic() - self._last)
            if gap > 0:
                self._sleep(gap)
        self._last = self._monotonic()

    def get(
        self, url: str, params: Mapping[str, str], headers: Mapping[str, str] | None = None
    ) -> HttpResponse:
        merged = {**self.headers, **(headers or {})}
        attempt = 0
        while True:
            self._wait_turn()
            self.request_count += 1
            try:
                response = self.transport.get(url, params, merged, self.timeout)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt >= self.max_retries:
                    raise SearchHTTPError(
                        f"network error after {attempt + 1} attempt(s): {type(exc).__name__}"
                    ) from exc
                self._sleep(self.backoff * 2**attempt)
                attempt += 1
                continue
            if response.status == 200:
                return response
            if response.status in RETRY_STATUSES and attempt < self.max_retries:
                wait = retry_after(response, self._wallclock())
                if wait is not None and wait > self.max_retry_after:
                    raise SearchHTTPError(
                        f"HTTP {response.status} from {url}: the server asks to wait "
                        f"{wait:.0f} s before retrying, longer than the {self.max_retry_after:.0f} "
                        "s limit; run the search again later",
                        response.status,
                    )
                self._sleep(wait if wait is not None else self.backoff * 2**attempt)
                attempt += 1
                continue
            raise SearchHTTPError(
                f"HTTP {response.status} from {url} after {attempt + 1} attempt(s)",
                response.status,
            )


def retry_after(response: HttpResponse, now: float) -> float | None:
    """Seconds to wait from a Retry-After header: delay-seconds or an HTTP-date (RFC 9110)."""
    for name, value in response.headers.items():
        if name.lower() != "retry-after":
            continue
        value = value.strip()
        if value.isdigit():
            return float(value)
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        return max(0.0, when.timestamp() - now)
    return None
