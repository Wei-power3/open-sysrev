"""Each connector against hand-built fixtures, with paging, caps and errors."""

from __future__ import annotations

import json
from typing import Any

import pytest

from open_sysrev.search.config import SearchConfig
from open_sysrev.search.connectors import CONNECTORS, Connector, ConnectorError
from open_sysrev.search.connectors.openalex import rebuild_abstract
from open_sysrev.search.connectors.pubmed import PubMedConnector
from open_sysrev.search.http import HttpResponse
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
    page2 = {"studies": page["studies"]}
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
    connector, transport = make("crossref", lambda u, p: ok(json.dumps(page)))
    result = connector.search("q", {}, key_prefix="S001")
    assert len(result.records) == 2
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
