"""Import of result files exported from databases without an open API.

Embase, CENTRAL, CINAHL, Web of Science, Scopus and others are searched on their own
platforms; the searcher exports the results and imports the file here. An import is
logged exactly like an API search (database, interface, query, export date, file hash,
record count), so the PRISMA-S report treats both the same way.

Supported formats:

* **RIS** (``.ris``): tagged ``XX  - value`` lines, records end with ``ER  -``.
* **MEDLINE/NBIB** (``.nbib``, or ``.txt`` starting with ``PMID-``): PubMed's tagged format.
* **CSV/TSV** (``.csv``, ``.tsv``, ``.txt``): a header row; common column names from
  PubMed, Scopus, Web of Science, Embase and CINAHL exports are recognised
  (see :data:`CSV_COLUMNS`). Unknown columns are ignored and reported.

Parsers are deliberately tolerant of layout (blank lines, continuation lines, a UTF-8
byte-order mark) but never guess silently: anything skipped is reported in ``notes``.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from open_sysrev.audit.hashing import sha256_hex
from open_sysrev.search.records import Record, find_trial_ids, make_record


class ImportFormat(StrEnum):
    RIS = "ris"
    NBIB = "nbib"
    CSV = "csv"


class ExportFileError(Exception):
    """The exported file could not be read as the given format."""


@dataclass
class ImportResult:
    records: list[Record]
    format: ImportFormat
    file_hash: str
    encoding: str
    notes: list[str] = field(default_factory=list)
    #: Why the record count must be checked against the database's total, if it must.
    count_required: str | None = None


def decode(data: bytes) -> tuple[str, str]:
    """Decode as UTF-8 (with or without BOM); fall back to Windows-1252 and say so."""
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252"


def detect_format(path: Path, text: str) -> ImportFormat:
    suffix = path.suffix.lower()
    if suffix == ".ris":
        return ImportFormat.RIS
    if suffix in (".nbib", ".medline"):
        return ImportFormat.NBIB
    if suffix in (".csv", ".tsv"):
        return ImportFormat.CSV
    head = text.lstrip()[:200]
    if re.match(r"^TY  - ", head):
        return ImportFormat.RIS
    if re.match(r"^PMID- ", head):
        return ImportFormat.NBIB
    first = head.split("\n", 1)[0]
    if "," in first or "\t" in first:
        return ImportFormat.CSV
    raise ExportFileError(f"cannot tell the format of {path.name}; pass --format ris|nbib|csv")


def read_export(
    path: Path, *, source_db: str, key_prefix: str, fmt: ImportFormat | None = None
) -> ImportResult:
    data = path.read_bytes()
    text, encoding = decode(data)
    chosen = fmt or detect_format(path, text)
    parser = {
        ImportFormat.RIS: parse_ris,
        ImportFormat.NBIB: parse_nbib,
        ImportFormat.CSV: parse_csv,
    }
    records, notes = parser[chosen](text, source_db=source_db, key_prefix=key_prefix)
    if encoding != "utf-8":
        notes.insert(
            0, f"file is not valid UTF-8; decoded as {encoding} (check special characters)"
        )
    if not records:
        raise ExportFileError(f"no records found in {path.name} (read as {chosen.value})")
    required = nbib_count_required(text) if chosen is ImportFormat.NBIB else None
    return ImportResult(records, chosen, sha256_hex(data), encoding, notes, required)


# --- RIS -------------------------------------------------------------------------------

_RIS_LINE = re.compile(r"^([A-Z][A-Z0-9])  -(?: (.*))?$")


def _ris_entries(text: str) -> tuple[list[list[tuple[str, str]]], list[str]]:
    entries: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] | None = None
    notes: list[str] = []
    for number, raw in enumerate(text.split("\n"), start=1):
        line = raw.rstrip("\r")
        if not line.strip():
            continue
        match = _RIS_LINE.match(line)
        if match:
            tag, value = match.group(1), (match.group(2) or "").strip()
            if tag == "TY":
                if current:
                    notes.append(f"line {number}: new record started before 'ER  -'")
                    entries.append(current)
                current = [(tag, value)]
            elif tag == "ER":
                if current is not None:
                    entries.append(current)
                current = None
            elif current is None:
                notes.append(f"line {number}: tag {tag} outside a record, ignored")
            else:
                current.append((tag, value))
        elif current:
            tag, value = current[-1]
            current[-1] = (tag, f"{value} {line.strip()}")  # continuation line
        else:
            notes.append(f"line {number}: text outside a record, ignored")
    if current:
        notes.append("last record has no 'ER  -' line; kept")
        entries.append(current)
    return entries, notes


def _all(entry: list[tuple[str, str]], *tags: str) -> list[str]:
    return [v for t, v in entry if t in tags and v]


def _one(entry: list[tuple[str, str]], *tags: str) -> str | None:
    for tag in tags:  # order of preference
        for t, v in entry:
            if t == tag and v:
                return v
    return None


def _doi_from(values: list[str]) -> str | None:
    for value in values:
        match = re.search(r"10\.\d{4,9}/[^\s\]]+", value)
        if match:
            return match.group(0)
    return None


def parse_ris(text: str, *, source_db: str, key_prefix: str) -> tuple[list[Record], list[str]]:
    entries, notes = _ris_entries(text)
    records: list[Record] = []
    for index, entry in enumerate(entries):
        doi = _one(entry, "DO") or _doi_from(_all(entry, "UR", "L3", "M3", "N1"))
        records.append(
            make_record(
                key=f"{key_prefix}/{index}",
                source_db=source_db,
                raw=entry,
                source_record_id=_one(entry, "AN", "ID", "M1"),
                title=_one(entry, "TI", "T1", "CT", "BT"),
                abstract=" ".join(_all(entry, "AB", "N2")) or None,
                authors=_all(entry, "AU", "A1"),
                year=_one(entry, "PY", "Y1", "DA"),
                journal=_one(entry, "T2", "JO", "JF", "JA", "J2"),
                doi=doi,
                publication_types=_all(entry, "TY", "M3"),
            )
        )
    return records, notes


# --- MEDLINE / NBIB --------------------------------------------------------------------

_NBIB_LINE = re.compile(r"^([A-Z][A-Z0-9]{0,3}) {0,3}- (.*)$")


#: Tags that occur at most once in a MEDLINE record; a repeat means two records ran together.
#: Each tag on its own (not as families: a journal record always has both JT and TA, and a
#: book chapter has both TI and BTI).
_NBIB_SINGLE = ("PMID", "TI", "BTI", "CTI", "AB", "DP", "JT", "TA", "SO")


def nbib_count_required(text: str) -> str:
    """Why a MEDLINE file's record count must be checked against the database's total.

    It always must: a record without a PMID, or with no blank line before it, can be read
    as part of its neighbour when their tags do not overlap. The reason names what was
    seen in this file, for the error message.
    """
    lines = [line.rstrip("\r") for line in text.split("\n")]
    starts = 0
    unseparated = 0
    pmid_records = 0
    in_record = False
    previous_blank = True
    for line in lines:
        if not line.strip():
            in_record, previous_blank = False, True
            continue
        if not in_record:
            starts += 1
            in_record = True
        if line.startswith("PMID-"):
            pmid_records += 1
            if not previous_blank:
                unseparated += 1
        previous_blank = False
    reasons = []
    if pmid_records < starts + unseparated:
        reasons.append("some records have no PMID")
    if unseparated:
        reasons.append("some records are not separated by a blank line")
    if not reasons:
        # Even a clean-looking file can hide a record without a PMID glued to the one
        # before it with tags that do not overlap (e.g. TI then BTI): it reads exactly
        # like one valid record. Only the database's hit count can show it.
        reasons.append("MEDLINE marks records only by blank lines and PMIDs")
    return "; ".join(reasons)


def parse_nbib(text: str, *, source_db: str, key_prefix: str) -> tuple[list[Record], list[str]]:
    """MEDLINE/NBIB: records are separated by blank lines (and each starts with PMID).

    A record without a PMID still ends at the next blank line, so it is never folded into
    its neighbour. Two records with no blank line between them are detected by a repeated
    single-use tag and refused.
    """
    entries: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    notes: list[str] = []
    for number, raw in enumerate(text.split("\n"), start=1):
        line = raw.rstrip("\r")
        if not line.strip():
            if current:
                entries.append(current)
                current = []
            continue
        match = _NBIB_LINE.match(line)
        if match and not line.startswith(" "):
            tag, value = match.group(1), match.group(2).strip()
            if tag == "PMID" and current:  # no blank line before the next record
                entries.append(current)
                current = []
            elif tag in _NBIB_SINGLE and any(t == tag for t, _ in current):
                raise ExportFileError(
                    f"line {number}: second {tag} in one record; records are not separated "
                    "by blank lines, so they cannot be told apart safely"
                )
            current.append((tag, value))
        elif line.startswith(" ") and current:
            tag, value = current[-1]
            current[-1] = (tag, f"{value} {line.strip()}")
        else:
            notes.append(f"line {number}: not a MEDLINE tag line, ignored")
    if current:
        entries.append(current)
    without = sum(1 for entry in entries if not _one(entry, "PMID"))
    if without:
        notes.append(f"{without} record(s) have no PMID")
    records: list[Record] = []
    for index, entry in enumerate(entries):
        ids = _all(entry, "AID", "LID")
        doi = next((v for v in ids if v.endswith("[doi]")), None)
        records.append(
            make_record(
                key=f"{key_prefix}/{index}",
                source_db=source_db,
                raw=entry,
                source_record_id=_one(entry, "PMID"),
                title=_one(entry, "TI", "BTI"),
                abstract=_one(entry, "AB"),
                authors=_all(entry, "FAU") or _all(entry, "AU"),
                year=_one(entry, "DP", "DEP"),
                journal=_one(entry, "JT", "TA"),
                doi=doi.removesuffix("[doi]").strip() if doi else None,
                pmid=_one(entry, "PMID"),
                pmcid=_one(entry, "PMC"),
                trial_ids=find_trial_ids(*_all(entry, "SI")),
                publication_types=_all(entry, "PT"),
            )
        )
    return records, notes


# --- CSV / TSV -------------------------------------------------------------------------

#: Recognised column names (case-insensitive) for each record field, in order of
#: preference. Covers the default CSV/TSV exports of PubMed, Scopus, Web of Science,
#: Embase and CINAHL as documented by those platforms; extend as needed.
CSV_COLUMNS: dict[str, tuple[str, ...]] = {
    "title": ("title", "article title", "ti", "document title"),
    "abstract": ("abstract", "ab"),
    "authors": ("authors", "author names", "author", "au", "author full names", "af"),
    "year": ("year", "publication year", "py", "pubyear", "create date", "date of publication"),
    "journal": (
        "journal",
        "journal/book",
        "source title",
        "source",
        "so",
        "journal title",
        "publication name",
    ),
    "doi": ("doi", "di"),
    "pmid": ("pmid", "pubmed id", "pm", "medline pmid"),
    "pmcid": ("pmcid", "pmc id"),
    "id": ("accession number", "ut (unique wos id)", "ut", "eid", "an", "embase accession number"),
}


def _split_authors(value: str) -> list[str]:
    """Split an author cell: ``;`` always separates; ``,`` only between "Surname I." names.

    "Poe, P" (Web of Science, one author) stays whole; "Moe Q., Doe J." (Scopus) splits.
    """
    if ";" in value:
        return [a.strip() for a in value.split(";") if a.strip()]
    parts = [a.strip() for a in value.split(",") if a.strip()]
    if len(parts) > 1 and all(" " in part for part in parts):
        return parts
    return [value.strip()] if value.strip() else []


def parse_csv(text: str, *, source_db: str, key_prefix: str) -> tuple[list[Record], list[str]]:
    first_line = text.split("\n", 1)[0]
    # A tab in the header means tab-delimited (Web of Science headers can contain commas).
    delimiter = "\t" if "\t" in first_line else ","
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True))
    except csv.Error as exc:
        raise ExportFileError(f"malformed delimited file: {exc}") from exc
    if not rows:
        raise ExportFileError("the file is empty")
    headers = [h.strip() for h in rows[0]]
    lowered = [h.lower() for h in headers]
    duplicated = sorted({h for h in headers if lowered.count(h.lower()) > 1})
    if duplicated:
        raise ExportFileError("duplicate column name(s): " + ", ".join(duplicated))
    bad = [
        f"row {number} has {len(row)} cells, the header has {len(headers)}"
        for number, row in enumerate(rows[1:], start=2)
        if row and any(cell.strip() for cell in row) and len(row) != len(headers)
    ]
    if bad:
        shown = "; ".join(bad[:5]) + (f"; and {len(bad) - 5} more" if len(bad) > 5 else "")
        raise ExportFileError(
            "rows do not match the header (wrong delimiter or broken quoting?): " + shown
        )
    lookup = {h.strip().lower(): h for h in headers}
    mapping: dict[str, str] = {}
    for target, names in CSV_COLUMNS.items():
        for name in names:
            if name in lookup:
                mapping[target] = lookup[name]
                break
    notes: list[str] = []
    if "title" not in mapping:
        raise ExportFileError(
            "no title column found; expected one of: " + ", ".join(CSV_COLUMNS["title"])
        )
    used = set(mapping.values())
    ignored = [h for h in headers if h not in used]
    if ignored:
        notes.append("columns not imported: " + ", ".join(ignored))
    records: list[Record] = []
    for cells in rows[1:]:
        if not any(cell.strip() for cell in cells):
            continue
        row = dict(zip(headers, cells, strict=True))

        def get(name: str, row: dict[str, str] = row) -> str | None:
            column = mapping.get(name)
            value = row.get(column) if column else None
            return value.strip() if value and value.strip() else None

        raw = row
        records.append(
            make_record(
                key=f"{key_prefix}/{len(records)}",
                source_db=source_db,
                raw=raw,
                source_record_id=get("id") or get("pmid"),
                title=get("title"),
                abstract=get("abstract"),
                authors=_split_authors(get("authors") or ""),
                year=get("year"),
                journal=get("journal"),
                doi=get("doi"),
                pmid=get("pmid"),
                pmcid=get("pmcid"),
            )
        )
    return records, notes
