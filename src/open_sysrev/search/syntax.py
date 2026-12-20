"""Syntax-check helpers for search strings (no translation, no approval).

These checks catch mechanical slips that make a database run a different search than
the one intended: unbalanced brackets or quotes, typographic quotes, dangling or doubled
operators, lower-case Boolean words, unknown PubMed field tags, truncation PubMed
ignores, and line references in numbered (Ovid-style) strategies that point nowhere.

They are aids for the searcher and the PRESS peer reviewer. A clean result says only
that none of these slips was found; it says nothing about whether the search is
sensitive or appropriate, which is a judgement for an information specialist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class Severity(StrEnum):
    ERROR = "error"  # the database will run something other than intended, or refuse it
    WARNING = "warning"  # often a mistake; check it
    NOTE = "note"  # worth a reviewer's attention


@dataclass(frozen=True)
class Finding:
    severity: Severity
    message: str
    line: int | None = None  # 1-based line in a multi-line strategy

    def __str__(self) -> str:
        where = f"line {self.line}: " if self.line else ""
        return f"{self.severity.value}: {where}{self.message}"


#: PubMed search field tags (long and short forms), from the PubMed User Guide's list of
#: search field descriptions and tags. Matched case-insensitively; ':noexp' and ':~N'
#: suffixes are allowed.
PUBMED_TAGS = frozenset(
    t.lower()
    for t in (
        "ad", "affiliation", "all", "all fields", "au", "author", "1au", "author - first",
        "lastau", "author - last", "auid", "author - identifier", "book", "cois",
        "conflict of interest statements", "cn", "corporate author", "crdt", "create date",
        "rn", "ec/rn number", "ed", "editor", "edat", "entry date", "fau", "author - full",
        "filter", "sb", "subset", "gr", "grants and funding", "ir", "investigator", "isbn",
        "is", "issn", "ip", "issue", "ta", "journal", "jour", "la", "language", "lid",
        "location id", "mhda", "mesh date", "majr", "mesh major topic", "mh", "mesh terms",
        "mesh", "sh", "mesh subheading", "dp", "publication date", "pdat", "pl",
        "place of publication", "pmid", "uid", "pt", "publication type", "nm",
        "supplementary concept", "ps", "personal name as subject", "pa",
        "pharmacological action", "pg", "pagination", "si", "secondary source id",
        "ot", "other term", "tiab", "title/abstract", "ti", "title", "tw", "text word",
        "tt", "transliterated title", "vi", "volume", "dcom", "completion date", "lr",
        "modification date", "mhda", "pubn", "publisher", "aid", "article identifier",
        "pmcid", "doi", "sh:noexp", "mh:noexp", "majr:noexp",
    )
)  # fmt: skip

_QUOTES = frozenset({"\u201c", "\u201d", "\u2018", "\u2019"})  # typographic quotes
_BOOL = re.compile(r"\b(AND|OR|NOT)\b")
_LOWER_BOOL = re.compile(r"(?<=[\)\]\w\"'*])\s+(and|or|not)\s+(?=[\(\[\w\"'])")
_DOUBLE_OP = re.compile(r"\b(AND|OR|NOT)\s+(AND|OR|NOT)\b")
_EDGE_OP = re.compile(
    r"(^\s*(AND|OR|NOT)\b|\b(AND|OR|NOT)\s*$|\(\s*(AND|OR)\b|\b(AND|OR|NOT)\s*\))"
)
_PUBMED_TAG = re.compile(r"\[([^\[\]]+)\]")
_PUBMED_TRUNC = re.compile(r"(?<![\w-])([A-Za-z]{1,3})\*")
_NUMBERED = re.compile(r"^\s*(\d+)[.)]?\s+(.*)$")
_LINE_REF = re.compile(r"(?<![\w/.\-])#?(\d{1,3})(?![\w/.\-])")


def _balance(text: str, line: int | None) -> list[Finding]:
    findings: list[Finding] = []
    for open_c, close_c, name in (("(", ")", "parentheses"), ("[", "]", "square brackets")):
        depth = 0
        for char in text:
            depth += char == open_c
            depth -= char == close_c
            if depth < 0:
                break
        if depth != 0:
            findings.append(Finding(Severity.ERROR, f"unbalanced {name}", line))
    if text.count('"') % 2:
        findings.append(
            Finding(Severity.ERROR, "odd number of double quotes (unclosed phrase)", line)
        )
    curly = sorted({c for c in text if c in _QUOTES})
    if curly:
        findings.append(
            Finding(
                Severity.ERROR,
                "typographic quotes (" + " ".join(curly) + ") are not phrase quotes in most "
                'databases; use straight quotes (")',
                line,
            )
        )
    if re.search(r"\(\s*\)", text):
        findings.append(Finding(Severity.ERROR, "empty parentheses", line))
    return findings


def _operators(text: str, line: int | None, *, lower_ok: bool = False) -> list[Finding]:
    findings: list[Finding] = []
    stripped = re.sub(r'"[^"]*"', '""', text)  # ignore words inside phrases
    if _DOUBLE_OP.search(stripped):
        findings.append(Finding(Severity.ERROR, "two Boolean operators in a row", line))
    if _EDGE_OP.search(stripped):
        findings.append(Finding(Severity.ERROR, "Boolean operator with nothing on one side", line))
    lower = sorted({m.group(1) for m in _LOWER_BOOL.finditer(stripped)})
    if lower and not lower_ok:
        findings.append(
            Finding(
                Severity.WARNING,
                "lower-case " + ", ".join(repr(w) for w in lower) + ": many interfaces treat "
                "these as search words, not operators; write AND/OR/NOT in capitals",
                line,
            )
        )
    if re.search(r"\bNOT\b", stripped.upper() if lower_ok else stripped):
        findings.append(
            Finding(
                Severity.NOTE,
                "NOT can exclude relevant records that mention both concepts; check it is intended",
                line,
            )
        )
    ops = set(_BOOL.findall(stripped.upper() if lower_ok else stripped))
    if {"AND", "OR"} <= ops and "(" not in stripped and "#" not in stripped:
        findings.append(
            Finding(
                Severity.WARNING,
                "AND and OR mixed without parentheses; operator precedence differs between "
                "databases, so make the grouping explicit",
                line,
            )
        )
    return findings


def _pubmed(text: str, line: int | None) -> list[Finding]:
    findings: list[Finding] = []
    for match in _PUBMED_TAG.finditer(text):
        tag = match.group(1).strip().lower()
        base = re.sub(r":(noexp|~\d+)$", "", tag)
        if tag not in PUBMED_TAGS and base not in PUBMED_TAGS:
            findings.append(
                Finding(Severity.ERROR, f"unknown PubMed field tag [{match.group(1)}]", line)
            )
    for match in _PUBMED_TRUNC.finditer(text):
        findings.append(
            Finding(
                Severity.WARNING,
                f"truncation '{match.group(0)}' has fewer than 4 letters before the asterisk; "
                "PubMed requires at least 4",
                line,
            )
        )
    return findings


def _numbered_lines(query: str) -> list[tuple[int, str]] | None:
    lines = [text for text in query.split("\n") if text.strip()]
    if len(lines) < 2:
        return None
    parsed = []
    for raw in lines:
        match = _NUMBERED.match(raw)
        if not match:
            return None
        parsed.append((int(match.group(1)), match.group(2)))
    return parsed


def check_query(query: str, *, dialect: str | None = None) -> list[Finding]:
    """Check a search string. ``dialect`` is a connector name or 'pubmed'-like hint."""
    findings: list[Finding] = []
    numbered = _numbered_lines(query)
    if numbered is not None:
        seen: list[int] = []
        for position, (number, body) in enumerate(numbered, start=1):
            expected = position
            if number != expected:
                findings.append(
                    Finding(
                        Severity.ERROR, f"line numbered {number}, expected {expected}", position
                    )
                )
            # Numbered strategies are Ovid-style, where lower-case operators are normal.
            findings += _balance(body, position) + _operators(body, position, lower_ok=True)
            refs = (
                [int(r) for r in _LINE_REF.findall(body)]
                if re.fullmatch(r"[\s\d#()/ANDORNOTandornot]+", body)
                else []
            )
            for ref in refs:
                if ref not in seen:
                    findings.append(
                        Finding(
                            Severity.ERROR,
                            f"refers to line {ref}, which is not an earlier line",
                            position,
                        )
                    )
            seen.append(number)
        return findings
    findings += _balance(query, None) + _operators(query, None)
    if dialect == "pubmed":
        findings += _pubmed(query, None)
    return findings
