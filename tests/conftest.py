"""Shared fixtures. No test touches the network."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

COMPLETE_PROTOCOL: dict[str, Any] = {
    "title": "Exercise therapy for knee osteoarthritis: a systematic review protocol",
    "registration": {
        "review_type": "Intervention review",
        "stages_started": ["preliminary_searches"],
        "stages_completed": [],
    },
    "authors": [
        {
            "name": "Jane Doe",
            "affiliation": "Example University",
            "email": "jane.doe@example.org",
            "orcid": "0000-0002-1825-0097",
            "contact": True,
            "role": "Conception; screening; extraction",
        },
        {"name": "John Roe", "affiliation": "Example Hospital", "role": "Screening"},
    ],
    "support": {"funders": ["None"], "role_of_funders": "Not applicable."},
    "competing_interests": "None declared.",
    "dates": {"anticipated_start": "2027-01-15", "anticipated_completion": "2027-09-30"},
    "country": "Germany",
    "keywords": ["knee osteoarthritis", "exercise"],
    "condition": "Knee osteoarthritis",
    "rationale": "Exercise is recommended but effect sizes vary between trials.",
    "review_question": "In adults with knee OA, does exercise therapy reduce pain?",
    "pico": {
        "population": {"description": "Adults with knee osteoarthritis"},
        "intervention": {"description": "Land-based therapeutic exercise"},
        "comparator": {"description": "No exercise, usual care or sham"},
        "study_designs": ["rct"],
        "setting": "Any",
    },
    "eligibility": [
        {"id": "I1", "kind": "include", "domain": "population", "text": "Adults with knee OA"},
        {"id": "E1", "kind": "exclude", "domain": "study_design", "text": "Non-randomised"},
    ],
    "information_sources": [
        {"name": "MEDLINE", "type": "database", "platform": "PubMed"},
        {"name": "ClinicalTrials.gov", "type": "trial_register"},
    ],
    "search": {"draft_database": "MEDLINE", "draft_strategy": "knee osteoarthritis[MeSH]"},
    "study_records": {
        "data_management": "Records stored in the review folder.",
        "selection_process": "Two reviewers screen independently; conflicts resolved by a third.",
        "data_collection_process": "Two reviewers extract independently.",
    },
    "data_items": ["Participants", "Interventions"],
    "outcomes": [
        {
            "id": "O1",
            "name": "Pain",
            "kind": "primary",
            "time_points": ["12 weeks"],
            "effect_measure": "standardised_mean_difference",
        },
        {"id": "O2", "name": "Adverse events", "kind": "secondary"},
    ],
    "risk_of_bias": {
        "tools": [{"tool": "rob2", "applies_to": ["rct"]}],
        "level": "outcome",
        "use_in_synthesis": "Sensitivity analysis excluding trials at high risk of bias.",
    },
    "synthesis": {
        "criteria_for_pooling": "Pool when two or more trials report the outcome.",
        "model": "random_effects",
        "subgroup_analyses": ["Supervised vs unsupervised exercise"],
        "meta_biases": "Funnel plot and Egger test when ten or more trials are pooled.",
    },
    "certainty": {"approach": "GRADE", "outcomes": ["O1"]},
}


@pytest.fixture
def complete_data() -> dict[str, Any]:
    return copy.deepcopy(COMPLETE_PROTOCOL)


class Clock:
    """A controllable UTC clock: each call advances by one second."""

    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2027, 1, 1, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        current = self.now
        self.now += timedelta(seconds=1)
        return current


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def no_actor_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYSREV_ACTOR", "tester")
    monkeypatch.delenv("SYSREV_LLM_MODEL", raising=False)


def write_content(protocol_path: Path, updates: dict[str, Any]) -> None:
    """Merge top-level ``updates`` into the protocol YAML on disk (simulates hand edits)."""
    data = yaml.safe_load(protocol_path.read_text(encoding="utf-8"))
    data.update(copy.deepcopy(updates))
    protocol_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
