"""The normalised bibliographic record every connector and importer returns.

A :class:`Record` keeps what deduplication and screening need (title, abstract, authors,
year, journal, identifiers) plus where it came from (source database, the record's id in
that source, and a SHA-256 of the raw record as received). Identifiers are normalised on
creation so that equal identifiers compare equal across sources.

Normalisation rules (deliberately simple and documented, so a reader can reproduce them):

* **DOI**: lower-cased; a ``https://doi.org/``, ``http://dx.doi.org/`` or ``doi:`` prefix is
  removed; surrounding whitespace and a trailing full stop are removed. DOIs are
  case-insensitive by definition, so lower-casing loses nothing.
* **PMID**: digits only, leading zeros removed.
* **PMCID**: upper-case, always with the ``PMC`` prefix.
* **Trial registry ids**: upper-case, de-duplicated, sorted.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from open_sysrev.audit.hashing import hash_value, sha256_hex

_DOI_PREFIX = re.compile(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_DOI_SHAPE = re.compile(r"^10\.\d{4,9}/\S+$")
#: Markup some sources put in titles and abstracts (HTML headings, JATS tags). Only these
#: named tags are removed, so text such as "p<0.05 and n>30" is left alone.
_MARKUP = re.compile(
    r"</?(?:jats:)?(?:h[1-6]|p|i|b|u|em|strong|sub|sup|br|span|div|sc|italic|bold|title"
    r"|sec|abstract|label|list|list-item)(?:\s[^<>]*)?/?>",
    re.IGNORECASE,
)

#: Registry id patterns found in titles, abstracts and databank fields. Not exhaustive:
#: it covers the registries most often cited in clinical trial reports.
TRIAL_ID_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ClinicalTrials.gov", re.compile(r"\bNCT\d{8}\b", re.IGNORECASE)),
    ("ISRCTN", re.compile(r"\bISRCTN\d{8}\b", re.IGNORECASE)),
    ("ANZCTR", re.compile(r"\bACTRN\d{14}\b", re.IGNORECASE)),
    ("EU CTR", re.compile(r"\b(?:EUCTR)?\d{4}-\d{6}-\d{2}\b")),
    ("DRKS", re.compile(r"\bDRKS\d{8}\b", re.IGNORECASE)),
    ("ChiCTR", re.compile(r"\bChiCTR[-\w]{6,20}\b", re.IGNORECASE)),
    ("CTRI", re.compile(r"\bCTRI/\d{4}/\d{2,3}/\d{6}\b", re.IGNORECASE)),
)


def normalise_doi(value: str | None) -> str | None:
    if value is None:
        return None
    doi = _DOI_PREFIX.sub("", value.strip()).strip().rstrip(".").lower()
    return doi if _DOI_SHAPE.match(doi) else None


def normalise_pmid(value: str | int | None) -> str | None:
    if value is None:
        return None
    digits = re.sub(r"\D", "", str(value))
    digits = digits.lstrip("0")
    return digits or None


def normalise_pmcid(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip().upper()
    digits = re.sub(r"\D", "", text)
    return f"PMC{digits}" if digits else None


def find_trial_ids(*texts: str | None) -> list[str]:
    """Registry ids mentioned in the given texts, upper-cased and sorted."""
    found: set[str] = set()
    for text in texts:
        if not text:
            continue
        for _, pattern in TRIAL_ID_PATTERNS:
            found.update(m.group(0).upper() for m in pattern.finditer(text))
    return sorted(found)


def normalise_title(value: str | None) -> str:
    """Title key for matching: accents removed, lower-case, letters and digits only.

    ``"Exercise for Knee OA: a Randomised Trial."`` becomes
    ``"exercise for knee oa a randomised trial"``.
    """
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", value)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = _MARKUP.sub(" ", text)  # inline markup such as <i>...</i>
    text = re.sub(r"[^0-9a-z]+", " ", text.lower())
    return text.strip()


def surname_key(author: str | None) -> str:
    """First author's surname for matching: ``"Doe, Jane"`` and ``"Doe J"`` both give ``doe``.

    Authors are stored as written by the source. The surname is the part before a comma,
    or else the first word; accents and punctuation are removed.
    """
    if not author:
        return ""
    name = author.split(",", 1)[0] if "," in author else author.split(" ", 1)[0]
    return normalise_title(name).replace(" ", "")


def raw_hash(raw: Any) -> str:
    """SHA-256 of a raw record: canonical JSON for parsed data, the bytes for text."""
    if isinstance(raw, bytes):
        return sha256_hex(raw)
    if isinstance(raw, str):
        return sha256_hex(raw.encode("utf-8"))
    return hash_value(raw)


class Record(BaseModel):
    """One record as retrieved from one source. Never edited after retrieval."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(description="Unique in the review: '<run id>/<index>', e.g. 'S001/17'.")
    source_db: str = Field(description="Database or register, e.g. 'PubMed', 'Embase'.")
    source_record_id: str | None = Field(
        default=None, description="The record's id in the source (PMID, OpenAlex id, ...)."
    )
    raw_hash: str = Field(description="SHA-256 of the record exactly as received.")
    title: str | None = None
    abstract: str | None = None
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    journal: str | None = None
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    trial_ids: list[str] = Field(default_factory=list)
    publication_types: list[str] = Field(default_factory=list)

    @field_validator("doi", mode="before")
    @classmethod
    def _doi(cls, value: str | None) -> str | None:
        return normalise_doi(value)

    @field_validator("pmid", mode="before")
    @classmethod
    def _pmid(cls, value: str | int | None) -> str | None:
        return normalise_pmid(value)

    @field_validator("pmcid", mode="before")
    @classmethod
    def _pmcid(cls, value: str | None) -> str | None:
        return normalise_pmcid(value)

    @field_validator("trial_ids", mode="before")
    @classmethod
    def _trials(cls, value: list[str] | None) -> list[str]:
        return sorted({v.strip().upper() for v in (value or []) if v and v.strip()})

    @field_validator("title", "abstract", "journal", mode="before")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = " ".join(_MARKUP.sub(" ", str(value)).split())
        return text or None

    @field_validator("year", mode="before")
    @classmethod
    def _year(cls, value: Any) -> int | None:
        if value is None or value == "":
            return None
        match = re.search(r"\b(1[5-9]\d\d|2[01]\d\d)\b", str(value))
        return int(match.group(1)) if match else None

    @property
    def first_author(self) -> str | None:
        return self.authors[0] if self.authors else None


def make_record(
    *,
    key: str,
    source_db: str,
    raw: Any,
    source_record_id: str | None = None,
    title: str | None = None,
    abstract: str | None = None,
    authors: list[str] | None = None,
    year: Any = None,
    journal: str | None = None,
    doi: str | None = None,
    pmid: str | int | None = None,
    pmcid: str | None = None,
    trial_ids: list[str] | None = None,
    publication_types: list[str] | None = None,
) -> Record:
    """Build a :class:`Record`, hashing ``raw`` and finding registry ids in the text."""
    found = find_trial_ids(title, abstract)
    return Record(
        key=key,
        source_db=source_db,
        source_record_id=source_record_id,
        raw_hash=raw_hash(raw),
        title=title,
        abstract=abstract,
        authors=[" ".join(a.split()) for a in (authors or []) if a and a.strip()],
        year=year,
        journal=journal,
        doi=doi,
        pmid=pmid,
        pmcid=pmcid,
        trial_ids=[*(trial_ids or []), *found],
        publication_types=list(publication_types or []),
    )
