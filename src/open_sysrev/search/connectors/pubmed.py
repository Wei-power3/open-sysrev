"""PubMed via NCBI E-utilities (ESearch with the history server, then EFetch XML).

NCBI asks every E-utilities user to send ``tool`` and ``email`` and allows 3 requests per
second without an API key and 10 with one. Both come from the user's configuration
(:mod:`open_sysrev.search.config`); the connector never sends a built-in address.

PubMed returns at most the first 10,000 records of a search through E-utilities. A
search with more hits is retrieved up to that limit and logged as **incomplete**; split
it (for example by publication date) in the protocol so that every part stays below.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Mapping

from open_sysrev.search.connectors.base import Connector, ConnectorError, SearchResult
from open_sysrev.search.http import loggable_params
from open_sysrev.search.records import Record, make_record

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
PUBMED_RETRIEVAL_LIMIT = 10_000


def _text(element: ET.Element | None) -> str | None:
    if element is None:
        return None
    text = "".join(element.itertext()).strip()
    return text or None


def parse_pubmed_article(article: ET.Element, key: str) -> Record:
    citation = article.find("MedlineCitation")
    if citation is None:
        raise ConnectorError("PubmedArticle without MedlineCitation")
    pmid = _text(citation.find("PMID"))
    art = citation.find("Article")
    title = _text(art.find("ArticleTitle")) if art is not None else None
    abstract_parts = []
    if art is not None:
        for part in art.findall("Abstract/AbstractText"):
            body = _text(part)
            if not body:
                continue
            label = part.get("Label")
            abstract_parts.append(f"{label}: {body}" if label else body)
    authors = []
    if art is not None:
        for author in art.findall("AuthorList/Author"):
            collective = _text(author.find("CollectiveName"))
            last = _text(author.find("LastName"))
            initials = _text(author.find("Initials")) or _text(author.find("ForeName"))
            if last:
                authors.append(f"{last}, {initials}" if initials else last)
            elif collective:
                authors.append(collective)
    journal = (
        _text(art.find("Journal/Title")) or _text(art.find("Journal/ISOAbbreviation"))
        if art is not None
        else None
    )
    year = None
    if art is not None:
        year = _text(art.find("Journal/JournalIssue/PubDate/Year")) or _text(
            art.find("Journal/JournalIssue/PubDate/MedlineDate")
        )
        if year is None:
            year = _text(art.find("ArticleDate/Year"))
    doi = pmcid = None
    for aid in article.findall("PubmedData/ArticleIdList/ArticleId"):
        kind = (aid.get("IdType") or "").lower()
        if kind == "doi" and doi is None:
            doi = _text(aid)
        elif kind == "pmc" and pmcid is None:
            pmcid = _text(aid)
    if doi is None and art is not None:
        for loc in art.findall("ELocationID"):
            if (loc.get("EIdType") or "").lower() == "doi":
                doi = _text(loc)
                break
    trial_ids = []
    if art is not None:
        for bank in art.findall("DataBankList/DataBank"):
            trial_ids += [
                t
                for t in (_text(a) for a in bank.findall("AccessionNumberList/AccessionNumber"))
                if t
            ]
    pub_types = (
        [t for t in (_text(p) for p in art.findall("PublicationTypeList/PublicationType")) if t]
        if art is not None
        else []
    )
    return make_record(
        key=key,
        source_db="PubMed",
        raw=ET.tostring(article, encoding="utf-8"),
        source_record_id=pmid,
        title=title,
        abstract="\n".join(abstract_parts) or None,
        authors=authors,
        year=year,
        journal=journal,
        doi=doi,
        pmid=pmid,
        pmcid=pmcid,
        trial_ids=[
            t for t in trial_ids if t.upper().startswith(("NCT", "ISRCTN", "ACTRN", "DRKS"))
        ],
        publication_types=pub_types,
    )


class PubMedConnector(Connector):
    name = "pubmed"
    database = "PubMed"
    interface = "NCBI E-utilities API (ESearch/EFetch)"
    page_size = 200

    def interval(self) -> float:
        # NCBI: 3 requests/s without an API key, 10/s with one. Stay just under.
        return 0.11 if self.config.ncbi_api_key else 0.34

    def _identity(self) -> dict[str, str]:
        params: dict[str, str] = {}
        if self.config.ncbi_tool:
            params["tool"] = self.config.ncbi_tool
        if self.config.ncbi_email:
            params["email"] = self.config.ncbi_email
        if self.config.ncbi_api_key:
            params["api_key"] = self.config.ncbi_api_key
        return params

    def search(
        self,
        query: str,
        parameters: Mapping[str, str],
        *,
        key_prefix: str,
        max_records: int | None = None,
    ) -> SearchResult:
        params = {
            "db": "pubmed",
            "term": query,
            "usehistory": "y",
            "retmax": "0",
            "retmode": "json",
            **parameters,
            **self._identity(),
        }
        first = self.client.get(BASE + "esearch.fcgi", params)
        data = first.json().get("esearchresult")
        if not isinstance(data, dict):
            raise ConnectorError("ESearch response has no 'esearchresult'")
        if "ERROR" in data:
            raise ConnectorError(f"ESearch error: {data['ERROR']}")
        total = int(data.get("count", 0))
        webenv, query_key = data.get("webenv"), data.get("querykey")
        notes = []
        for warning in ("warninglist", "errorlist"):
            if data.get(warning):
                notes.append(f"ESearch {warning}: {data[warning]}")
        target = min(total, PUBMED_RETRIEVAL_LIMIT)
        if max_records is not None:
            target = min(target, max_records)
        records: list[Record] = []
        pages = [first.body]
        while len(records) < target:
            if not webenv or not query_key:
                raise ConnectorError("ESearch did not return a history-server WebEnv")
            fetch = {
                "db": "pubmed",
                "query_key": str(query_key),
                "WebEnv": str(webenv),
                "retstart": str(len(records)),
                "retmax": str(min(self.page_size, target - len(records))),
                "retmode": "xml",
                **self._identity(),
            }
            response = self.client.get(BASE + "efetch.fcgi", fetch)
            pages.append(response.body)
            try:
                root = ET.fromstring(response.body)
            except ET.ParseError as exc:
                raise ConnectorError(f"EFetch returned invalid XML: {exc}") from exc
            articles = root.findall("PubmedArticle")
            if not articles:
                break
            for article in articles[: target - len(records)]:
                records.append(parse_pubmed_article(article, self._key(key_prefix, len(records))))
        if total > PUBMED_RETRIEVAL_LIMIT:
            notes.append(
                f"PubMed reported {total} hits; E-utilities return at most "
                f"{PUBMED_RETRIEVAL_LIMIT}. Split the search so each part is below the limit."
            )
        return SearchResult(
            records=records,
            reported_total=total,
            complete=len(records) == total,
            request=loggable_params(params),
            endpoint=BASE + "esearch.fcgi",
            raw_pages=pages,
            query_translation=data.get("querytranslation"),
            notes=notes,
        )
