"""Crossref REST API ``/works`` with deep-paging cursors.

Crossref's ``query`` parameter is a relevance-ranked free-text query, not a Boolean
search: it is useful for supplementary searching and citation checks, and the PRISMA-S
report says so. Filters (e.g. ``from-pub-date:2010``) go in the strategy's ``parameters``.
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

ENDPOINT = "https://api.crossref.org/works"


def _first(values: Any) -> str | None:
    if isinstance(values, list) and values:
        return str(values[0])
    return None


def _year(item: dict[str, Any]) -> int | None:
    for field in ("published-print", "published-online", "issued", "created"):
        parts = (item.get(field) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            return int(parts[0][0])
    return None


def parse_crossref(item: dict[str, Any], key: str) -> Record:
    authors = []
    for a in item.get("author") or []:
        if a.get("family"):
            authors.append(f"{a['family']}, {a['given']}" if a.get("given") else a["family"])
        elif a.get("name"):
            authors.append(a["name"])
    abstract = item.get("abstract")  # JATS markup is removed by Record
    return make_record(
        key=key,
        source_db="Crossref",
        raw=item,
        source_record_id=item.get("DOI"),
        title=_first(item.get("title")),
        abstract=abstract,
        authors=authors,
        year=_year(item),
        journal=_first(item.get("container-title")),
        doi=item.get("DOI"),
        publication_types=[item["type"]] if item.get("type") else [],
    )


class CrossrefConnector(Connector):
    name = "crossref"
    database = "Crossref"
    interface = "Crossref REST API"
    min_interval = 0.5
    page_size = 500

    def search(
        self,
        query: str,
        parameters: Mapping[str, str],
        *,
        key_prefix: str,
        max_records: int | None = None,
    ) -> SearchResult:
        params = {"query": query, "rows": str(self.page_size), **parameters}
        if self.config.contact_email:
            params["mailto"] = self.config.contact_email
        records: list[Record] = []
        pages: list[bytes] = []
        notes = ["Crossref 'query' is relevance-ranked free text, not a Boolean search."]
        pager = Pager()  # Crossref may reuse a cursor value, so only repeated ids are checked
        total: int | None = None
        cursor = "*"
        first = True
        while True:
            response = self.client.get(ENDPOINT, dict(params, cursor=cursor))
            pages.append(response.body)
            data = response.json()
            message = data.get("message") if isinstance(data, dict) else None
            if not isinstance(message, dict) or "items" not in message:
                raise ConnectorError("Crossref response has no 'message.items'")
            if first:
                total = reported_total(message.get("total-results"))
                first = False
            items = message["items"]
            room = None if max_records is None else max_records - len(records)
            page = [
                parse_crossref(item, self._key(key_prefix, len(records) + i))
                for i, item in enumerate(items[:room] if room is not None else items)
            ]
            fresh = pager.add_page(page)
            records.extend(page)
            cursor = str(message.get("next-cursor") or "")
            if (
                not items
                or not fresh
                or not cursor
                or (total is not None and len(records) >= total)
                or (max_records is not None and len(records) >= max_records)
            ):
                break
        return SearchResult(
            records=records,
            reported_total=total,
            complete=pager.complete(len(records), total, notes),
            request=loggable_params(dict(params, cursor="*")),
            endpoint=ENDPOINT,
            raw_pages=pages,
            notes=notes,
        )
