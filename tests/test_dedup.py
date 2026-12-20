"""Deduplication rules, review queue, human decisions and determinism."""

from __future__ import annotations

from typing import Any

import pytest

from open_sysrev.search import dedup
from open_sysrev.search.dedup import (
    Decision,
    HumanDecision,
    Rule,
    Settings,
    deduplicate,
    title_similarity,
)
from open_sysrev.search.records import Record, make_record, normalise_title

TITLE = "Supervised exercise for knee osteoarthritis: a randomised controlled trial"


def rec(key: str, **fields: Any) -> Record:
    fields.setdefault("title", TITLE)
    fields.setdefault("authors", ["Doe, J"])
    fields.setdefault("year", 2021)
    source = fields.pop("source_db", "PubMed")
    return make_record(key=key, source_db=source, raw=[key, fields], **fields)


def human(a: str, b: str, decision: Decision, seq: int = 1) -> HumanDecision:
    return HumanDecision(a, b, decision, "reviewer", "checked full text", seq)


def test_identifier_rules() -> None:
    records = [
        rec("S001/0", doi="10.5555/x", title="One title about knee pain here"),
        rec("S002/0", doi="10.5555/X", title="Completely different words entirely", year=1990),
        rec("S001/1", pmid="1", title="Alpha beta gamma delta epsilon"),
        rec("S002/1", pmid="1", title="Zeta eta theta iota kappa", year=1980),
        rec("S001/2", pmcid="PMC5", title="Lambda mu nu xi omicron"),
        rec("S002/2", pmcid="PMC5", title="Pi rho sigma tau upsilon", year=1970),
        rec("S003/0", source_db="Embase", source_record_id="L1", title="Phi chi psi omega one"),
        rec("S004/0", source_db="Embase", source_record_id="L1", title="Two three four five six"),
    ]
    result = deduplicate(records)
    rules = sorted(link.rule.value for link in result.merges)
    assert rules == ["doi", "pmcid", "pmid", "same_source_record"]
    assert result.unique == 4
    assert result.duplicates_removed == 4
    assert result.queue == []
    assert "same doi: 10.5555/x" in [m.reason for m in result.merges]


def test_spelling_key() -> None:
    assert dedup.spelling_key("randomised paediatric tumour centre analyses") == (
        dedup.spelling_key("randomized pediatric tumor center analyzes")
    )
    assert dedup.spelling_key("supervised") != dedup.spelling_key("unsupervised")


def test_exact_and_fuzzy_metadata() -> None:
    records = [
        rec("S001/0"),
        rec("S002/0", title=TITLE.upper() + "."),  # same after normalisation
        rec("S003/0", title=TITLE.replace("randomised", "randomized"), authors=["Doe, Jane"]),
    ]
    result = deduplicate(records)
    assert [m.rule for m in result.merges] == [Rule.EXACT_METADATA, Rule.FUZZY_TITLE]
    assert result.groups == [["S001/0", "S002/0", "S003/0"]]
    assert result.merges[1].score >= 0.97


@pytest.mark.parametrize(
    ("other", "blocker"),
    [
        ({"year": 2022}, "year missing or different"),
        ({"authors": ["Roe, R"]}, "first author missing or different"),
        ({"authors": []}, "first author missing or different"),
        ({"doi": "10.5555/b"}, "different DOIs"),
        ({"pmid": "2"}, "different PMIDs"),
    ],
)
def test_uncertain_pairs_go_to_review(other: dict[str, Any], blocker: str) -> None:
    first = {"doi": "10.5555/a"} if "doi" in other else {"pmid": "1"} if "pmid" in other else {}
    result = deduplicate([rec("S001/0", **first), rec("S002/0", **other)])
    assert result.unique == 2
    assert len(result.queue) == 1
    assert blocker in result.queue[0].reason
    assert result.queue[0].by == "pending"


def test_short_titles_are_never_merged_automatically() -> None:
    result = deduplicate([rec("S001/0", title="Knee pain"), rec("S002/0", title="Knee pain")])
    assert result.unique == 2
    assert "shorter than 4 words" in result.queue[0].reason


def test_below_auto_threshold_is_queued_and_distant_years_ignored() -> None:
    similar = TITLE.replace("Supervised exercise", "Unsupervised exercises")
    # Scores above the automatic threshold, but a word changed: a person decides.
    assert title_similarity(normalise_title(TITLE), normalise_title(similar)) > 0.97
    result = deduplicate([rec("S001/0"), rec("S002/0", title=similar)])
    assert result.unique == 2
    assert "differ in wording" in result.queue[0].reason
    lower = TITLE.replace("knee osteoarthritis", "hip osteoarthritis pain")
    below = deduplicate([rec("S001/0"), rec("S002/0", title=lower)])
    assert "below automatic threshold" in below.queue[0].reason
    far = deduplicate([rec("S001/0"), rec("S002/0", year=2015, authors=["Roe, R"])])
    assert far.queue == []
    assert far.unique == 2


def test_register_record_never_paired_with_publication() -> None:
    registry = rec("S002/0", source_db="ClinicalTrials.gov", publication_types=["registry record"])
    result = deduplicate([rec("S001/0"), registry])
    assert result.unique == 2
    assert result.queue == []


def test_conflicting_identifier_link_goes_to_review() -> None:
    # Same PMID (an indexing error) but different DOIs: never merged silently.
    records = [rec("S001/0", pmid="1", doi="10.5555/a"), rec("S002/0", pmid="1", doi="10.5555/b")]
    result = deduplicate(records)
    assert result.unique == 2
    assert "different DOIs" in result.queue[0].reason


def test_human_decisions_override_rules() -> None:
    a, b = rec("S001/0", doi="10.5555/x"), rec("S002/0", doi="10.5555/x")
    separated = deduplicate([a, b], [human("S001/0", "S002/0", Decision.SEPARATE)])
    assert separated.unique == 2
    assert separated.queue == []
    c, d = rec("S001/1", title="Knee pain"), rec("S002/1", title="Something else entirely now")
    merged = deduplicate([c, d], [human("S002/1", "S001/1", Decision.MERGE)])
    assert merged.unique == 1
    assert merged.merges[0].by == "reviewer"
    assert merged.merges[0].rule is Rule.HUMAN
    # latest decision wins
    flip = [
        human("S001/0", "S002/0", Decision.SEPARATE, 1),
        human("S001/0", "S002/0", Decision.MERGE, 2),
    ]
    assert deduplicate([a, b], flip).unique == 1


def test_cannot_link_blocks_transitive_merges() -> None:
    a = rec("S001/0", doi="10.5555/x")
    b = rec("S002/0", doi="10.5555/x", pmid="7")
    c = rec("S003/0", pmid="7")
    result = deduplicate([a, b, c], [human("S001/0", "S003/0", Decision.SEPARATE)])
    assert result.unique == 2
    assert any("marked as separate" in link.reason for link in result.queue)
    blocked = deduplicate(
        [a, b, c],
        [
            human("S001/0", "S003/0", Decision.SEPARATE, 1),
            human("S002/0", "S003/0", Decision.MERGE, 2),
            human("S001/0", "S002/0", Decision.MERGE, 3),
        ],
    )
    assert any("conflicts with a 'separate' decision" in n for n in blocked.notes)


def test_stale_decisions_are_noted() -> None:
    result = deduplicate([rec("S001/0")], [human("S001/0", "S009/9", Decision.MERGE)])
    assert "not in the current search set" in result.notes[0]


def test_canonical_record_prefers_pmid_then_doi() -> None:
    records = [rec("S001/0", doi="10.5555/x"), rec("S002/0", doi="10.5555/x", pmid="5")]
    assert deduplicate(records).groups == [["S002/0", "S001/0"]]


def test_deterministic_and_counts() -> None:
    records = [
        rec("S001/0", pmid="1"),
        rec("S002/0", pmid="1", source_db="Embase"),
        rec("S002/1", title="Other words in this title"),
    ]
    first, second = deduplicate(records), deduplicate(list(records))
    assert first.as_dict() == second.as_dict()
    counts = first.counts()
    assert counts == {
        "identified": 3,
        "identified_by_source": {"Embase": 1, "PubMed": 2},
        "duplicates_removed": 1,
        "unique": 2,
        "pending_review": 0,
    }
    assert first.as_dict()["settings"]["auto_threshold"] == 0.97


def test_large_blocks_are_skipped_with_a_note(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dedup, "MAX_BLOCK", 1)
    result = deduplicate([rec("S001/0"), rec("S002/0")])
    assert result.unique == 2
    assert "larger than 1 records" in result.notes[0]


def test_invalid_input() -> None:
    with pytest.raises(ValueError, match="unique"):
        deduplicate([rec("S001/0"), rec("S001/0")])
    with pytest.raises(ValueError, match="review_threshold"):
        Settings(auto_threshold=0.8, review_threshold=0.9)
    assert title_similarity("", "x") == 0.0


def test_queue_asks_once_per_pair_of_groups() -> None:
    preprint = TITLE.replace("for knee", "in knee")
    records = [
        rec("S001/0", pmid="1"),
        rec("S002/0", pmid="1"),
        rec("S003/0", title=preprint, year=2022),
    ]
    result = deduplicate(records)
    assert result.unique == 2
    assert len(result.queue) == 1


def test_registry_record_sharing_an_identifier_is_not_merged() -> None:
    # Regression (QC finding 1): an identifier shared by a register record and a
    # publication must not merge them automatically.
    registry = rec(
        "S001/0",
        source_db="CENTRAL",
        title="NCT09000001: supervised exercise in knee osteoarthritis",
        pmid="90000001",
        publication_types=["registry record"],
    )
    article = rec("S002/0", pmid="90000001")
    result = deduplicate([registry, article])
    assert result.unique == 2
    assert result.queue == []
    assert "register record and a publication" in result.notes[0]
    # A person can still merge them.
    merged = deduplicate([registry, article], [human("S001/0", "S002/0", Decision.MERGE)])
    assert merged.unique == 1


def test_chain_cannot_join_conflicting_dois() -> None:
    # Regression (QC finding 2): A (DOI X) -PMID- B (no DOI) -PMCID- C (DOI Y).
    # Each link is fine on its own, but the group would hold two DOIs.
    a = rec("S001/0", doi="10.5555/x", pmid="1", title="First record title words here")
    b = rec("S002/0", pmid="1", pmcid="PMC9", title="Second record title words here", year=1990)
    c = rec("S003/0", doi="10.5555/y", pmcid="PMC9", title="Third record title words", year=1980)
    result = deduplicate([a, b, c])
    groups = [set(g) for g in result.groups]
    assert {"S001/0", "S002/0"} in groups
    assert {"S003/0"} in groups
    assert len(result.queue) == 1
    assert "different DOIs (10.5555/x, 10.5555/y)" in result.queue[0].reason
