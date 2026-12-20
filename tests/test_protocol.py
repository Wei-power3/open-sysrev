"""Protocol schema, YAML I/O, hashing, lock/amend rules and PROSPERO export."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from open_sysrev.protocol import (
    Protocol,
    ProtocolError,
    UnrecordedChangeError,
    amend_protocol,
    check_completeness,
    check_integrity,
    diff_paths,
    dump_protocol,
    export_prospero_markdown,
    load_protocol,
    lock_protocol,
    parse_protocol,
    require_integrity,
    save_protocol,
    template_text,
)
from open_sysrev.protocol.completeness import ITEMS

T0 = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
T1 = datetime(2027, 2, 1, 12, 0, tzinfo=UTC)
T2 = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)


def problems_of(data: Any) -> list[str]:
    with pytest.raises(ProtocolError) as info:
        parse_protocol(data)
    return info.value.problems


# --- schema and validation messages -------------------------------------------------


def test_template_is_a_valid_but_incomplete_protocol() -> None:
    protocol = parse_protocol(yaml.safe_load(template_text()))
    report = check_completeness(protocol)
    assert not report.ready_to_lock
    assert protocol.version == 0
    assert protocol.expected_hash is None


def test_complete_protocol_is_ready_to_lock(complete_data: dict[str, Any]) -> None:
    report = check_completeness(parse_protocol(complete_data))
    assert report.ready_to_lock, [i.label for i in report.missing_required]


def test_every_required_item_is_detected_when_missing() -> None:
    empty = check_completeness(Protocol())
    required = [i.label for i in ITEMS if i.required_for_lock]
    assert [i.label for i in empty.missing_required] == required


def test_readable_errors_for_typos_and_bad_values(complete_data: dict[str, Any]) -> None:
    complete_data["titel"] = "typo"
    complete_data["outcomes"][0]["kind"] = "main"
    complete_data["outcomes"][1]["id"] = "2nd"
    complete_data["authors"][0]["orcid"] = "123"
    problems = problems_of(complete_data)
    assert "titel: unknown field (check the spelling; see the protocol template)" in problems
    assert "outcomes[0].kind: Input should be 'primary' or 'secondary' (got 'main')" in problems
    assert any(p.startswith("outcomes[1].id: ids must start with a letter") for p in problems)
    assert any(p.startswith("authors[0].orcid: ORCID must look like") for p in problems)


def test_error_message_lists_problems_as_lines(complete_data: dict[str, Any]) -> None:
    complete_data["pico"]["study_designs"] = ["rct", "magic"]
    with pytest.raises(ProtocolError) as info:
        parse_protocol(complete_data, source="protocol.yaml")
    text = str(info.value)
    assert text.startswith("protocol.yaml is not a valid protocol\n  - pico.study_designs[1]")


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda d: d["eligibility"].append(dict(d["eligibility"][0])), "duplicate id(s) I1"),
        (lambda d: d["outcomes"].append(dict(d["outcomes"][0])), "duplicate id(s) O1"),
        (lambda d: d["certainty"].update(outcomes=["O9"]), "unknown outcome id(s) O9"),
        (lambda d: d["authors"][1].update(contact=True), "only one named contact"),
        (lambda d: d.update(schema_version="99"), "schema_version '99' is not supported"),
        (lambda d: d["pico"].update(study_designs=["other"]), "describe it in study_designs"),
        (lambda d: d["outcomes"][0].update(effect_measure="other"), "effect_measure_other"),
        (lambda d: d["risk_of_bias"]["tools"].append({"tool": "other"}), "give its name"),
        (
            lambda d: d["dates"].update(anticipated_completion="2026-01-01"),
            "before anticipated_start",
        ),
        (
            lambda d: d.update(
                amendments=[
                    {
                        "version": 2,
                        "when": "2027-01-01T00:00:00Z",
                        "author": "a",
                        "what": "x",
                        "why": "y",
                        "previous_hash": "0" * 64,
                        "new_hash": "1" * 64,
                    }
                ]
            ),
            "no lock",
        ),
    ],
)
def test_cross_field_rules(complete_data: dict[str, Any], mutate: Any, expected: str) -> None:
    mutate(complete_data)
    problems = problems_of(complete_data)
    assert any(expected in p for p in problems), problems


def test_top_level_must_be_mapping() -> None:
    with pytest.raises(ProtocolError, match="top level must be a mapping"):
        parse_protocol(["a"])
    assert parse_protocol(None) == Protocol()


def test_yaml_syntax_error_reports_line(tmp_path: Path) -> None:
    path = tmp_path / "protocol.yaml"
    path.write_text("title: ok\nauthors: [unclosed\n", encoding="utf-8")
    with pytest.raises(ProtocolError, match=r"not valid YAML at line \d+, column \d+"):
        load_protocol(path)


def test_missing_file_is_explained(tmp_path: Path) -> None:
    with pytest.raises(ProtocolError, match="sysrev init"):
        load_protocol(tmp_path / "nope.yaml")


# --- hashing -------------------------------------------------------------------------


def test_hash_ignores_formatting_key_order_and_comments(
    tmp_path: Path, complete_data: dict[str, Any]
) -> None:
    protocol = parse_protocol(complete_data)
    reordered = dict(reversed(list(complete_data.items())))
    text = "# a comment\n" + yaml.safe_dump(reordered, indent=4, sort_keys=False)
    path = tmp_path / "p.yaml"
    path.write_text(text, encoding="utf-8")
    assert load_protocol(path).content_hash() == protocol.content_hash()


def test_hash_changes_with_content(complete_data: dict[str, Any]) -> None:
    before = parse_protocol(complete_data).content_hash()
    complete_data["outcomes"][0]["time_points"] = ["24 weeks"]
    assert parse_protocol(complete_data).content_hash() != before


def test_save_and_load_round_trip(tmp_path: Path, complete_data: dict[str, Any]) -> None:
    locked = lock_protocol(parse_protocol(complete_data), by="jane", now=T0)
    path = tmp_path / "protocol.yaml"
    save_protocol(locked, path)
    reloaded = load_protocol(path)
    assert reloaded == locked
    assert reloaded.content_hash() == locked.content_hash()
    assert dump_protocol(reloaded).startswith("schema_version: '1'\ntitle:")


# --- lock and amendments -------------------------------------------------------------


def test_lock_records_hash_and_version(complete_data: dict[str, Any]) -> None:
    protocol = parse_protocol(complete_data)
    locked = lock_protocol(protocol, by="jane", now=T0)
    assert locked.lock is not None
    assert locked.lock.content_hash == protocol.content_hash()
    assert locked.lock.locked_by == "jane"
    assert locked.version == 1
    assert locked.content_hash() == protocol.content_hash()  # lock is not content
    assert check_integrity(locked) == []
    require_integrity(locked)


def test_lock_refuses_incomplete_protocol(complete_data: dict[str, Any]) -> None:
    del complete_data["outcomes"]
    del complete_data["certainty"]
    with pytest.raises(ProtocolError) as info:
        lock_protocol(parse_protocol(complete_data), by="jane")
    assert "Primary outcome(s) (outcomes)" in info.value.problems
    assert "Certainty of evidence (GRADE) (certainty)" in info.value.problems


def test_lock_refuses_twice(complete_data: dict[str, Any]) -> None:
    locked = lock_protocol(parse_protocol(complete_data), by="jane", now=T0)
    with pytest.raises(ProtocolError, match="already locked"):
        lock_protocol(locked, by="jane")


def test_silent_change_after_lock_is_refused(complete_data: dict[str, Any]) -> None:
    locked = lock_protocol(parse_protocol(complete_data), by="jane", now=T0)
    edited = locked.model_copy(update={"review_question": "A different question?"})
    problems = check_integrity(edited)
    assert len(problems) == 1
    assert "without a recorded amendment" in problems[0]
    with pytest.raises(UnrecordedChangeError):
        require_integrity(edited)


def test_amend_records_what_why_when_and_hashes(complete_data: dict[str, Any]) -> None:
    locked = lock_protocol(parse_protocol(complete_data), by="jane", now=T0)
    previous = locked.content()
    edited = locked.model_copy(update={"review_question": "Refined question?"})
    amended = amend_protocol(
        edited,
        previous_content=previous,
        what="Refined question",
        why="Peer review",
        by="john",
        now=T1,
    )
    amendment = amended.amendments[-1]
    assert amended.version == 2
    assert amendment.version == 2
    assert amendment.when == T1
    assert amendment.author == "john"
    assert (amendment.what, amendment.why) == ("Refined question", "Peer review")
    assert amendment.changed_fields == ["review_question"]
    assert amendment.previous_hash == locked.lock.content_hash  # type: ignore[union-attr]
    assert amendment.new_hash == edited.content_hash()
    assert check_integrity(amended) == []

    # A second amendment chains onto the first.
    edited2 = amended.model_copy(update={"keywords": ["knee", "exercise", "pain"]})
    amended2 = amend_protocol(edited2, previous_content=None, what="k", why="w", by="j", now=T2)
    assert amended2.version == 3
    assert amended2.amendments[-1].previous_hash == amendment.new_hash
    assert amended2.amendments[-1].changed_fields == []  # no snapshot given
    assert check_integrity(amended2) == []


def test_amend_refusals(complete_data: dict[str, Any]) -> None:
    draft = parse_protocol(complete_data)
    with pytest.raises(ProtocolError, match="not locked"):
        amend_protocol(draft, previous_content=None, what="x", why="y", by="j")
    locked = lock_protocol(draft, by="jane", now=T0)
    with pytest.raises(ProtocolError, match="unchanged"):
        amend_protocol(locked, previous_content=None, what="x", why="y", by="j")
    edited = locked.model_copy(update={"country": "France"})
    with pytest.raises(ProtocolError, match="both 'what'"):
        amend_protocol(edited, previous_content=None, what="  ", why="y", by="j")
    incomplete = locked.model_copy(update={"review_question": None})
    with pytest.raises(ProtocolError, match="missing items"):
        amend_protocol(incomplete, previous_content=None, what="x", why="y", by="j")


def test_tampered_amendment_record_is_detected(complete_data: dict[str, Any]) -> None:
    locked = lock_protocol(parse_protocol(complete_data), by="jane", now=T0)
    edited = locked.model_copy(update={"country": "France"})
    amended = amend_protocol(edited, previous_content=None, what="x", why="y", by="j", now=T1)
    bad = amended.amendments[0].model_copy(update={"previous_hash": "f" * 64, "version": 5})
    tampered = amended.model_copy(update={"amendments": [bad]})
    problems = check_integrity(tampered)
    assert any("version is 5, expected 2" in p for p in problems)
    assert any("previous_hash does not match" in p for p in problems)
    with pytest.raises(UnrecordedChangeError, match="inconsistent"):
        amend_protocol(
            tampered.model_copy(update={"country": "Spain"}),
            previous_content=None,
            what="x",
            why="y",
            by="j",
        )
    early = amended.amendments[0].model_copy(update={"when": datetime(2020, 1, 1, tzinfo=UTC)})
    assert any(
        "dated before" in p
        for p in check_integrity(amended.model_copy(update={"amendments": [early]}))
    )


def test_diff_paths() -> None:
    old = {"a": 1, "b": {"c": [1, 2], "d": "x"}, "e": [1]}
    new = {"a": 1, "b": {"c": [1, 3], "d": "y"}, "e": [1, 2], "f": None}
    assert diff_paths(old, new) == ["b.c[1]", "b.d", "e"]
    assert diff_paths(1, 2) == ["(root)"]


# --- PROSPERO export -------------------------------------------------------------------


def test_export_marks_filled_and_missing_fields(complete_data: dict[str, Any]) -> None:
    text = export_prospero_markdown(parse_protocol(complete_data))
    assert text.startswith("# PROSPERO registration draft: Exercise therapy")
    assert "| Review title and basic details | Review title | Filled |" in text
    assert "| Searching and screening | Search date restrictions | **Missing** |" in text
    assert (
        "| Review affiliation, funding and peer review | Peer review | On the PROSPERO form |"
        in text
    )
    assert (
        "- **O1: Pain** (time points: 12 weeks; effect measure: standardised mean difference)"
        in text
    )
    assert "Included:\n- I1: Adults with knee OA" in text
    assert "Excluded:\n- E1: Non-randomised" in text
    assert "Jane Doe (jane.doe@example.org) (review guarantor and contact)" in text
    assert "Model: random effects (τ²: REML; CI: hartung_knapp)." in text
    assert "RoB 2 for rct" in text
    assert "Jane Doe, Example University (named contact)" in text
    assert "Dissemination plans (registration; `dissemination_plans`; recommended)" in text
    assert "draft (not locked), version 0" in text


def test_export_of_template_shows_missing(complete_data: dict[str, Any]) -> None:
    text = export_prospero_markdown(Protocol())
    assert "Untitled review" in text
    assert text.count("_Missing._") > 20
    assert "required to lock" in text


def test_export_lists_amendments(complete_data: dict[str, Any]) -> None:
    complete_data["outcomes"][0]["effect_measure"] = "other"
    complete_data["outcomes"][0]["effect_measure_other"] = "ratio of means"
    complete_data["risk_of_bias"]["tools"] = [
        {"tool": "robins_i", "version": "V2"},
        {"tool": "other", "name": "Custom tool"},
    ]
    complete_data["pico"]["study_designs"] = ["rct", "other"]
    complete_data["pico"]["study_designs_other"] = "stepped wedge"
    complete_data["search"]["limits"] = ["English"]
    complete_data["synthesis"]["sensitivity_analyses"] = ["Low risk of bias only"]
    complete_data["synthesis"]["heterogeneity"] = "I² and τ²"
    complete_data["synthesis"]["narrative_synthesis"] = "SWiM"
    complete_data["support"]["sponsor"] = "Uni"
    complete_data["outcomes"][1]["description"] = "Any harm"
    complete_data["pico"]["population"]["details"] = ["Kellgren-Lawrence ≥ 2"]
    complete_data["information_sources"][0]["coverage"] = "1946 onwards"
    complete_data["risk_of_bias"]["process"] = "Two reviewers."
    locked = lock_protocol(parse_protocol(complete_data), by="jane", now=T0)
    edited = locked.model_copy(update={"country": "France"})
    amended = amend_protocol(
        edited, previous_content=None, what="Country | fixed", why="Typo", by="j", now=T1
    )
    text = export_prospero_markdown(amended)
    assert "locked, version 2" in text
    assert "| 2 | 2027-02-01 | Country \\| fixed | Typo |" in text
    assert "effect measure: ratio of means" in text
    assert "ROBINS-I (V2)" in text
    assert "- Custom tool" in text
    assert "rct, other (stepped wedge)" in text
    assert "#### Search date restrictions\n\nEnglish" in text
    assert "- Sensitivity: Low risk of bias only" in text
    assert "Sponsor: Uni" in text
    assert "- Kellgren-Lawrence ≥ 2" in text
    assert "## PRISMA-P items still missing" in text


# --- QC review findings 5-6: lock vs registration readiness ---------------------------


@pytest.mark.parametrize(
    ("section", "field", "label"),
    [
        ("search", "draft_strategy", "Draft search strategy"),
        ("study_records", "data_management", "Data management"),
        (None, "data_items", "Data items"),
        ("risk_of_bias", "tools", "Risk of bias: tools, level and use in synthesis"),
        ("risk_of_bias", "level", "Risk of bias: tools, level and use in synthesis"),
        ("risk_of_bias", "use_in_synthesis", "Risk of bias: tools, level and use in synthesis"),
        ("synthesis", "meta_biases", "Meta-bias(es)"),
    ],
)
def test_each_substantive_prisma_p_component_blocks_lock(
    complete_data: dict[str, Any], section: str | None, field: str, label: str
) -> None:
    target = complete_data if section is None else complete_data[section]
    del target[field]
    protocol = parse_protocol(complete_data)
    report = check_completeness(protocol)
    assert [i.label for i in report.missing_required] == [label]
    with pytest.raises(ProtocolError, match="missing items required before locking"):
        lock_protocol(protocol, by="jane", now=T0)


def test_registration_readiness_is_separate_and_provisional(
    complete_data: dict[str, Any],
) -> None:
    report = check_completeness(parse_protocol(complete_data))
    assert report.ready_to_lock
    assert report.ready_for_registration

    del complete_data["authors"][0]["email"]
    del complete_data["dates"]
    del complete_data["registration"]["stages_started"]
    protocol = parse_protocol(complete_data)
    report = check_completeness(protocol)
    assert report.ready_to_lock  # registration fields do not gate the lock
    assert not report.ready_for_registration
    assert {i.label for i in report.missing_for_registration} == {
        "Contact e-mail",
        "Anticipated start date",
        "Anticipated completion date",
        "Stage of review at submission",
    }
    text = export_prospero_markdown(protocol)
    assert "which fields the 2025 form makes mandatory is not verified" in text
    assert "## Registration readiness (provisional)" in text
    assert "- Missing: Named contact (`authors[].email`)" in text
    assert "- Missing: Review timeline (`dates.anticipated_start`)" in text
    assert "Lock readiness (open-sysrev's PRISMA-P gate): ready" in text


def test_stage_of_review_export_and_extraction_warning(complete_data: dict[str, Any]) -> None:
    complete_data["registration"]["stages_started"] = ["pilot_work", "data_extraction"]
    complete_data["registration"]["stages_completed"] = ["pilot_work"]
    protocol = parse_protocol(complete_data)
    report = check_completeness(protocol)
    assert not report.ready_for_registration
    assert "Data extraction has already started" in report.registration_notes[0]
    text = export_prospero_markdown(protocol)
    assert "| Pilot work | Yes | Yes |" in text
    assert "| Data extraction or receipt of IPD | Yes | No |" in text
    assert "- Note: Data extraction has already started" in text
    assert "Pre-2025 stage names" not in text


def test_pre_2025_stages_still_load_and_are_flagged(complete_data: dict[str, Any]) -> None:
    # Maintainer decision 3: 2025 wording, but protocols locked earlier keep their hash.
    complete_data["registration"]["stages_started"] = ["preliminary_searches", "formal_screening"]
    protocol = parse_protocol(complete_data)
    report = check_completeness(protocol)
    assert not report.ready_for_registration
    note = report.registration_notes[0]
    assert "preliminary_searches (closest 2025 stage: pilot_work)" in note
    assert "formal_screening (closest 2025 stage: screening)" in note
    text = export_prospero_markdown(protocol)
    assert "| Screening search results against inclusion criteria | No | No |" in text
    assert "closest 2025 stage: Screening search results against inclusion criteria" in text


def test_completed_stage_must_have_started(complete_data: dict[str, Any]) -> None:
    complete_data["registration"]["stages_completed"] = ["formal_screening"]
    assert any("formal_screening" in p for p in problems_of(complete_data))


def test_review_type_is_not_invented(complete_data: dict[str, Any]) -> None:
    del complete_data["registration"]["review_type"]
    text = export_prospero_markdown(parse_protocol(complete_data))
    assert "Intervention review; systematic review" not in text
    assert "| Type and method of review |" not in text  # not a field of the 2025 record
