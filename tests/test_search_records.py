"""Record normalisation, HTTP client politeness, configuration."""

from __future__ import annotations

import urllib.error
from pathlib import Path

import pytest

from open_sysrev.search.config import SearchConfigError, load_search_config
from open_sysrev.search.http import (
    HttpResponse,
    PoliteClient,
    SearchHTTPError,
    loggable_params,
    user_agent,
)
from open_sysrev.search.records import (
    find_trial_ids,
    make_record,
    normalise_doi,
    normalise_pmcid,
    normalise_pmid,
    normalise_title,
    raw_hash,
    surname_key,
)
from tests.search_fakes import FakeTransport, ok

# --- records ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("10.5555/ABC.1", "10.5555/abc.1"),
        ("https://doi.org/10.5555/x", "10.5555/x"),
        ("http://dx.doi.org/10.5555/x.", "10.5555/x"),
        ("doi: 10.5555/x", "10.5555/x"),
        ("not a doi", None),
        (None, None),
    ],
)
def test_normalise_doi(value: str | None, expected: str | None) -> None:
    assert normalise_doi(value) == expected


def test_normalise_ids() -> None:
    assert normalise_pmid("PMID: 0090000001") == "90000001"
    assert normalise_pmid(None) is None
    assert normalise_pmid("none") is None
    assert normalise_pmcid("pmc123") == "PMC123"
    assert normalise_pmcid("123") == "PMC123"
    assert normalise_pmcid("PMC") is None
    assert normalise_pmcid(None) is None


def test_trial_ids_found_in_text() -> None:
    text = "Registered as nct09000001, ISRCTN12345678 and 2019-001234-56; CTRI/2020/01/123456."
    assert find_trial_ids(text, None) == [
        "2019-001234-56",
        "CTRI/2020/01/123456",
        "ISRCTN12345678",
        "NCT09000001",
    ]


def test_title_and_surname_keys() -> None:
    assert normalise_title("Café <i>Exercise</i>: a Trial.") == "cafe exercise a trial"
    assert normalise_title(None) == ""
    assert normalise_title("p<0.05 and n>30") == "p 0 05 and n 30"
    assert surname_key("Doe, Jane") == "doe"
    assert surname_key("Doe J") == "doe"
    assert surname_key("Müller-Lüdenscheid, A") == "mullerludenscheid"
    assert surname_key(None) == ""


def test_make_record_normalises_and_hashes() -> None:
    record = make_record(
        key="S001/0",
        source_db="X",
        raw={"a": 1},
        title="  A  <b>bold</b>   title ",
        abstract="",
        authors=["Doe,  J", " "],
        year="Spring 2021",
        doi="https://doi.org/10.5555/AB",
        trial_ids=["nct09000001"],
    )
    assert record.title == "A bold title"
    assert record.abstract is None
    assert record.authors == ["Doe, J"]
    assert record.year == 2021
    assert record.doi == "10.5555/ab"
    assert record.trial_ids == ["NCT09000001"]
    assert record.first_author == "Doe, J"
    assert record.raw_hash == raw_hash({"a": 1})
    assert raw_hash(b"x") == raw_hash("x")
    assert make_record(key="k", source_db="X", raw="", year="n.d.").year is None
    assert make_record(key="k", source_db="X", raw="").first_author is None


# --- HTTP ------------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def monotonic(self) -> float:
        return self.now


def test_rate_limit_spaces_requests() -> None:
    clock = Clock()
    transport = FakeTransport(lambda u, p: ok("{}"))
    client = PoliteClient(transport, min_interval=0.5, sleep=clock.sleep, monotonic=clock.monotonic)
    for _ in range(3):
        client.get("https://x", {})
    assert clock.slept == [0.5, 0.5]
    assert client.request_count == 3
    assert transport.calls[0][2]["User-Agent"].startswith("open-sysrev/")


def test_retries_with_backoff_and_retry_after() -> None:
    clock = Clock()
    responses = [
        HttpResponse(503, b""),
        HttpResponse(429, b"", {"Retry-After": "7"}),
        HttpResponse(429, b"", {"retry-after": "soon"}),
        ok("{}"),
    ]
    client = PoliteClient(
        FakeTransport(lambda u, p: responses.pop(0)),
        min_interval=0,
        backoff=1.0,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    assert client.get("https://x", {}).status == 200
    assert clock.slept == [1.0, 7.0, 4.0]


def test_gives_up_after_max_retries_and_on_client_errors() -> None:
    clock = Clock()
    always = PoliteClient(
        FakeTransport(lambda u, p: HttpResponse(500, b"")),
        min_interval=0,
        max_retries=2,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    with pytest.raises(SearchHTTPError, match=r"HTTP 500 .* after 3 attempt") as info:
        always.get("https://x", {})
    assert info.value.status == 500
    bad = PoliteClient(FakeTransport(lambda u, p: HttpResponse(400, b"")), min_interval=0)
    with pytest.raises(SearchHTTPError, match="HTTP 400"):
        bad.get("https://x", {})


def test_network_errors_are_retried() -> None:
    clock = Clock()
    attempts = {"n": 0}

    def flaky(url: str, params: dict[str, str]) -> HttpResponse:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise urllib.error.URLError("down")
        return ok("{}")

    client = PoliteClient(
        FakeTransport(flaky), min_interval=0, sleep=clock.sleep, monotonic=clock.monotonic
    )
    assert client.get("https://x", {}).status == 200
    failing = PoliteClient(
        FakeTransport(lambda u, p: (_ for _ in ()).throw(TimeoutError())),
        min_interval=0,
        max_retries=1,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    with pytest.raises(SearchHTTPError, match="network error after 2"):
        failing.get("https://x", {})


def test_client_rejects_negative_settings() -> None:
    with pytest.raises(ValueError, match="must not be negative"):
        PoliteClient(FakeTransport(lambda u, p: ok("")), min_interval=-1)


def test_invalid_json_is_reported() -> None:
    with pytest.raises(SearchHTTPError, match="not valid JSON"):
        ok("<html>").json()


def test_loggable_params_hide_keys_and_emails() -> None:
    params = {"term": "x", "api_key": "secret", "email": "a@b.org", "mailto": "a@b.org"}
    assert loggable_params(params) == {
        "api_key": "[REDACTED]",
        "email": "[REDACTED]",
        "mailto": "[REDACTED]",
        "term": "x",
    }
    assert "mailto:me@x.org" in user_agent("me@x.org")
    assert "mailto" not in user_agent()


# --- configuration ---------------------------------------------------------------------


def test_config_from_file_and_environment(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        "contact_email: team@example.org\n"
        "ncbi: {tool: rev, api_key: k1}\n"
        "openalex: {api_key: k2}\n"
        "semantic_scholar: {api_key: k3}\n",
        encoding="utf-8",
    )
    cfg = load_search_config(env={"SYSREV_NCBI_API_KEY": "env-key"}, path=path)
    assert cfg.contact_email == "team@example.org"
    assert cfg.ncbi_email == "team@example.org"  # falls back to the contact e-mail
    assert cfg.ncbi_tool == "rev"
    assert cfg.ncbi_api_key == "env-key"  # environment wins
    assert (cfg.openalex_api_key, cfg.s2_api_key) == ("k2", "k3")
    assert cfg.describe()["ncbi_api_key"] is True
    assert "env-key" not in str(cfg.describe())


def test_config_defaults_and_errors(tmp_path: Path) -> None:
    empty = load_search_config(env={"SYSREV_CONFIG": str(tmp_path / "missing.yaml")})
    assert empty.contact_email is None
    assert not any(empty.describe().values())
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [", encoding="utf-8")
    with pytest.raises(SearchConfigError, match="not valid YAML"):
        load_search_config(env={}, path=bad)
    bad.write_text("- a\n", encoding="utf-8")
    with pytest.raises(SearchConfigError, match="mapping at the top"):
        load_search_config(env={}, path=bad)
    bad.write_text("ncbi: 3\n", encoding="utf-8")
    with pytest.raises(SearchConfigError, match="'ncbi' must be a mapping"):
        load_search_config(env={}, path=bad)


# --- protocol hash compatibility ---------------------------------------------------------


def test_empty_strategies_do_not_change_the_protocol_hash() -> None:
    import copy

    from open_sysrev.protocol.schema import Protocol
    from tests.conftest import COMPLETE_PROTOCOL

    phase1 = Protocol.model_validate(copy.deepcopy(COMPLETE_PROTOCOL))
    data = copy.deepcopy(COMPLETE_PROTOCOL)
    data["search"]["strategies"] = []
    assert Protocol.model_validate(data).content_hash() == phase1.content_hash()
    assert "strategies" not in phase1.content()["search"]
    data["search"]["strategies"] = [
        {"id": "medline", "database": "MEDLINE", "connector": "pubmed", "query": "knee"}
    ]
    with_strategy = Protocol.model_validate(data)
    assert with_strategy.content_hash() != phase1.content_hash()
    assert with_strategy.search.strategy("medline") is not None
    assert with_strategy.search.strategy("nope") is None
    data["search"]["strategies"].append(data["search"]["strategies"][0])
    with pytest.raises(ValueError, match="duplicate id"):
        Protocol.model_validate(data)


# --- Retry-After (QC finding 11) -----------------------------------------------------------


def test_retry_after_seconds_and_http_date() -> None:
    from open_sysrev.search.http import retry_after

    now = 1_800_000_000.0  # 2027-01-15T08:00:00Z
    assert retry_after(HttpResponse(429, b"", {"Retry-After": "450"}), now) == 450.0
    date = "Fri, 15 Jan 2027 08:02:00 GMT"
    assert retry_after(HttpResponse(429, b"", {"Retry-After": date}), now) == 120.0
    past = "Fri, 15 Jan 2027 07:00:00 GMT"
    assert retry_after(HttpResponse(429, b"", {"Retry-After": past}), now) == 0.0
    assert retry_after(HttpResponse(429, b"", {"Retry-After": "soon"}), now) is None
    assert retry_after(HttpResponse(429, b""), now) is None


def test_long_retry_after_is_honoured_or_stops() -> None:
    clock = Clock()
    responses = [HttpResponse(503, b"", {"Retry-After": "450"}), ok("{}")]
    client = PoliteClient(
        FakeTransport(lambda u, p: responses.pop(0)),
        min_interval=0,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    client.get("https://x", {})
    assert clock.slept == [450.0]  # not shortened
    too_long = PoliteClient(
        FakeTransport(lambda u, p: HttpResponse(429, b"", {"Retry-After": "7200"})),
        min_interval=0,
        max_retry_after=600,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
    )
    with pytest.raises(SearchHTTPError, match="asks to wait 7200 s") as info:
        too_long.get("https://x", {})
    assert info.value.status == 429
    date_client = PoliteClient(
        FakeTransport(
            lambda u, p: HttpResponse(429, b"", {"Retry-After": "Fri, 15 Jan 2027 09:00:00 GMT"})
        ),
        min_interval=0,
        sleep=clock.sleep,
        monotonic=clock.monotonic,
        wallclock=lambda: 1_800_000_000.0,
    )
    with pytest.raises(SearchHTTPError, match="asks to wait 3600 s"):
        date_client.get("https://x", {})
