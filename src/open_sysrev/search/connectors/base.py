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
