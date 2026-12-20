"""The connector interface shared by every database with a public API."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from open_sysrev.search.config import SearchConfig
from open_sysrev.search.http import PoliteClient, Transport
from open_sysrev.search.records import Record


class ConnectorError(Exception):
    """The search could not be run or its results could not be read."""


@dataclass
class SearchResult:
    """What a connector returns for one search.

    ``reported_total`` is the hit count the source reported; ``records`` is what was
    actually retrieved. ``complete`` is false when the two differ (a cap was reached or
    the source cannot page that far), and the search log says so.
    """

    records: list[Record]
    reported_total: int | None
    complete: bool
    request: dict[str, str]  # parameters of the first request, secrets removed
    endpoint: str
    raw_pages: list[bytes] = field(default_factory=list)
    query_translation: str | None = None  # e.g. PubMed's QueryTranslation
    notes: list[str] = field(default_factory=list)


class Pager:
    """Guards one paged retrieval.

    Equal counts alone do not prove completeness: if a source repeats a page or records
    shift while results change, duplicates can stand in for missing records. The pager
    records every source id and continuation token, stops on a repeated token or on a page
    that holds nothing new, and reports why a run cannot be called complete.
    """

    def __init__(self) -> None:
        self.tokens: set[str] = set()
        self.ids: set[str] = set()
        self.duplicates = 0
        self.stopped: str | None = None

    def token_repeated(self, token: str) -> bool:
        if token in self.tokens:
            self.stopped = (
                f"the source returned continuation token {token[:40]!r} twice; paging stopped"
            )
            return True
        self.tokens.add(token)
        return False

    def add_page(self, records: list[Record]) -> bool:
        """Count repeated source ids; return False when the page held nothing new."""
        new = 0
        for record in records:
            rid = record.source_record_id
            if rid is not None and rid in self.ids:
                self.duplicates += 1
                continue
            if rid is not None:
                self.ids.add(rid)
            new += 1
        if records and not new:
            self.stopped = "a page held only records already retrieved; paging stopped"
            return False
        return True

    def complete(self, retrieved: int, total: int | None, notes: list[str]) -> bool:
        if self.stopped:
            notes.append(self.stopped)
        if self.duplicates:
            notes.append(
                f"{self.duplicates} record(s) were returned more than once across pages (the "
                "result set may have changed while paging), so some records may be missing"
            )
        if total is None:
            notes.append("the source did not report a total; completeness is unknown")
        return (
            self.stopped is None
            and not self.duplicates
            and total is not None
            and retrieved == total
        )


def reported_total(value: object) -> int | None:
    """A hit count from a response; a missing or unreadable count is unknown, never zero."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(str(value))
    except ValueError:
        return None


class Connector(ABC):
    #: Command-line id, e.g. ``pubmed``.
    name: str
    #: Database or register searched, as it should appear in the PRISMA-S report.
    database: str
    #: Interface/platform used, PRISMA-S item 1.
    interface: str
    #: Bump when parsing or request construction changes, so old runs stay explainable.
    version: str = "1"
    #: Seconds between requests (conservative default; see docs/user-guide/search.md).
    min_interval: float = 1.0
    #: Records per page.
    page_size: int = 100

    def __init__(
        self,
        transport: Transport,
        config: SearchConfig,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.client = PoliteClient(
            transport,
            min_interval=self.interval(),
            contact_email=config.contact_email,
            sleep=sleep,
            monotonic=monotonic,
        )

    def interval(self) -> float:
        return self.min_interval

    @abstractmethod
    def search(
        self,
        query: str,
        parameters: Mapping[str, str],
        *,
        key_prefix: str,
        max_records: int | None = None,
    ) -> SearchResult:
        """Run ``query`` exactly as given; ``parameters`` are extra API parameters."""

    @staticmethod
    def _key(prefix: str, index: int) -> str:
        return f"{prefix}/{index}"
