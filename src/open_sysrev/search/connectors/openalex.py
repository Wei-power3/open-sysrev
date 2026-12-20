"""OpenAlex ``/works`` API with cursor paging.

The protocol's query string is sent as the ``search`` parameter. OpenAlex filters (for
example ``filter: publication_year:>2010,type:article``) go in the strategy's
``parameters`` and are logged with the query. Abstracts come as an inverted index and are
rebuilt word by word.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from open_sysrev.search.connectors.base import Connector, ConnectorError, SearchResult
from open_sysrev.search.http import loggable_params
from open_sysrev.search.records import Record, make_record

ENDPOINT = "https://api.openalex.org/works"


def rebuild_abstract(index: dict[str, list[int]] | None) -> str | None:
    if not index:
        return None
    positions: dict[int, str] = {}
    for word, places in index.items():
        for place in places:
            positions[place] = word
    return " ".join(positions[i] for i in sorted(positions)) or None


def _strip_url(value: str | None, prefix: str) -> str | None:
    if not value:
        return None
    return value.rsplit("/", 1)[-1] if value.startswith(prefix) else value


def parse_openalex(item: dict[str, Any], key: str) -> Record:
    ids = item.get("ids") or {}
    authors = [
        ((a.get("author") or {}).get("display_name") or "") for a in item.get("authorships") or []
    ]
    source = ((item.get("primary_location") or {}).get("source") or {}).get("display_name")
    work_type = item.get("type")
    return make_record(
        key=key,
        source_db="OpenAlex",
        raw=item,
        source_record_id=_strip_url(item.get("id"), "https://openalex.org/"),
        title=item.get("title") or item.get("display_name"),
        abstract=rebuild_abstract(item.get("abstract_inverted_index")),
        authors=authors,
        year=item.get("publication_year"),
        journal=source,
        doi=item.get("doi"),
        pmid=_strip_url(ids.get("pmid"), "https://pubmed.ncbi.nlm.nih.gov/"),
        pmcid=_strip_url(ids.get("pmcid"), "https://www.ncbi.nlm.nih.gov/pmc/articles/"),
        publication_types=[work_type] if work_type else [],
    )


class OpenAlexConnector(Connector):
    name = "openalex"
    database = "OpenAlex"
    interface = "OpenAlex REST API"
    min_interval = 0.15
    page_size = 200

    def search(
        self,
        query: str,
        parameters: Mapping[str, str],
        *,
        key_prefix: str,
        max_records: int | None = None,
    ) -> SearchResult:
        params: dict[str, str] = {"per-page": str(self.page_size), **parameters}
        if query:
            params["search"] = query
        if self.config.contact_email:
            params["mailto"] = self.config.contact_email
        if self.config.openalex_api_key:
            params["api_key"] = self.config.openalex_api_key
        records: list[Record] = []
        pages: list[bytes] = []
        cursor = "*"
        total: int | None = None
        while True:
            response = self.client.get(ENDPOINT, dict(params, cursor=cursor))
            pages.append(response.body)
            data = response.json()
            if not isinstance(data, dict) or "results" not in data:
                raise ConnectorError("OpenAlex response has no 'results'")
            if total is None:
                total = int((data.get("meta") or {}).get("count", 0))
            items = data["results"]
            for item in items:
                if max_records is not None and len(records) >= max_records:
                    break
                records.append(parse_openalex(item, self._key(key_prefix, len(records))))
            cursor = str((data.get("meta") or {}).get("next_cursor") or "")
            if (
                not items
                or not cursor
                or len(records) >= total
                or (max_records is not None and len(records) >= max_records)
            ):
                break
        return SearchResult(
            records=records,
            reported_total=total,
            complete=len(records) == total,
            request=loggable_params(dict(params, cursor="*")),
            endpoint=ENDPOINT,
            raw_pages=pages,
        )
