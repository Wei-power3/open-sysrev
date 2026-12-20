"""Each connector against hand-built fixtures, with paging, caps and errors."""

from __future__ import annotations

import json
from typing import Any

import pytest

from open_sysrev.search.config import SearchConfig
from open_sysrev.search.connectors import CONNECTORS, Connector, ConnectorError
from open_sysrev.search.connectors.openalex import rebuild_abstract
from open_sysrev.search.connectors.pubmed import PubMedConnector
from open_sysrev.search.http import HttpResponse, SearchHTTPError
from tests.search_fakes import FakeTransport, fixture, fixture_handler, no_sleep_factory, ok


def make(
    name: str, handler: Any = fixture_handler, config: SearchConfig | None = None
) -> tuple[Connector, FakeTransport]:
    transport = FakeTransport(handler)
    return no_sleep_factory(CONNECTORS[name], transport, config or SearchConfig()), transport


@pytest.mark.parametrize(
    ("name", "count", "database"),
    [
        ("pubmed", 3, "PubMed"),
        ("europepmc", 2, "Europe PMC"),
        ("openalex", 2, "OpenAlex"),
        ("semanticscholar", 1, "Semantic Scholar"),
        ("crossref", 1, "Crossref"),
        ("clinicaltrials", 1, "ClinicalTrials.gov"),
    ],
)
def test_fixture_search(name: str, count: int, database: str) -> None:
    connector, _ = make(name)
    result = connector.search("knee osteoarthritis", {}, key_prefix="S001")
    assert len(result.records) == count
    assert result.reported_total == count
    assert result.complete
    assert result.raw_pages
    assert all(r.source_db == database for r in result.records)
    assert [r.key for r in result.records] == [f"S001/{i}" for i in range(count)]
    assert connector.database == database
    assert connector.interface


def test_pubmed_record_fields_and_identity() -> None:
    config = SearchConfig(ncbi_tool="rev", ncbi_email="team@example.org", ncbi_api_key="k")
    connector, transport = make("pubmed", config=config)
    assert connector.interval() == pytest.approx(0.11)
    result = connector.search("q", {"datetype": "pdat"}, key_prefix="S001")
    first = result.records[0]
    assert first.pmid == "90000001"
    assert first.doi == "10.5555/demo.0001"
    assert first.pmcid == "PMC9000001"
    assert first.trial_ids == ["NCT09000001"]
    assert "Example Trial Group" in first.authors
    assert first.abstract
    assert "BACKGROUND:" in first.abstract
    assert result.query_translation
    assert "[Title/Abstract]" in result.query_translation
    # identity is sent, but the logged request hides the e-mail and key
    _url, params, _ = transport.calls[0]
    assert params["tool"] == "rev"
    assert params["api_key"] == "k"
    assert params["datetype"] == "pdat"
    assert result.request["email"] == "[REDACTED]"
    assert result.request["api_key"] == "[REDACTED]"
    assert transport.calls[1][1]["WebEnv"] == "MCID_demo"
    assert make("pubmed")[0].interval() == pytest.approx(0.34)


def _esearch(count: int, **extra: Any) -> HttpResponse:
    body = {"count": str(count), "webenv": "W", "querykey": "1", **extra}
    return ok(json.dumps({"esearchresult": body}))


def test_pubmed_retrieval_limit_and_max_records() -> None:
    efetch = fixture("pubmed_efetch.xml")

    def handler(url: str, params: dict[str, str]) -> HttpResponse:
        return _esearch(25_000) if "esearch" in url else ok(efetch)

    connector, transport = make("pubmed", handler)
    result = connector.search("q", {}, key_prefix="S001", max_records=3)
    assert len(result.records) == 3
    assert not result.complete
    assert any("at most 10000" in n for n in result.notes)
    assert transport.calls[1][1]["retmax"] == "3"


def test_pubmed_paging_stops_on_empty_page_and_notes_warnings() -> None:
    def handler(url: str, params: dict[str, str]) -> HttpResponse:
        if "esearch" in url:
            return _esearch(5, warninglist={"phrasesignored": ["x"]})
        if params["retstart"] == "0":
            return ok(fixture("pubmed_efetch.xml"))
        return ok("<PubmedArticleSet></PubmedArticleSet>")

    connector, _ = make("pubmed", handler)
    result = connector.search("q", {}, key_prefix="S001")
    assert len(result.records) == 3
    assert not result.complete
    assert any("warninglist" in n for n in result.notes)


@pytest.mark.parametrize(
    ("esearch", "efetch", "message"),
    [
        (ok('{"x": 1}'), None, "no 'esearchresult'"),
        (ok('{"esearchresult": {"ERROR": "bad"}}'), None, "ESearch error"),
        (ok('{"esearchresult": {"count": "2"}}'), None, "WebEnv"),
        (_esearch(2), ok("<oops"), "invalid XML"),
    ],
)
def test_pubmed_errors(esearch: HttpResponse, efetch: HttpResponse | None, message: str) -> None:
    def handler(url: str, params: dict[str, str]) -> HttpResponse:
        return esearch if "esearch" in url else (efetch or ok(""))

    connector, _ = make("pubmed", handler)
    with pytest.raises(ConnectorError, match=message):
        connector.search("q", {}, key_prefix="S001")


def test_pubmed_parser_edge_cases() -> None:
    xml = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>90000009</PMID>
    <Article><Journal><JournalIssue><PubDate><MedlineDate>2017 Dec-2018 Jan</MedlineDate>
    </PubDate></JournalIssue><ISOAbbreviation>Ex J</ISOAbbreviation></Journal>
    <ArticleTitle>A <i>title</i></ArticleTitle>
    <ELocationID EIdType="doi">10.5555/demo.0009</ELocationID>
    <Abstract><AbstractText>Plain abstract.</AbstractText></Abstract>
    <DataBankList><DataBank><DataBankName>ClinicalTrials.gov</DataBankName>
    <AccessionNumberList><AccessionNumber>NCT09000009</AccessionNumber>
    <AccessionNumber>OTHER1</AccessionNumber></AccessionNumberList></DataBank></DataBankList>
    </Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""

    def handler(url: str, params: dict[str, str]) -> HttpResponse:
        return _esearch(1) if "esearch" in url else ok(xml)

    record = make("pubmed", handler)[0].search("q", {}, key_prefix="S001").records[0]
    assert record.year == 2017
    assert record.title == "A title"
    assert record.doi == "10.5555/demo.0009"
    assert record.abstract == "Plain abstract."
    assert record.trial_ids == ["NCT09000009"]
    assert record.journal == "Ex J"


def test_europepmc_cursor_paging() -> None:
    first = json.loads(fixture("europepmc.json"))
    items = first["resultList"]["result"]
    first["hitCount"] = 3
    first["resultList"]["result"] = items[:1]
    second = json.loads(fixture("europepmc_last.json"))
    second["hitCount"] = 3
    second["resultList"]["result"] = items[1:]
    pages = {"*": ok(json.dumps(first)), "AoIIDEMO": ok(json.dumps(second))}
    connector, transport = make(
        "europepmc", lambda u, p: pages[p["cursorMark"]], SearchConfig(contact_email="a@b.org")
    )
    result = connector.search("q", {"synonym": "TRUE"}, key_prefix="S002")
    assert [c[1]["cursorMark"] for c in transport.calls] == ["*", "AoIIDEMO"]
    assert len(result.records) == 2
    assert not result.complete
    assert result.request["email"] == "[REDACTED]"
    assert result.request["synonym"] == "TRUE"


def test_max_records_caps_every_paging_connector() -> None:
    for name in ("europepmc", "openalex", "pubmed"):
        connector, _ = make(name)
        result = connector.search("q", {}, key_prefix="S001", max_records=1)
        assert len(result.records) == 1, name
        assert not result.complete, name


def test_openalex_identity_and_abstract() -> None:
    config = SearchConfig(contact_email="a@b.org", openalex_api_key="k")
    connector, transport = make("openalex", config=config)
    result = connector.search("knee", {"filter": "type:article"}, key_prefix="S001")
    params = transport.calls[0][1]
    assert params["search"] == "knee"
    assert params["mailto"] == "a@b.org"
    assert params["api_key"] == "k"
    assert params["filter"] == "type:article"
    assert result.request["api_key"] == "[REDACTED]"
    assert result.records[0].abstract
    assert rebuild_abstract({"b": [1], "a": [0]}) == "a b"
    assert rebuild_abstract(None) is None
    assert rebuild_abstract({}) is None


def test_semanticscholar_token_paging_and_header() -> None:
    page1 = json.loads(fixture("semanticscholar.json"))
    page1["total"], page1["token"] = 2, "NEXT"
    page2 = json.loads(fixture("semanticscholar.json"))
    page2["total"] = 2
    page2["data"][0]["paperId"] = "f" * 40
    connector, transport = make(
        "semanticscholar",
        lambda u, p: ok(json.dumps(page2 if p.get("token") else page1)),
        SearchConfig(s2_api_key="k"),
    )
    result = connector.search("q", {}, key_prefix="S001")
    assert len(result.records) == 2
    assert result.complete
    assert transport.calls[0][2]["x-api-key"] == "k"
    assert transport.calls[1][1]["token"] == "NEXT"
    assert "x-api-key" not in result.request
    approx = json.loads(fixture("semanticscholar.json"))
    approx["total"] = 9
    short, _ = make("semanticscholar", lambda u, p: ok(json.dumps(approx)))
    assert "approximate" in short.search("q", {}, key_prefix="S001").notes[0]


def test_clinicaltrials_paging_and_missing_total() -> None:
    page = json.loads(fixture("clinicaltrials.json"))
    page1 = dict(page, nextPageToken="T2", totalCount=2)
    second = json.loads(json.dumps(page["studies"][0]))
    second["protocolSection"]["identificationModule"]["nctId"] = "NCT09000002"
    page2 = {"studies": [second]}
    connector, transport = make(
        "clinicaltrials", lambda u, p: ok(json.dumps(page2 if p.get("pageToken") else page1))
    )
    result = connector.search("knee", {}, key_prefix="S001")
    assert len(result.records) == 2
    assert result.complete
    assert transport.calls[0][1]["query.term"] == "knee"
    assert transport.calls[1][1]["pageToken"] == "T2"
    record = result.records[0]
    assert record.publication_types[0] == "registry record"
    assert "NCT09000001" in record.trial_ids
    no_total, _ = make("clinicaltrials", lambda u, p: ok(json.dumps(page2)))
    assert not no_total.search("", {}, key_prefix="S001").complete


def test_crossref_cursor_and_note() -> None:
    page = json.loads(fixture("crossref.json"))
    page["message"]["total-results"] = 2
    page["message"]["next-cursor"] = "C2"
    other = json.loads(json.dumps(page))
    other["message"]["items"][0]["DOI"] = "10.5555/demo.0099"

    connector, transport = make(
        "crossref", lambda u, p: ok(json.dumps(other if p["cursor"] == "C2" else page))
    )
    result = connector.search("q", {}, key_prefix="S001")
    assert len(result.records) == 2
    assert result.complete
    assert transport.calls[1][1]["cursor"] == "C2"
    assert "not a Boolean" in result.notes[0]


@pytest.mark.parametrize(
    ("name", "body", "message"),
    [
        ("europepmc", "{}", "resultList"),
        ("openalex", "{}", "results"),
        ("semanticscholar", "{}", "'data'"),
        ("crossref", "{}", "message.items"),
        ("clinicaltrials", "{}", "studies"),
    ],
)
def test_malformed_responses(name: str, body: str, message: str) -> None:
    connector, _ = make(name, lambda u, p: ok(body))
    with pytest.raises(ConnectorError, match=message):
        connector.search("q", {}, key_prefix="S001")


def test_registry_has_every_connector() -> None:
    assert set(CONNECTORS) == {
        "pubmed",
        "europepmc",
        "openalex",
        "semanticscholar",
        "crossref",
        "clinicaltrials",
    }
    assert CONNECTORS["pubmed"] is PubMedConnector


# --- paging guards (QC findings 9 and 12) -------------------------------------------------


def test_repeated_page_is_flagged_not_counted_as_complete() -> None:
    # Regression (QC finding 9): the same page twice must not make the count look complete.
    page = json.loads(fixture("crossref.json"))
    page["message"]["total-results"] = 2
    page["message"]["next-cursor"] = "C2"
    connector, _ = make("crossref", lambda u, p: ok(json.dumps(page)))
    result = connector.search("q", {}, key_prefix="S001")
    assert not result.complete
    assert any("only records already retrieved" in n for n in result.notes)
    assert any("more than once" in n for n in result.notes)


def test_repeated_token_stops_paging() -> None:
    # Regression (QC finding 9): a token seen before stops an otherwise endless loop.
    calls = {"n": 0}

    def handler(url: str, params: dict[str, str]) -> HttpResponse:
        calls["n"] += 1
        body = json.loads(fixture("clinicaltrials.json"))
        body["totalCount"] = 99
        body["nextPageToken"] = "SAME" if calls["n"] > 1 else "FIRST"
        nct = f"NCT0900{calls['n']:04d}"
        body["studies"][0]["protocolSection"]["identificationModule"]["nctId"] = nct
        return ok(json.dumps(body))

    connector, _ = make("clinicaltrials", handler)
    result = connector.search("q", {}, key_prefix="S001")
    assert calls["n"] == 3
    assert not result.complete
    assert any("token 'SAME' twice" in n for n in result.notes)


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("europepmc", {"resultList": {"result": []}}),
        ("openalex", {"meta": {}, "results": []}),
        ("crossref", {"message": {"items": []}}),
        ("semanticscholar", {"data": []}),
        ("clinicaltrials", {"studies": []}),
    ],
)
def test_missing_total_is_unknown_not_zero(name: str, body: dict[str, Any]) -> None:
    # Regression (QC finding 12): an empty page without a count is not a complete search.
    connector, _ = make(name, lambda u, p: ok(json.dumps(body)))
    result = connector.search("q", {}, key_prefix="S001")
    assert result.reported_total is None
    assert not result.complete
    assert any("completeness is unknown" in n for n in result.notes)


def test_pubmed_missing_count_is_an_error() -> None:
    connector, transport = make("pubmed", lambda u, p: ok('{"esearchresult": {"webenv": "W"}}'))
    with pytest.raises(ConnectorError, match="no hit count"):
        connector.search("q", {}, key_prefix="S001")
    assert len(transport.calls) == 1


# --- PubMed record types and paging position (QC finding 10) ------------------------------

BOOK = b"""<PubmedBookArticle><BookDocument><PMID>90000010</PMID>
<ArticleIdList><ArticleId IdType="doi">10.5555/book.0010</ArticleId></ArticleIdList>
<Book><BookTitle>Example Handbook of Rehabilitation</BookTitle>
<PubDate><Year>2016</Year></PubDate>
<AuthorList><Author><LastName>Book</LastName><Initials>E</Initials></Author></AuthorList></Book>
<ArticleTitle>Exercise for knee pain</ArticleTitle>
<Abstract><AbstractText Label="SUMMARY">A chapter.</AbstractText></Abstract>
</BookDocument></PubmedBookArticle>"""


def test_pubmed_book_articles_are_parsed_and_paging_uses_position() -> None:
    articles = fixture("pubmed_efetch.xml").split(b"<PubmedArticle>")
    first_article = b"<PubmedArticle>" + articles[1].split(b"</PubmedArticleSet>")[0]
    page1 = b"<PubmedArticleSet>" + first_article + BOOK + b"</PubmedArticleSet>"

    def handler(url: str, params: dict[str, str]) -> HttpResponse:
        if "esearch" in url:
            return _esearch(2)
        assert params["retstart"] == "0"  # one page covers both records
        return ok(page1)

    connector, transport = make("pubmed", handler)
    result = connector.search("q", {}, key_prefix="S001")
    assert len(transport.calls) == 2
    assert result.complete
    book = result.records[1]
    assert (book.pmid, book.doi, book.year) == ("90000010", "10.5555/book.0010", 2016)
    assert book.title == "Exercise for knee pain"
    assert book.journal == "Example Handbook of Rehabilitation"
    assert book.authors == ["Book, E"]
    assert book.abstract == "SUMMARY: A chapter."


def test_pubmed_next_page_starts_after_all_returned_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(PubMedConnector, "page_size", 2)
    articles = [
        b"<PubmedArticle>" + part.split(b"</PubmedArticleSet>")[0]
        for part in fixture("pubmed_efetch.xml").split(b"<PubmedArticle>")[1:]
    ]
    starts: list[str] = []

    def handler(url: str, params: dict[str, str]) -> HttpResponse:
        if "esearch" in url:
            return _esearch(4)
        starts.append(params["retstart"])
        body = articles[0] + BOOK if params["retstart"] == "0" else b"".join(articles[1:])
        return ok(b"<PubmedArticleSet>" + body + b"</PubmedArticleSet>")

    connector, _ = make("pubmed", handler)
    result = connector.search("q", {}, key_prefix="S001")
    assert starts == ["0", "2"]
    assert len(result.records) == 4
    assert result.complete


def test_pubmed_unknown_record_type_is_refused() -> None:
    def handler(url: str, params: dict[str, str]) -> HttpResponse:
        if "esearch" in url:
            return _esearch(1)
        return ok(b"<PubmedArticleSet><DeleteCitation/></PubmedArticleSet>")

    connector, _ = make("pubmed", handler)
    with pytest.raises(ConnectorError, match="cannot read: DeleteCitation"):
        connector.search("q", {}, key_prefix="S001")


def test_openalex_without_key_explains_the_401() -> None:
    # Found in a live check on 2026-12-20: OpenAlex needs a key for cursor paging.
    page = json.loads(fixture("openalex.json"))
    page["meta"]["count"] = 9
    page["meta"]["next_cursor"] = "NEXT"

    def handler(url: str, params: dict[str, str]) -> HttpResponse:
        if params["cursor"] == "NEXT":
            return HttpResponse(401, b'{"error": "API key required for cursor paging"}')
        return ok(json.dumps(page))

    connector, _ = make("openalex", handler)
    with pytest.raises(ConnectorError, match="needs a free API key"):
        connector.search("q", {}, key_prefix="S001")
    keyed, _ = make("openalex", handler, SearchConfig(openalex_api_key="k"))
    with pytest.raises(SearchHTTPError, match="HTTP 401"):
        keyed.search("q", {}, key_prefix="S001")
