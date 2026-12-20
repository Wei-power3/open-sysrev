"""Deterministic, explainable deduplication with a human review queue.

See ``docs/adr/0004-deduplication.md`` for the reasoning. In short:

* **Automatic merges** happen only on strong evidence, checked in this order:
  ``same_source_record`` (the same record id from the same database, e.g. a re-run),
  ``doi``, ``pmid``, ``pmcid``, ``exact_metadata`` (same normalised title, year and first
  author surname) and ``fuzzy_title`` (title similarity >= ``auto_threshold`` with the
  same year and first author surname, and titles that differ only in British/American
  spelling, so "supervised" vs "unsupervised" is never merged by a rule).
* **Never automatic**: pairs whose identifiers conflict (two different DOIs or PMIDs),
  titles of fewer than :data:`MIN_TITLE_WORDS` words, pairs with a missing year or first
  author, and titles that differ by a word.
* **Review queue**: similar but uncertain pairs (similarity >= ``review_threshold``, or
  the cases above) wait for a person, who decides ``merge`` or ``separate``.
* **Never merged automatically**: a register record (ClinicalTrials.gov) and a publication,
  whether by title or by a shared identifier, checked across whole groups. A trial
  registration and a journal article about the same trial are different reports of one
  study, which study linking (a later phase) handles, not deduplication.
* **Group-level checks**: before two groups join, their DOIs and PMIDs are compared as
  sets, so a chain of pairwise matches can never put two different DOIs in one group.
* **Human decisions win** and are audit events. A ``separate`` decision is a
  cannot-link constraint: no chain of automatic merges may put the two records in one
  group. The latest decision on a pair counts, so every decision can be reversed.

The result lists every group, every merge with its rule and score, every pending pair,
and the counts the PRISMA flow diagram needs. Running it twice on the same records and
decisions gives the same result byte for byte.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import StrEnum
from typing import Any

from open_sysrev.search.records import Record, normalise_title, surname_key

METHOD_VERSION = "1"
MIN_TITLE_WORDS = 4
MAX_BLOCK = 2000
AFFIX = 24  # characters of the normalised title used as a blocking key


class Rule(StrEnum):
    HUMAN = "human"
    SAME_SOURCE_RECORD = "same_source_record"
    DOI = "doi"
    PMID = "pmid"
    PMCID = "pmcid"
    EXACT_METADATA = "exact_metadata"
    FUZZY_TITLE = "fuzzy_title"


AUTO_RULES = (
    Rule.SAME_SOURCE_RECORD,
    Rule.DOI,
    Rule.PMID,
    Rule.PMCID,
    Rule.EXACT_METADATA,
    Rule.FUZZY_TITLE,
)


class Decision(StrEnum):
    MERGE = "merge"
    SEPARATE = "separate"


@dataclass(frozen=True)
class Settings:
    auto_threshold: float = 0.97
    review_threshold: float = 0.90

    def __post_init__(self) -> None:
        if not 0 < self.review_threshold <= self.auto_threshold <= 1:
            raise ValueError("need 0 < review_threshold <= auto_threshold <= 1")


@dataclass(frozen=True)
class HumanDecision:
    a: str
    b: str
    decision: Decision
    actor: str
    reason: str
    seq: int  # audit event sequence number


@dataclass(frozen=True)
class Link:
    a: str
    b: str
    rule: Rule
    score: float
    reason: str
    by: str = "rule"

    def as_dict(self) -> dict[str, Any]:
        return {
            "a": self.a,
            "b": self.b,
            "rule": self.rule.value,
            "score": round(self.score, 4),
            "reason": self.reason,
            "by": self.by,
        }


@dataclass
class DedupResult:
    groups: list[list[str]]  # canonical record first, then the duplicates
    merges: list[Link]
    queue: list[Link]
    settings: Settings
    identified_by_source: dict[str, int]
    notes: list[str] = field(default_factory=list)

    @property
    def identified(self) -> int:
        return sum(self.identified_by_source.values())

    @property
    def unique(self) -> int:
        return len(self.groups)

    @property
    def duplicates_removed(self) -> int:
        return self.identified - self.unique

    def counts(self) -> dict[str, Any]:
        return {
            "identified": self.identified,
            "identified_by_source": dict(sorted(self.identified_by_source.items())),
            "duplicates_removed": self.duplicates_removed,
            "unique": self.unique,
            "pending_review": len(self.queue),
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "method_version": METHOD_VERSION,
            "settings": {
                "auto_threshold": self.settings.auto_threshold,
                "review_threshold": self.settings.review_threshold,
                "min_title_words": MIN_TITLE_WORDS,
            },
            "counts": self.counts(),
            "groups": self.groups,
            "merges": [m.as_dict() for m in self.merges],
            "queue": [q.as_dict() for q in self.queue],
            "notes": self.notes,
        }


def pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a <= b else (b, a)


def is_register(record: Record) -> bool:
    return "registry record" in record.publication_types


#: British/American spelling pairs folded before the word check, e.g. randomised/randomized,
#: tumour/tumor, oedema/edema, centre/center, paediatric/pediatric, analyse/analyze.
_SPELLING = (
    (re.compile(r"is(e|ed|es|ing|ation|ations)$"), r"iz\1"),
    (re.compile(r"ys(e|ed|es|ing)$"), r"yz\1"),
    (re.compile(r"our(s|al)?$"), r"or\1"),
    (re.compile(r"tre(s)?$"), r"ter\1"),
    (re.compile(r"ae"), "e"),
    (re.compile(r"oe"), "e"),
)


def spelling_key(title: str) -> list[str]:
    """Words of a normalised title with British/American spelling differences folded."""
    words = []
    for word in title.split():
        for pattern, replacement in _SPELLING:
            word = pattern.sub(replacement, word)
        words.append(word)
    return words


def title_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


class _Groups:
    """Union-find over records with cannot-link constraints and per-group identifiers.

    Each group keeps the set of DOIs and PMIDs of its members and whether it holds register
    records and publications, so a proposed join is checked against both whole groups,
    not only the two records that link them.
    """

    def __init__(self, records: Iterable[Record]) -> None:
        records = list(records)
        self.parent = {r.key: r.key for r in records}
        self.members: dict[str, set[str]] = {k: {k} for k in self.parent}
        self.cannot: dict[str, set[str]] = defaultdict(set)
        self.dois: dict[str, set[str]] = {r.key: {r.doi} if r.doi else set() for r in records}
        self.pmids: dict[str, set[str]] = {r.key: {r.pmid} if r.pmid else set() for r in records}
        self.kinds: dict[str, set[bool]] = {r.key: {is_register(r)} for r in records}

    def find(self, key: str) -> str:
        root = key
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[key] != root:
            self.parent[key], key = root, self.parent[key]
        return root

    def forbid(self, a: str, b: str) -> None:
        self.cannot[a].add(b)
        self.cannot[b].add(a)

    def blocked(self, a: str, b: str) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        small, other = (ra, rb) if len(self.members[ra]) <= len(self.members[rb]) else (rb, ra)
        return any(self.cannot[m] & self.members[other] for m in self.members[small])

    def conflict(self, a: str, b: str) -> str | None:
        """Why joining the groups of ``a`` and ``b`` automatically would be unsafe, if so."""
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return None
        if self.kinds[ra] != self.kinds[rb] or len(self.kinds[ra]) > 1:
            return "a register record and a publication are different reports"
        for name, sets in (("DOIs", self.dois), ("PMIDs", self.pmids)):
            x, y = sets[ra], sets[rb]
            if x and y and not (x <= y or y <= x):
                shown = ", ".join(sorted(x | y))
                return f"the groups would hold different {name} ({shown})"
        return None

    def union(self, a: str, b: str) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if len(self.members[ra]) < len(self.members[rb]):
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.members[ra] |= self.members.pop(rb)
        self.dois[ra] |= self.dois.pop(rb)
        self.pmids[ra] |= self.pmids.pop(rb)
        self.kinds[ra] |= self.kinds.pop(rb)
        return True


def _id_conflict(a: Record, b: Record) -> str | None:
    if a.doi and b.doi and a.doi != b.doi:
        return f"different DOIs ({a.doi} vs {b.doi})"
    if a.pmid and b.pmid and a.pmid != b.pmid:
        return f"different PMIDs ({a.pmid} vs {b.pmid})"
    return None


def _canonical_rank(record: Record, order: int) -> tuple[int, int, int, int, int]:
    filled = sum(
        bool(x)
        for x in (record.title, record.abstract, record.authors, record.year, record.journal)
    )
    return (
        0 if record.pmid else 1,
        0 if record.doi else 1,
        0 if record.abstract else 1,
        -filled,
        order,
    )


def _identifier_links(records: list[Record]) -> list[Link]:
    links: list[Link] = []
    getters = (
        (
            Rule.SAME_SOURCE_RECORD,
            lambda r: f"{r.source_db}\x00{r.source_record_id}" if r.source_record_id else None,
        ),
        (Rule.DOI, lambda r: r.doi),
        (Rule.PMID, lambda r: r.pmid),
        (Rule.PMCID, lambda r: r.pmcid),
    )
    for rule, get in getters:
        index: dict[str, list[Record]] = defaultdict(list)
        for r in records:
            value = get(r)
            if value:
                index[value].append(r)
        for value, group in index.items():
            first = group[0]
            for other in group[1:]:
                shown = value.replace("\x00", ":")
                links.append(
                    Link(
                        first.key,
                        other.key,
                        rule,
                        1.0,
                        f"same {rule.value.replace('_', ' ')}: {shown}",
                    )
                )
    return links


def _metadata_candidates(
    records: list[Record], settings: Settings, notes: list[str]
) -> tuple[list[Link], list[Link]]:
    """Title-based automatic links and review-queue pairs."""
    titles = {r.key: normalise_title(r.title) for r in records}
    surnames = {r.key: surname_key(r.first_author) for r in records}
    blocks: dict[tuple[str, str], list[Record]] = defaultdict(list)
    for r in records:
        t = titles[r.key]
        if not t:
            continue
        if surnames[r.key]:
            blocks[("author", surnames[r.key])].append(r)
        blocks[("start", t[:AFFIX])].append(r)
        blocks[("end", t[-AFFIX:])].append(r)
    skipped = 0
    seen: set[tuple[str, str]] = set()
    auto: list[Link] = []
    queue: list[Link] = []
    for block_key in sorted(blocks):
        members = blocks[block_key]
        if len(members) > MAX_BLOCK:
            skipped += 1
            continue
        for i, a in enumerate(members):
            for b in members[i + 1 :]:
                key = pair(a.key, b.key)
                if key in seen:
                    continue
                seen.add(key)
                link = _compare(a, b, titles, surnames, settings)
                if link is None:
                    continue
                (auto if link.rule is not Rule.HUMAN else queue).append(link)
    if skipped:
        notes.append(
            f"{skipped} blocking group(s) larger than {MAX_BLOCK} records were not compared by "
            "title (identifier matching still applied); records sharing only such a very "
            "common key may contain undetected duplicates"
        )
    return auto, queue


def _compare(
    a: Record, b: Record, titles: dict[str, str], surnames: dict[str, str], settings: Settings
) -> Link | None:
    ta, tb = titles[a.key], titles[b.key]
    score = 1.0 if ta == tb else title_similarity(ta, tb)
    if score < settings.review_threshold:
        return None
    if a.year is not None and b.year is not None and abs(a.year - b.year) > 1:
        return None
    same_year = a.year is not None and a.year == b.year
    same_author = bool(surnames[a.key]) and surnames[a.key] == surnames[b.key]
    words = min(len(ta.split()), len(tb.split()))
    detail = (
        f"title similarity {score:.3f}; year {a.year} vs {b.year}; "
        f"first author {surnames[a.key] or '?'} vs {surnames[b.key] or '?'}"
    )
    blockers = []
    if is_register(a) != is_register(b):
        return None  # a register record and a publication are different reports
    conflict = _id_conflict(a, b)
    if conflict:
        blockers.append(conflict)
    if words < MIN_TITLE_WORDS:
        blockers.append(f"title shorter than {MIN_TITLE_WORDS} words")
    if not same_year:
        blockers.append("year missing or different")
    if not same_author:
        blockers.append("first author missing or different")
    if not blockers and score == 1.0:
        return Link(a.key, b.key, Rule.EXACT_METADATA, score, "same title, year and first author")
    if not blockers and score >= settings.auto_threshold:
        # A high character score can hide a changed word ("supervised" vs "unsupervised",
        # "trial" vs "trials"); only spelling variants are merged without a person.
        if spelling_key(ta) == spelling_key(tb):
            return Link(
                a.key, b.key, Rule.FUZZY_TITLE, score, detail + "; titles differ only in spelling"
            )
        blockers.append("titles differ in wording, not only in spelling")
    reason = detail + ("; " + "; ".join(blockers) if blockers else "; below automatic threshold")
    # Rule.HUMAN marks a pair that needs a person's decision.
    return Link(a.key, b.key, Rule.HUMAN, score, reason, by="pending")


def deduplicate(
    records: list[Record],
    decisions: list[HumanDecision] | None = None,
    settings: Settings | None = None,
) -> DedupResult:
    settings = settings or Settings()
    keys = [r.key for r in records]
    if len(set(keys)) != len(keys):
        raise ValueError("record keys must be unique")
    by_key = {r.key: r for r in records}
    order = {k: i for i, k in enumerate(keys)}
    groups = _Groups(records)
    notes: list[str] = []

    latest: dict[tuple[str, str], HumanDecision] = {}
    for d in sorted(decisions or [], key=lambda d: d.seq):
        if d.a not in by_key or d.b not in by_key:
            notes.append(f"decision on {d.a}/{d.b} ignored: record not in the current search set")
            continue
        latest[pair(d.a, d.b)] = d
    merges: list[Link] = []
    for (a, b), d in sorted(latest.items()):
        if d.decision is Decision.SEPARATE:
            groups.forbid(a, b)
    for (a, b), d in sorted(latest.items()):
        if d.decision is Decision.MERGE:
            if groups.blocked(a, b):
                notes.append(
                    f"human merge of {a} and {b} conflicts with a 'separate' decision; not applied"
                )
                continue
            if groups.union(a, b):
                merges.append(Link(a, b, Rule.HUMAN, 1.0, d.reason, by=d.actor))

    id_links = _identifier_links(records)
    title_auto, title_queue = _metadata_candidates(records, settings, notes)
    queue: list[Link] = []
    priority = {rule: i for i, rule in enumerate(AUTO_RULES)}
    candidates = sorted(
        id_links + title_auto,
        key=lambda link: (priority[link.rule], order[link.a], order[link.b]),
    )
    register_links = 0
    for link in candidates:
        if pair(link.a, link.b) in latest:
            continue  # a person already decided this pair
        if groups.find(link.a) == groups.find(link.b):
            continue
        conflict = _id_conflict(by_key[link.a], by_key[link.b]) or groups.conflict(link.a, link.b)
        if conflict and conflict.startswith("a register record"):
            # Study linking (a later phase), not deduplication; a person may still merge.
            register_links += 1
            continue
        if groups.blocked(link.a, link.b) or conflict:
            why = conflict or "joining them would group records a person marked as separate"
            queue.append(
                Link(link.a, link.b, Rule.HUMAN, link.score, f"{link.reason}; {why}", by="pending")
            )
            continue
        groups.union(link.a, link.b)
        merges.append(link)
    if register_links:
        notes.append(
            f"{register_links} identifier match(es) between a register record and a "
            "publication were not merged: they are different reports of one study, which "
            "study linking (a later phase) handles; merge by hand only if they are true "
            "duplicates"
        )
    for link in title_queue:
        if pair(link.a, link.b) in latest or groups.find(link.a) == groups.find(link.b):
            continue
        queue.append(link)
    queue.sort(key=lambda link: (order[link.a], order[link.b]))
    # One question per pair of groups: once records are grouped, asking about each member
    # separately would repeat the same decision.
    asked: set[tuple[str, str]] = set()
    unique_queue: list[Link] = []
    for link in queue:
        groups_pair = pair(groups.find(link.a), groups.find(link.b))
        if groups_pair not in asked:
            asked.add(groups_pair)
            unique_queue.append(link)
    queue = unique_queue

    clusters: dict[str, list[str]] = defaultdict(list)
    for key in keys:
        clusters[groups.find(key)].append(key)
    ordered = []
    for members in clusters.values():
        members.sort(key=lambda k: _canonical_rank(by_key[k], order[k]))
        ordered.append(members)
    ordered.sort(key=lambda members: min(order[k] for k in members))

    identified: dict[str, int] = defaultdict(int)
    for r in records:
        identified[r.source_db] += 1
    return DedupResult(ordered, merges, queue, settings, dict(identified), notes)
