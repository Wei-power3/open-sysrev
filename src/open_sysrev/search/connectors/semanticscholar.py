"""Semantic Scholar Academic Graph API, bulk search (``/paper/search/bulk``).

Bulk search accepts Boolean query syntax and pages with a continuation ``token``. An API
key (``x-api-key`` header) is optional but recommended; without one, requests share a
public rate limit and may be refused with HTTP 429, which the client retries with backoff.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from open_sysrev.search.connectors.base import (
    Connector,
    ConnectorError,
    Pager,
    SearchResult,
    reported_total,
)
from open_sysrev.search.http import loggable_params
from open_sysrev.search.records import Record, make_record

ENDPOINT = "https://api.semanticscholar.org/graph/v1/paper/search/bulk"
FIELDS = "title,abstract,authors,year,venue,journal,externalIds,publicationTypes"


def parse_s2(item: dict[str, Any], key: str) -> Record:
    ext = item.get("externalIds") or {}
    journal = (item.get("journal") or {}).get("name") or item.get("venue")
    return make_record(
        key=key,
        source_db="Semantic Scholar",
        raw=item,
        source_record_id=item.get("paperId"),
        title=item.get("title"),
        abstract=item.get("abstract"),
        authors=[a.get("name") or "" for a in item.get("authors") or []],
        year=item.get("year"),
        journal=journal,
        doi=ext.get("DOI"),
        pmid=ext.get("PubMed"),
        pmcid=ext.get("PubMedCentral"),
        publication_types=[str(t) for t in item.get("publicationTypes") or []],
    )


class SemanticScholarConnector(Connector):
    name = "semanticscholar"
    database = "Semantic Scholar"
    interface = "Semantic Scholar Academic Graph API (bulk search)"
    min_interval = 1.1

    def search(
        self,
        query: str,
        parameters: Mapping[str, str],
        *,
        key_prefix: str,
        max_records: int | None = None,
    ) -> SearchResult:
        params = {"query": query, "fields": FIELDS, **parameters}
        headers = {"x-api-key": self.config.s2_api_key} if self.config.s2_api_key else {}
        records: list[Record] = []
        pages: list[bytes] = []
        notes: list[str] = []
        pager = Pager()
        total: int | None = None
        token: str | None = None
        first = True
        while True:
            request = dict(params, token=token) if token else params
            response = self.client.get(ENDPOINT, request, headers)
            pages.append(response.body)
            data = response.json()
            if not isinstance(data, dict) or "data" not in data:
                raise ConnectorError("Semantic Scholar response has no 'data'")
            if first:
                total = reported_total(data.get("total"))
                first = False
            items = data["data"] or []
            room = None if max_records is None else max_records - len(records)
            page = [
                parse_s2(item, self._key(key_prefix, len(records) + i))
                for i, item in enumerate(items[:room] if room is not None else items)
            ]
            fresh = pager.add_page(page)
            records.extend(page)
            token = data.get("token")
            if (
                not items
                or not fresh
                or not token
                or (max_records is not None and len(records) >= max_records)
                or pager.token_repeated(str(token))
            ):
                break
        complete = pager.complete(len(records), total, notes)
        if total is not None and len(records) != total:
            notes.append("Semantic Scholar reports approximate totals for bulk search.")
        return SearchResult(
            records=records,
            reported_total=total,
            complete=complete,
            request=loggable_params(params),
            endpoint=ENDPOINT,
            raw_pages=pages,
            notes=notes,
        )
