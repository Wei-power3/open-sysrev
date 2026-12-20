"""Europe PMC REST API (``/search`` with ``resultType=core`` and cursor paging)."""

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

ENDPOINT = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def parse_europepmc(item: dict[str, Any], key: str) -> Record:
    authors = [
        a.get("fullName") or a.get("collectiveName") or ""
        for a in (item.get("authorList") or {}).get("author", [])
    ]
    if not authors and item.get("authorString"):
        authors = [a.strip() for a in str(item["authorString"]).rstrip(".").split(",")]
    journal = ((item.get("journalInfo") or {}).get("journal") or {}).get("title")
    pub_types = (item.get("pubTypeList") or {}).get("pubType") or []
    return make_record(
        key=key,
        source_db="Europe PMC",
        raw=item,
        source_record_id=f"{item.get('source', '')}:{item.get('id', '')}",
        title=item.get("title"),
        abstract=item.get("abstractText"),
        authors=authors,
        year=item.get("pubYear"),
        journal=journal,
        doi=item.get("doi"),
        pmid=item.get("pmid"),
        pmcid=item.get("pmcid"),
        publication_types=[str(t) for t in pub_types],
    )


class EuropePMCConnector(Connector):
    name = "europepmc"
    database = "Europe PMC"
    interface = "Europe PMC REST API"
    min_interval = 0.2
    page_size = 1000

    def search(
        self,
        query: str,
        parameters: Mapping[str, str],
        *,
        key_prefix: str,
        max_records: int | None = None,
    ) -> SearchResult:
        params = {
            "query": query,
            "format": "json",
            "resultType": "core",
            "pageSize": str(self.page_size),
            **parameters,
        }
        if self.config.contact_email:
            params["email"] = self.config.contact_email
        records: list[Record] = []
        pages: list[bytes] = []
        notes: list[str] = []
        pager = Pager()
        cursor = "*"
        total: int | None = None
        first = True
        while True:
            response = self.client.get(ENDPOINT, dict(params, cursorMark=cursor))
            pages.append(response.body)
            data = response.json()
            if not isinstance(data, dict) or "resultList" not in data:
                raise ConnectorError("Europe PMC response has no 'resultList'")
            if first:
                total = reported_total(data.get("hitCount"))
                first = False
            items = data["resultList"].get("result", [])
            room = None if max_records is None else max_records - len(records)
            page = [
                parse_europepmc(item, self._key(key_prefix, len(records) + i))
                for i, item in enumerate(items[:room] if room is not None else items)
            ]
            fresh = pager.add_page(page)
            records.extend(page)
            next_cursor = data.get("nextCursorMark")
            if (
                not items
                or not fresh
                or not next_cursor
                or next_cursor == cursor  # Europe PMC repeats the cursor on the last page
                or (total is not None and len(records) >= total)
                or (max_records is not None and len(records) >= max_records)
                or pager.token_repeated(str(next_cursor))
            ):
                break
            cursor = str(next_cursor)
        return SearchResult(
            records=records,
            reported_total=total,
            complete=pager.complete(len(records), total, notes),
            request=loggable_params(dict(params, cursorMark="*")),
            endpoint=ENDPOINT,
            raw_pages=pages,
            notes=notes,
        )
