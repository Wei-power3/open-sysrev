"""End-to-end search, import, log, PRISMA-S, PRESS and dedup commands, all offline."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from open_sysrev.audit import AuditLog
from open_sysrev.cli import main
from open_sysrev.protocol.schema import Protocol
from open_sysrev.review_folder import ReviewFolder
from open_sysrev.search import cli as search_cli
from open_sysrev.search.http import HttpResponse
from open_sysrev.search.log import records_path, search_log
from open_sysrev.search.prisma_s import Status, assess
from tests.conftest import write_content
from tests.search_fakes import FIXTURES, FakeTransport, fixture_handler, no_sleep_factory

pytestmark = pytest.mark.usefixtures("no_actor_env")

STRATEGIES: list[dict[str, Any]] = [
    {
        "id": "medline",
        "database": "MEDLINE",
        "interface": "PubMed",
        "connector": "pubmed",
        "query": '"knee osteoarthritis"[tiab] AND exercise[tiab]',
        "limits": ["2000 to search date"],
    },
    {
        "id": "ctgov",
        "database": "ClinicalTrials.gov",
        "connector": "clinicaltrials",
        "query": "knee osteoarthritis AND exercise",
    },
    {
        "id": "epmc",
        "database": "Europe PMC",
        "connector": "europepmc",
        "query": "knee osteoarthritis",
    },
    {
        "id": "embase",
        "database": "Embase",
        "interface": "Ovid",
        "query": "1. exp knee osteoarthritis/\n2. exercise.ti,ab.\n3. 1 and 2",
        "filters": ["Cochrane RCT filter (Embase)"],
    },
    {
        "id": "scopus",
        "database": "Scopus",
        "query": "TITLE-ABS-KEY(knee AND osteoarthritis AND exercise)",
    },
]


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch) -> FakeTransport:
    fake = FakeTransport(fixture_handler)
    monkeypatch.setattr(search_cli, "TRANSPORT", fake)
    monkeypatch.setattr(search_cli, "CONNECTOR_FACTORY", no_sleep_factory)
    for name in ("SYSREV_CONTACT_EMAIL", "SYSREV_NCBI_API_KEY", "SYSREV_NCBI_EMAIL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SYSREV_CONFIG", "/nonexistent/config.yaml")
    return fake


@pytest.fixture
def folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], complete_data: dict[str, Any]
) -> Path:
    root = tmp_path / "review"
    assert run(capsys, "init", str(root), "--seed", "1")[0] == 0
    data = dict(complete_data)
    data["search"] = dict(data["search"], strategies=STRATEGIES)
    write_content(root / "protocol.yaml", data)
    return root


@pytest.fixture
def locked(folder: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    code, _, err = run(capsys, "protocol", "lock", "--dir", str(folder))
    assert code == 0, err
    return folder


def actions(root: Path) -> list[str]:
    return [e.action for e in AuditLog(root / "audit.jsonl").events()]


def import_fixture(capsys: pytest.CaptureFixture[str], root: Path, name: str, strategy: str) -> str:
    code, out, err = run(
        capsys,
        "search",
        "import",
        str(FIXTURES / name),
        "--strategy",
        strategy,
        "--date-searched",
        "2027-01-10",
        "--dir",
        str(root),
    )
    assert code == 0, err
    return out


def test_search_requires_locked_protocol(
    folder: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(capsys, "search", "run", "medline", "--dir", str(folder))
    assert code == 1
    assert "not locked" in err
    assert transport.calls == []


def test_run_search_writes_records_and_audit_event(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, "search", "run", "pubmed", "--dir", str(locked))
    assert code == 0, err
    assert out.startswith("S001: MEDLINE returned 3 record(s) of 3 reported")
    entry = search_log(ReviewFolder(locked))[0]
    assert entry.kind == "api"
    assert entry.strategy_id == "medline"
    assert entry.protocol_hash == ReviewFolder(locked).load_protocol().content_hash()
    d = entry.details
    assert d["query"] == STRATEGIES[0]["query"]
    assert d["interface"] == "PubMed"
    assert d["connector"] == "pubmed"
    assert d["limits"] == ["2000 to search date"]
    assert d["config"]["ncbi_api_key"] is False
    assert all(isinstance(v, bool) for v in d["config"].values())
    assert d["requests_made"] == 2
    assert len(d["raw_page_hashes"]) == 2
    lines = records_path(ReviewFolder(locked), "S001").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    assert json.loads(lines[0])["source_db"] == "MEDLINE"
    raw = locked / "search" / "raw" / "S001"
    assert (raw / "page-0001.dat").exists()
    assert (raw.parent / ".gitignore").read_text(encoding="utf-8").splitlines()[-1] == "*"
    assert run(capsys, "audit", "verify", "--dir", str(locked))[0] == 0


def test_run_errors(
    locked: Path,
    transport: FakeTransport,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, _, err = run(capsys, "search", "run", "nope", "--dir", str(locked))
    assert code == 1
    assert "no search strategy 'nope'" in err
    assert "medline" in err
    code, _, err = run(capsys, "search", "run", "embase", "--dir", str(locked))
    assert code == 1
    assert "has no connector" in err
    assert "search import" in err
    transport.handler = lambda u, p: HttpResponse(400, b"bad")
    code, _, err = run(capsys, "search", "run", "medline", "--dir", str(locked))
    assert code == 1
    assert "HTTP 400" in err
    assert "search.run" not in actions(locked)


def test_incomplete_result_is_refused_unless_allowed(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(
        capsys, "search", "run", "medline", "--max-records", "2", "--dir", str(locked)
    )
    assert code == 1
    assert "nothing was saved" in err
    assert not (locked / "search" / "runs").exists() or not list(
        (locked / "search" / "runs").iterdir()
    )
    code, out, _ = run(
        capsys,
        "search",
        "run",
        "medline",
        "--max-records",
        "2",
        "--allow-incomplete",
        "--dir",
        str(locked),
    )
    assert code == 0
    assert "(INCOMPLETE)" in out
    code, out, _ = run(capsys, "search", "log", "--dir", str(locked))
    assert "INCOMPLETE" in out


def test_import_and_log_formats(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    out = import_fixture(capsys, locked, "embase.ris", "embase")
    assert out.startswith("S001: imported 2 record(s) for Embase (ris)")
    code, out, _ = run(
        capsys,
        "search",
        "import",
        str(FIXTURES / "scopus.csv"),
        "--strategy",
        "scopus",
        "--date-searched",
        "2027-01-11",
        "--export-date",
        "2027-01-12",
        "--reported-total",
        "5",
        "--dir",
        str(locked),
    )
    assert code == 0
    assert "COUNT MISMATCH" in out
    assert "file holds 2" in out
    entries = search_log(ReviewFolder(locked))
    assert entries[1].details["export_date"] == "2027-01-12"
    assert entries[1].details["file_hash"]
    assert not entries[1].complete
    assert (locked / "search" / "raw" / "S001" / "embase.ris").exists()

    code, table, _ = run(capsys, "search", "log", "--dir", str(locked))
    assert "S001  2027-01-10  Embase" in table
    assert "import" in table
    code, md, _ = run(capsys, "search", "log", "--format", "markdown", "--dir", str(locked))
    assert "1. exp knee osteoarthritis/" in md
    assert "Cochrane RCT filter" in md
    code, js, _ = run(capsys, "search", "log", "--format", "json", "--dir", str(locked))
    assert json.loads(js)[0]["actor"] == "tester"


def test_import_errors(
    locked: Path, tmp_path: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    junk = tmp_path / "junk.txt"
    junk.write_text("hello", encoding="utf-8")
    code, _, err = run(
        capsys,
        "search",
        "import",
        str(junk),
        "--strategy",
        "embase",
        "--date-searched",
        "2027-01-10",
        "--dir",
        str(locked),
    )
    assert code == 1
    assert "cannot tell the format" in err
    with pytest.raises(SystemExit):
        main(["search", "import", str(junk), "--strategy", "embase", "--date-searched", "10/1"])
    capsys.readouterr()


def test_empty_log(locked: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "No searches recorded yet." in run(capsys, "search", "log", "--dir", str(locked))[1]
    assert "No searches recorded yet." in run(capsys, "search", "verify", "--dir", str(locked))[1]
    code, _, err = run(capsys, "dedup", "run", "--dir", str(locked))
    assert code == 1
    assert "no searches in the log" in err


def test_tampered_records_are_detected(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, "search", "run", "medline", "--dir", str(locked))
    path = records_path(ReviewFolder(locked), "S001")
    path.write_text(path.read_text(encoding="utf-8").replace("Doe", "Dough"), encoding="utf-8")
    code, _, err = run(capsys, "dedup", "run", "--dir", str(locked))
    assert code == 1
    assert "does not match the hash recorded" in err


def test_check_command(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "search", "check", "--dir", str(folder))
    assert code == 0, out
    assert "medline (MEDLINE): no problems found" in out
    assert "not a peer review" in out
    bad = [dict(STRATEGIES[0], query="(knee AND hip")]
    data = {"search": {"draft_database": "MEDLINE", "draft_strategy": "x", "strategies": bad}}
    write_content(folder / "protocol.yaml", data)
    code, out, _ = run(capsys, "search", "check", "--dir", str(folder))
    assert code == 1
    assert "unbalanced parentheses" in out
    write_content(folder / "protocol.yaml", {"search": {"draft_strategy": "x"}})
    assert "No strategies" in run(capsys, "search", "check", "--dir", str(folder))[1]


def test_press_worksheet(locked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "search", "press", "--dir", str(locked))
    assert code == 0
    assert "PRESS 2015" in out
    assert "McGowan" in out
    assert "Translation of the research question" in out
    assert "### medline" in out or "medline" in out
    assert "does not approve" in out.lower() or "never approves" in out.lower()
    target = tmp_path / "press.md"
    code, out, _ = run(capsys, "search", "press", "-o", str(target), "--dir", str(locked))
    assert code == 0
    assert target.read_text(encoding="utf-8").startswith("#")
    assert actions(locked)[-1] == "search.press_export"


def full_workflow(locked: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for strategy in ("medline", "ctgov", "epmc"):
        assert run(capsys, "search", "run", strategy, "--dir", str(locked))[0] == 0
    import_fixture(capsys, locked, "embase.ris", "embase")
    import_fixture(capsys, locked, "scopus.csv", "scopus")


def test_dedup_end_to_end(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    full_workflow(locked, capsys)
    code, out, err = run(capsys, "dedup", "run", "--dir", str(locked))
    assert code == 0, err
    assert "D001: wrote dedup/D001.json" in out
    result = json.loads((locked / "dedup" / "D001.json").read_text(encoding="utf-8"))
    counts = result["counts"]
    # 3 PubMed + 1 CT.gov + 2 Europe PMC + 2 Embase + 2 Scopus
    assert counts["identified"] == 10
    groups = {tuple(sorted(g)) for g in result["groups"]}
    # Study A: PubMed, Europe PMC and Embase merge; the CT.gov registration stays apart.
    assert ("S001/0", "S003/0", "S004/0") in groups
    assert ("S002/0",) in groups
    # Study B: PubMed and Scopus (same DOI and PMID).
    assert ("S001/1", "S005/0") in groups
    event = list(AuditLog(locked / "audit.jsonl").events())[-1]
    assert event.action == "dedup.run"
    assert event.details["unique"] == counts["unique"]

    code, out, _ = run(capsys, "dedup", "review", "--dir", str(locked))
    assert code == 0
    pending = result["queue"]
    if pending:
        assert "await review" in out
        a, b = pending[0]["a"], pending[0]["b"]
    else:
        assert "no pairs await review" in out
        a, b = "S002/0", "S001/0"
    code, out, err = run(
        capsys, "dedup", "review", "--merge", a, b, "--reason", "same trial", "--dir", str(locked)
    )
    assert code == 0, err
    assert "Re-ran deduplication (D002)" in out
    merged = json.loads((locked / "dedup" / "D002.json").read_text(encoding="utf-8"))
    assert merged["counts"]["unique"] == counts["unique"] - 1
    code, out, _ = run(
        capsys, "dedup", "review", "--separate", a, b, "--reason", "oops", "--dir", str(locked)
    )
    assert code == 0
    reverted = json.loads((locked / "dedup" / "D003.json").read_text(encoding="utf-8"))
    assert reverted["counts"]["unique"] == counts["unique"]
    assert actions(locked).count("dedup.decision") == 2


def test_dedup_review_errors(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(capsys, "dedup", "review", "--dir", str(locked))
    assert code == 1
    assert "dedup run" in err
    run(capsys, "search", "run", "medline", "--dir", str(locked))
    for args, message in (
        (["--merge", "S001/0", "S001/0", "--reason", "x"], "two different records"),
        (["--merge", "S001/0", "S001/1"], "give a reason"),
        (["--merge", "S001/0", "S009/9", "--reason", "x"], "unknown record key"),
    ):
        code, _, err = run(capsys, "dedup", "review", *args, "--dir", str(locked))
        assert code == 1, err
        assert message in err, err
    code, _, err = run(capsys, "dedup", "run", "--auto-threshold", "0.5", "--dir", str(locked))
    assert code == 1
    assert "review_threshold" in err


def test_dedup_file_tampering_is_detected(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, "search", "run", "medline", "--dir", str(locked))
    run(capsys, "dedup", "run", "--dir", str(locked))
    path = locked / "dedup" / "D001.json"
    path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    code, _, err = run(capsys, "dedup", "review", "--dir", str(locked))
    assert code == 1
    assert "D001" in err


def test_prisma_s_report_and_declarations(
    locked: Path, tmp_path: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, "search", "prisma-s", "--dir", str(locked))
    assert code == 0
    assert "PRISMA-S" in out
    assert "Rethlefsen" in out
    full_workflow(locked, capsys)
    run(capsys, "search", "run", "medline", "--dir", str(locked))  # re-run: item 12
    run(capsys, "dedup", "run", "--dir", str(locked))
    code, out, err = run(
        capsys,
        "search",
        "declare",
        "9",
        "--status",
        "not_applicable",
        "--text",
        "No limits were applied.",
        "--dir",
        str(locked),
    )
    assert code == 0, err
    with pytest.raises(SystemExit):  # item 1 is assessed from the log, not declared
        main(["search", "declare", "1", "--status", "met", "--text", "x", "--dir", str(locked)])
    capsys.readouterr()

    folder = ReviewFolder(locked)
    protocol: Protocol = folder.load_protocol()
    events = list(folder.audit().events())
    results = {r.number: r for r in assess(protocol, search_log(folder), events)}
    # Scopus strategy names no platform, so item 1 is not met, and the report says why.
    assert results[1].status is Status.UNMET
    assert "no platform for S005" in results[1].basis
    assert results[3].status is Status.MET  # a register was searched
    assert results[8].status is Status.MET  # full strategies in the log
    assert results[9].status is Status.NOT_APPLICABLE
    assert results[12].status is Status.MET  # a strategy was re-run
    assert results[13].status is Status.MET  # dates
    assert results[2].status is Status.UNMET  # not declared
    target = tmp_path / "prisma-s.md"
    code, out, _ = run(capsys, "search", "prisma-s", "-o", str(target), "--dir", str(locked))
    assert code == 0
    assert "| 9 |" in target.read_text(encoding="utf-8")
    assert actions(locked)[-1] == "search.prisma_s_export"


def test_prisma_s_flags_incomplete_and_pending(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    run(
        capsys,
        "search",
        "run",
        "medline",
        "--max-records",
        "1",
        "--allow-incomplete",
        "--dir",
        str(locked),
    )
    folder = ReviewFolder(locked)
    results = {
        r.number: r
        for r in assess(folder.load_protocol(), search_log(folder), list(folder.audit().events()))
    }
    assert results[15].status is Status.UNMET
    assert results[16].status is Status.UNMET  # no deduplication yet


def test_search_folder_is_portable(
    locked: Path, tmp_path: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, "search", "run", "medline", "--dir", str(locked))
    copy = tmp_path / "copy"
    shutil.copytree(locked, copy)
    assert run(capsys, "dedup", "run", "--dir", str(copy))[0] == 0


def test_declare_rules_and_ambiguous_connector(
    folder: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    from open_sysrev.search.log import SearchError, declare

    second = dict(STRATEGIES[0], id="medline2")
    data = {
        "search": {
            "draft_database": "MEDLINE",
            "draft_strategy": "x",
            "strategies": [*STRATEGIES, second],
        }
    }
    write_content(folder / "protocol.yaml", data)
    assert run(capsys, "protocol", "lock", "--dir", str(folder))[0] == 0
    code, _, err = run(capsys, "search", "run", "pubmed", "--dir", str(folder))
    assert code == 1
    assert "several strategies use connector 'pubmed'" in err
    review = ReviewFolder(folder)
    with pytest.raises(SearchError, match="assessed from the audit log"):
        declare(review, 1, "met", "x", actor="tester")
    with pytest.raises(SearchError, match="an undeclared item is unmet"):
        declare(review, 2, "unmet", "x", actor="tester")
    with pytest.raises(SearchError, match="describe what was done"):
        declare(review, 2, "met", "  ", actor="tester")


def test_missing_records_file_is_reported(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    run(capsys, "search", "run", "medline", "--dir", str(locked))
    records_path(ReviewFolder(locked), "S001").unlink()
    code, _, err = run(capsys, "dedup", "run", "--dir", str(locked))
    assert code == 1
    assert "S001" in err


def _assess(root: Path) -> dict[int, Any]:
    review = ReviewFolder(root)
    events = list(review.audit().events())
    return {r.number: r for r in assess(review.load_protocol(), search_log(review), events)}


def test_prisma_s_item_10_needs_a_filter_citation(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    # Regression (QC finding 3): a filter label in the log is not a citation.
    import_fixture(capsys, locked, "embase.ris", "embase")
    item = _assess(locked)[10]
    assert item.status is Status.UNMET
    assert "Cochrane RCT filter" in item.report
    assert "cite each published filter" in item.basis
    text = "Cochrane Highly Sensitive Search Strategy (Embase), unmodified; Handbook ch. 4."
    run(capsys, "search", "declare", "10", "--status", "met", "--text", text, "--dir", str(locked))
    assert _assess(locked)[10].status is Status.MET


def test_prisma_s_item_16_is_stale_after_a_new_search(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    # Regression (QC finding 4): a later import is not covered by the old dedup run.
    run(capsys, "search", "run", "medline", "--dir", str(locked))
    run(capsys, "dedup", "run", "--dir", str(locked))
    assert _assess(locked)[16].status is Status.MET
    import_fixture(capsys, locked, "embase.ris", "embase")
    item = _assess(locked)[16]
    assert item.status is Status.UNMET
    assert "does not cover the current searches" in item.basis


def test_prisma_s_item_3_lists_planned_registries_not_searched(
    folder: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    # Regression (QC finding 5): one register searched is not enough when others are planned.
    data = {
        "information_sources": [
            {"name": "MEDLINE", "type": "database", "platform": "PubMed"},
            {"name": "ClinicalTrials.gov", "type": "trial_register"},
            {"name": "WHO ICTRP", "type": "trial_register"},
        ]
    }
    write_content(folder / "protocol.yaml", data)
    assert run(capsys, "protocol", "lock", "--dir", str(folder))[0] == 0
    run(capsys, "search", "run", "ctgov", "--dir", str(folder))
    item = _assess(folder)[3]
    assert item.status is Status.UNMET
    assert "WHO ICTRP" in item.basis
    text = "WHO ICTRP searched on its website on 2027-01-10; 14 records screened by hand."
    run(capsys, "search", "declare", "3", "--status", "met", "--text", text, "--dir", str(folder))
    item = _assess(folder)[3]
    assert item.status is Status.MET
    assert "ClinicalTrials.gov" in item.report
    assert "14 records" in item.report
    assert "not in the search log: WHO ICTRP" in item.basis


def test_strategy_parameters_cannot_hold_credentials(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Regression (QC finding 7): keys and e-mails never enter the protocol or audit log.
    for key in ("api_key", "email", "mailto", "x-api-key"):
        bad = [dict(STRATEGIES[0], parameters={key: "secret-value"})]
        data = {"search": {"draft_database": "MEDLINE", "draft_strategy": "x", "strategies": bad}}
        write_content(folder / "protocol.yaml", data)
        code, out, err = run(capsys, "protocol", "validate", "--dir", str(folder))
        assert code == 1, out
        assert "must not hold credentials" in err + out
        assert "secret-value" not in err + out


def test_import_without_reported_total_warns(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    # QC finding 8: without the database's count, the import cannot be checked.
    code = main(
        [
            "search",
            "import",
            str(FIXTURES / "embase.ris"),
            "--strategy",
            "embase",
            "--date-searched",
            "2027-01-10",
            "--dir",
            str(locked),
        ]
    )
    out, err = capsys.readouterr()
    assert code == 0
    assert "WARNING: record count not checked" in err
    assert "no reported total given" in out
    assert search_log(ReviewFolder(locked))[0].details["count_checked"] is False


def test_medline_import_always_needs_the_count(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    base = ["search", "import", str(FIXTURES / "pubmed.nbib"), "--strategy", "embase"]
    code, _, err = run(capsys, *base, "--date-searched", "2027-01-10", "--dir", str(locked))
    assert code == 1
    assert "MEDLINE marks records only by blank lines and PMIDs" in err
    code, _, err = run(
        capsys,
        *base,
        "--date-searched",
        "2027-01-10",
        "--reported-total",
        "2",
        "--dir",
        str(locked),
    )
    assert code == 0, err


def test_full_records_are_ignored_but_index_is_kept(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    # Maintainer decision 1: record content is not committed by default.
    run(capsys, "search", "run", "medline", "--dir", str(locked))
    runs = locked / "search" / "runs"
    ignore = (runs / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "*.jsonl" in ignore
    assert "!*.index.jsonl" in ignore
    index = (runs / "S001.index.jsonl").read_text(encoding="utf-8")
    assert "90000001" in index
    assert "Supervised exercise" not in index
    code, out, _ = run(capsys, "search", "verify", "--dir", str(locked))
    assert code == 0
    assert "S001: 3 record(s), index and full records OK" in out
    # A shared copy without the full records still verifies from the index.
    (runs / "S001.jsonl").unlink()
    code, out, _ = run(capsys, "search", "verify", "--dir", str(locked))
    assert code == 0
    assert "index OK; full records not present" in out
    code, _, err = run(capsys, "dedup", "run", "--dir", str(locked))
    assert code == 1
    assert "not committed by default" in err
    (runs / "S001.index.jsonl").write_text(index.replace("90000001", "90000009"), "utf-8")
    code, _, err = run(capsys, "search", "verify", "--dir", str(locked))
    assert code == 1
    assert "does not match the hash" in err
    # The opt-in (deleting .gitignore) is respected by later runs.
    (runs / ".gitignore").unlink()
    run(capsys, "search", "run", "ctgov", "--dir", str(locked))
    assert not (runs / ".gitignore").exists()


def _nbib(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "export.nbib"
    path.write_text(text, encoding="utf-8")
    return path


def test_uncertain_nbib_boundaries_need_a_matching_total(
    locked: Path, tmp_path: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str]
) -> None:
    # Regression (QC re-check, blocker): PMID-less or unseparated records need the count.
    text = "PMID- 90000001\nTI  - First record\nDP  - 2021\n\nTI  - Second, no PMID\nDP  - 2020\n"
    path = _nbib(tmp_path, text)
    base = ["search", "import", str(path), "--strategy", "embase", "--date-searched"]
    code, _, err = run(capsys, *base, "2027-01-10", "--dir", str(locked))
    assert code == 1
    assert "some records have no PMID" in err
    assert "no --reported-total was given" in err
    code, _, err = run(capsys, *base, "2027-01-10", "--reported-total", "3", "--dir", str(locked))
    assert code == 1
    assert "reported 3 but 2 were read" in err
    assert search_log(ReviewFolder(locked)) == []
    code, out, err = run(capsys, *base, "2027-01-10", "--reported-total", "2", "--dir", str(locked))
    assert code == 0, err
    assert "imported 2 record(s)" in out
    # The disjoint-tag case: two records folded into one are caught by the count.
    folded = _nbib(tmp_path, "PMID- 1\nTI  - First\nPMID- 2\nBTI - Second\n")
    code, _, err = run(
        capsys,
        "search",
        "import",
        str(folded),
        "--strategy",
        "embase",
        "--date-searched",
        "2027-01-10",
        "--dir",
        str(locked),
    )
    assert code == 1
    assert "not separated by a blank line" in err


def test_item_10_declaration_shows_logged_filters(
    locked: Path, transport: FakeTransport, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    # QC re-check: the declaration and the logged labels appear together.
    import_fixture(capsys, locked, "embase.ris", "embase")
    text = "Cochrane Highly Sensitive Search Strategy (Embase), unmodified."
    run(capsys, "search", "declare", "10", "--status", "met", "--text", text, "--dir", str(locked))
    item = _assess(locked)[10]
    assert item.report == (
        f"{text} (Filters recorded in the strategies: Cochrane RCT filter (Embase).)"
    )
    target = tmp_path / "prisma-s.md"
    run(capsys, "search", "prisma-s", "-o", str(target), "--dir", str(locked))
    assert "Filters recorded in the strategies: Cochrane RCT filter" in target.read_text(
        encoding="utf-8"
    )


def test_api_keys_in_headers_never_reach_the_audit_log(
    folder: Path,
    transport: FakeTransport,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Regression (QC finding 7): the Semantic Scholar key travels in a header only.
    s2 = {
        "id": "s2",
        "database": "Semantic Scholar",
        "connector": "semanticscholar",
        "query": "knee",
    }
    data = {
        "search": {
            "draft_database": "MEDLINE",
            "draft_strategy": "x",
            "strategies": [*STRATEGIES, s2],
        }
    }
    write_content(folder / "protocol.yaml", data)
    assert run(capsys, "protocol", "lock", "--dir", str(folder))[0] == 0
    monkeypatch.setenv("SYSREV_S2_API_KEY", "s2-secret-key-123")
    code, _, err = run(capsys, "search", "run", "s2", "--dir", str(folder))
    assert code == 0, err
    assert transport.calls[-1][2]["x-api-key"] == "s2-secret-key-123"
    assert "s2-secret-key-123" not in (folder / "audit.jsonl").read_text(encoding="utf-8")
    entry = search_log(ReviewFolder(folder))[-1]
    assert entry.details["config"]["s2_api_key"] is True
