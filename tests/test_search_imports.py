"""Reading database exports (RIS, MEDLINE/NBIB, CSV/TSV) and checking query syntax."""

from __future__ import annotations

from pathlib import Path

import pytest

from open_sysrev.search.imports import (
    ExportFileError,
    ImportFormat,
    decode,
    detect_format,
    parse_csv,
    parse_nbib,
    parse_ris,
    read_export,
)
from open_sysrev.search.syntax import Severity, check_query
from tests.search_fakes import FIXTURES

# --- imports ---------------------------------------------------------------------------


def test_ris_fixture() -> None:
    result = read_export(FIXTURES / "embase.ris", source_db="Embase", key_prefix="S001")
    assert result.format is ImportFormat.RIS
    assert result.encoding == "utf-8"
    a, c = result.records
    assert a.doi == "10.5555/demo.0001"
    assert a.abstract == "Fictional abstract that continues on a second line."
    assert a.source_record_id == "L9000001"
    assert c.doi == "10.5555/demo.0003"  # taken from the UR link
    assert c.year == 2019
    assert c.journal == "Example Geriatrics"
    assert len(result.file_hash) == 64


def test_nbib_fixture() -> None:
    result = read_export(FIXTURES / "pubmed.nbib", source_db="PubMed", key_prefix="S001")
    a, b = result.records
    assert result.format is ImportFormat.NBIB
    assert (a.pmid, a.pmcid, a.doi) == ("90000001", "PMC9000001", "10.5555/demo.0001")
    assert a.trial_ids == ["NCT09000001"]
    assert a.authors == ["Doe, Jane"]  # full names preferred
    assert b.authors == ["Roe R"]  # falls back to AU
    assert "Randomized Controlled Trial" in a.publication_types


def test_csv_and_tsv_fixtures() -> None:
    scopus = read_export(FIXTURES / "scopus.csv", source_db="Scopus", key_prefix="S001")
    assert scopus.format is ImportFormat.CSV
    assert scopus.records[1].authors == ["Moe Q.", "Doe J."]
    assert scopus.records[0].pmid == "90000002"
    assert any("Funding Details" in n for n in scopus.notes)
    wos = read_export(FIXTURES / "wos.txt", source_db="Web of Science", key_prefix="S002")
    record = wos.records[0]
    assert record.authors == ["Poe, P"]
    assert record.source_record_id == "WOS:000900000003"
    assert record.pmid == "90000003"
    assert record.doi is None


def test_semicolon_authors_and_blank_rows() -> None:
    text = "Title,Authors,Year\nA trial,Doe J; Roe R,2020\n,,\n"
    records, _ = parse_csv(text, source_db="X", key_prefix="S001")
    assert len(records) == 1
    assert records[0].authors == ["Doe J", "Roe R"]


def test_csv_needs_a_title_column() -> None:
    with pytest.raises(ExportFileError, match="no title column"):
        parse_csv("Name,Year\nx,2020\n", source_db="X", key_prefix="S001")


def test_decode_and_cp1252_note(tmp_path: Path) -> None:
    assert decode("\ufeffTY".encode()) == ("TY", "utf-8")
    path = tmp_path / "export.ris"
    path.write_bytes("TY  - JOUR\nTI  - Caf\xe9 trial\nER  - \n".encode("cp1252"))
    result = read_export(path, source_db="CINAHL", key_prefix="S001")
    assert result.encoding == "cp1252"
    assert result.records[0].title == "Café trial"
    assert "not valid UTF-8" in result.notes[0]


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("a.RIS", "", ImportFormat.RIS),
        ("a.medline", "", ImportFormat.NBIB),
        ("a.tsv", "", ImportFormat.CSV),
        ("a.txt", "TY  - JOUR\n", ImportFormat.RIS),
        ("a.txt", "PMID- 1\n", ImportFormat.NBIB),
        ("a.txt", "Title\tYear\n", ImportFormat.CSV),
    ],
)
def test_detect_format(name: str, text: str, expected: ImportFormat) -> None:
    assert detect_format(Path(name), text) is expected


def test_detect_format_failure_and_empty_file(tmp_path: Path) -> None:
    with pytest.raises(ExportFileError, match="cannot tell the format"):
        detect_format(Path("a.txt"), "hello")
    empty = tmp_path / "e.ris"
    empty.write_text("\n", encoding="utf-8")
    with pytest.raises(ExportFileError, match="no records found"):
        read_export(empty, source_db="X", key_prefix="S001")
    forced = tmp_path / "x.txt"
    forced.write_text("Title\nOne\n", encoding="utf-8")
    assert read_export(forced, source_db="X", key_prefix="S001", fmt=ImportFormat.CSV).records


def test_ris_layout_problems_are_reported() -> None:
    text = (
        "stray text\n"
        "AU  - Orphan\n"
        "TY  - JOUR\nTI  - First\n"
        "TY  - JOUR\nTI  - Second\nN1  - see doi:10.5555/demo.0007]\n"
    )
    records, notes = parse_ris(text, source_db="X", key_prefix="S001")
    assert [r.title for r in records] == ["First", "Second"]
    assert records[1].doi == "10.5555/demo.0007"
    assert any("outside a record" in n for n in notes)
    assert any("tag AU outside" in n for n in notes)
    assert any("before 'ER  -'" in n for n in notes)
    assert any("no 'ER  -'" in n for n in notes)


def test_nbib_unknown_lines_are_reported() -> None:
    text = "PMID- 90000001\nTI  - A title\n      continued\nnonsense\nPMID- 90000002\nTI  - B\n"
    records, notes = parse_nbib(text, source_db="X", key_prefix="S001")
    assert [r.title for r in records] == ["A title continued", "B"]
    assert any("not a MEDLINE tag line" in n for n in notes)


# --- syntax checks ---------------------------------------------------------------------


def messages(query: str, dialect: str | None = None) -> list[str]:
    return [f.message for f in check_query(query, dialect=dialect)]


def test_clean_query_has_no_findings() -> None:
    assert (
        check_query('("knee osteoarthritis"[tiab] OR knee*[tiab]) AND exercis*', dialect="pubmed")
        == []
    )


@pytest.mark.parametrize(
    ("query", "fragment"),
    [
        ("(knee AND hip", "unbalanced parentheses"),
        ("knee) AND (hip", "unbalanced parentheses"),
        ("knee[tiab AND hip", "unbalanced square brackets"),
        ('"knee AND hip', "odd number of double quotes"),
        ("\u201cknee\u201d AND hip", "typographic quotes"),
        ("knee AND ()", "empty parentheses"),
        ("knee AND OR hip", "two Boolean operators"),
        ("AND knee", "nothing on one side"),
        ("knee and hip", "lower-case 'and'"),
        ("knee NOT hip", "NOT can exclude"),
        ("knee AND hip OR ankle", "mixed without parentheses"),
    ],
)
def test_query_problems(query: str, fragment: str) -> None:
    assert any(fragment in m for m in messages(query)), messages(query)


def test_words_inside_phrases_are_not_operators() -> None:
    assert messages('"rock and roll" AND knee') == []


def test_pubmed_tags_and_truncation() -> None:
    found = messages("knee[tiab] AND hip[xyz] AND ost* AND asthma[mh:noexp]", dialect="pubmed")
    assert any("unknown PubMed field tag [xyz]" in m for m in found)
    assert any("'ost*'" in m for m in found)
    assert not any("mh:noexp" in m for m in found)
    assert messages("hip[xyz]") == []  # tags only checked for PubMed


def test_numbered_strategy() -> None:
    good = "1. exp Osteoarthritis, Knee/\n2. knee.ti,ab.\n3. 1 or 2\n4. exercise.ti,ab.\n5. 3 and 4"
    assert check_query(good) == []
    bad = "1. knee.ti,ab.\n3. hip.ti,ab.\n4. 1 or 7\n"
    findings = check_query(bad)
    assert {f.line for f in findings} == {2, 3}
    assert any("expected 2" in f.message for f in findings)
    assert any("line 7" in f.message for f in findings)
    assert all(f.severity is Severity.ERROR for f in findings)
    assert str(findings[0]) == "error: line 2: line numbered 3, expected 2"


# --- strict delimited files (QC finding 6) ------------------------------------------------


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("Title,Year\nA trial,2020,extra\n", "row 2 has 3 cells"),
        ("Title,Year,Journal\nA trial,2020\n", "row 2 has 2 cells"),
        ("Title,title\nA,B\n", "duplicate column name"),
        ('Title,Year\n"A "bad" trial,2020\n', "malformed delimited file"),
    ],
)
def test_malformed_rows_are_rejected(text: str, message: str) -> None:
    with pytest.raises(ExportFileError, match=message):
        parse_csv(text, source_db="X", key_prefix="S001")


def test_quoted_multiline_fields_and_tsv_headers_with_commas() -> None:
    text = 'Title,Abstract\n"A trial","First line\nsecond line, with comma"\n'
    records, _ = parse_csv(text, source_db="X", key_prefix="S001")
    assert records[0].abstract == "First line second line, with comma"
    tsv = "Article Title\tAuthors, full names\tPublication Year\nA trial\tDoe, J\t2020\n"
    records, notes = parse_csv(tsv, source_db="WoS", key_prefix="S001")
    assert records[0].title == "A trial"
    assert records[0].year == 2020
    assert any("Authors, full names" in n for n in notes)


# --- MEDLINE record boundaries (QC finding 8) ----------------------------------------------


def test_nbib_records_without_pmid_are_not_merged() -> None:
    text = (
        "PMID- 90000001\nTI  - First record\nDP  - 2021\n\n"
        "TI  - Second record without a PMID\nDP  - 2020\n\n"
        "TI  - Third record without a PMID\nDP  - 2019\n"
    )
    records, notes = parse_nbib(text, source_db="X", key_prefix="S001")
    assert [r.title for r in records] == [
        "First record",
        "Second record without a PMID",
        "Third record without a PMID",
    ]
    assert "2 record(s) have no PMID" in notes


def test_nbib_records_run_together_are_refused() -> None:
    text = "PMID- 1\nTI  - First\nTI  - Second record, no separator\n"
    with pytest.raises(ExportFileError, match="second TI in one record"):
        parse_nbib(text, source_db="X", key_prefix="S001")


def test_nbib_disjoint_tags_without_separator_need_a_count() -> None:
    # Regression (QC re-check, blocker): a PMID-less record with no blank line before it and
    # tags disjoint from its neighbour (TI then BTI) cannot be split by tags alone.
    from open_sysrev.search.imports import nbib_count_required

    folded = "PMID- 90000001\nTI  - First record\nBTI - A book with no PMID\nDP  - 2019\n"
    records, _ = parse_nbib(folded, source_db="X", key_prefix="S001")
    assert len(records) == 1  # folded: only the database's count can reveal it
    # One blank-free block starting with a PMID looks like one record; that is why a
    # file whose boundaries are uncertain must match the database's count (CLI test).
    no_blank = "PMID- 1\nTI  - First\nPMID- 2\nTI  - Second\n"
    assert nbib_count_required(no_blank) == "some records are not separated by a blank line"
    no_pmid = "PMID- 1\nTI  - First\n\nTI  - Second, no PMID\n"
    assert nbib_count_required(no_pmid) == "some records have no PMID"
    clean = (FIXTURES / "pubmed.nbib").read_text(encoding="utf-8")
    assert nbib_count_required(clean) == "MEDLINE marks records only by blank lines and PMIDs"
    assert nbib_count_required(folded) == "MEDLINE marks records only by blank lines and PMIDs"


def test_nbib_valid_records_with_both_journal_and_book_titles() -> None:
    # JT+TA (every journal record) and TI+BTI (book chapters) occur together legitimately.
    text = (
        "PMID- 90000001\nTI  - Chapter title\nBTI - Book title\nJT  - Journal\nTA  - J\n\n"
        "PMID- 90000002\nTI  - Next\n"
    )
    records, _ = parse_nbib(text, source_db="X", key_prefix="S001")
    assert [r.title for r in records] == ["Chapter title", "Next"]
    with pytest.raises(ExportFileError, match="second BTI"):
        parse_nbib("PMID- 1\nBTI - One\nBTI - Two\n", source_db="X", key_prefix="S001")
