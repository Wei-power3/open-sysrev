"""Which protocol items are filled, mapped to PRISMA-P 2015 items and PROSPERO fields.

Two separate checks:

* **Lock readiness** (``required_for_lock``) is open-sysrev's gate for ``sysrev protocol
  lock``. It requires every PRISMA-P 2015 item from 6 to 17 except the conditional ones
  (15c "if planned", 15d "if quantitative synthesis is not appropriate"), plus title,
  named contact, review team, competing interests, condition, and PICO elements.
  Administrative items 2, 3b, 5a and 5c are recommended, not required.
* **Registration readiness** (``for_registration``) is a *provisional* check for a
  PROSPERO submission. PROSPERO moved to a new system on 24 February 2025 (PROSPERO FAQ,
  https://www.crd.york.ac.uk/PROSPERO/faq, accessed 2026-12-20). Field names here follow
  the 2025 record layout as displayed in a public record registered in August 2025
  (https://www.crd.york.ac.uk/PROSPERO/view/CRD420251121029, accessed 2026-12-20).
  Which fields the 2025 form makes *mandatory* could not be verified, because the form is
  only shown after login; readiness therefore checks every 2025 field open-sysrev can
  fill. A "ready" result is a prompt to check the live form, not a guarantee that
  PROSPERO will accept the record. See docs/user-guide/protocol-and-audit.md.

A protocol can be saved and validated while incomplete.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from open_sysrev.protocol.schema import PRE_2025_STAGES, OutcomeKind, Protocol, ReviewStage

#: Shown wherever registration readiness is reported.
REGISTRATION_CAVEAT = (
    "provisional: field names follow the 2025 PROSPERO record layout (checked against a "
    "public record on 2026-12-20); which fields the 2025 form makes mandatory is not "
    "verified, so every field open-sysrev can fill is checked; compare with the live form "
    "before submitting"
)


def _text(value: str | None) -> bool:
    return bool(value and value.strip())


@dataclass(frozen=True)
class Item:
    label: str
    prisma_p: str | None  # PRISMA-P 2015 item number(s)
    prospero: str | None  # PROSPERO registration field
    path: str  # where to fill it in protocol.yaml
    required_for_lock: bool
    filled: Callable[[Protocol], bool]
    for_registration: bool = False  # provisional, see module docstring


def _primary_outcomes(p: Protocol) -> bool:
    return any(o.kind is OutcomeKind.PRIMARY for o in p.outcomes)


def _primary_effect_measures(p: Protocol) -> bool:
    primary = [o for o in p.outcomes if o.kind is OutcomeKind.PRIMARY]
    return bool(primary) and all(o.effect_measure is not None for o in primary)


def _contact(p: Protocol) -> bool:
    return any(a.contact for a in p.authors)


def _contact_email(p: Protocol) -> bool:
    return any(a.contact and _text(a.email) for a in p.authors)


def _risk_of_bias(p: Protocol) -> bool:
    # PRISMA-P 14: methods, the level (study and/or outcome), and use in synthesis.
    rob = p.risk_of_bias
    return bool(rob.tools) and _text(rob.level) and _text(rob.use_in_synthesis)


ITEMS: tuple[Item, ...] = (
    Item("Review title", "1a", "Review title", "title", True, lambda p: _text(p.title)),
    Item(
        "Registration",
        "2",
        "Registration number",
        "registration.registration_id",
        False,
        lambda p: _text(p.registration.registration_id),
    ),
    Item("Named contact", "3a", "Named contact", "authors[].contact", True, _contact),
    Item("Contact e-mail", "3a", "Named contact", "authors[].email", False, _contact_email),
    Item(
        "Review team and affiliations",
        "3a",
        "Review team members",
        "authors",
        True,
        lambda p: bool(p.authors),
    ),
    Item(
        "Review affiliation",
        None,
        "Review affiliation",
        "authors[].affiliation (named contact)",
        False,
        lambda p: any(a.contact and _text(a.affiliation) for a in p.authors),
    ),
    Item(
        "Contributions",
        "3b",
        None,
        "authors[].role",
        False,
        lambda p: bool(p.authors) and all(_text(a.role) for a in p.authors),
    ),
    Item(
        "Funding sources",
        "5a",
        "Funding source",
        "support",
        False,
        lambda p: bool(p.support.funders) or _text(p.support.sponsor),
    ),
    Item(
        "Role of funders",
        "5c",
        None,
        "support.role_of_funders",
        False,
        lambda p: _text(p.support.role_of_funders),
    ),
    Item(
        "Conflicts of interest",
        None,
        "Review conflict of interest",
        "competing_interests",
        True,
        lambda p: _text(p.competing_interests),
    ),
    Item(
        "Anticipated start date",
        None,
        "Review timeline",
        "dates.anticipated_start",
        False,
        lambda p: p.dates.anticipated_start is not None,
    ),
    Item(
        "Anticipated completion date",
        None,
        "Review timeline",
        "dates.anticipated_completion",
        False,
        lambda p: p.dates.anticipated_completion is not None,
    ),
    Item(
        "Rationale",
        "6",
        "Rationale for the review",
        "rationale",
        True,
        lambda p: _text(p.rationale),
    ),
    Item(
        "Review question",
        "7",
        "Review objectives",
        "review_question",
        True,
        lambda p: _text(p.review_question),
    ),
    Item(
        "Condition or domain",
        None,
        "Condition or domain being studied",
        "condition",
        True,
        lambda p: _text(p.condition),
    ),
    Item(
        "Population",
        "8",
        "Population",
        "pico.population.description",
        True,
        lambda p: _text(p.pico.population.description),
    ),
    Item(
        "Intervention(s)",
        "8",
        "Intervention(s) or exposure(s)",
        "pico.intervention.description",
        True,
        lambda p: _text(p.pico.intervention.description),
    ),
    Item(
        "Comparator(s)",
        "8",
        "Comparator(s) or control(s)",
        "pico.comparator.description",
        True,
        lambda p: _text(p.pico.comparator.description),
    ),
    Item(
        "Study designs",
        "8",
        "Study design",
        "pico.study_designs",
        True,
        lambda p: bool(p.pico.study_designs),
    ),
    Item(
        "Setting / context", "8", "Context", "pico.setting", False, lambda p: _text(p.pico.setting)
    ),
    Item(
        "Eligibility criteria",
        "8",
        None,
        "eligibility",
        True,
        lambda p: any(c.kind == "include" for c in p.eligibility),
    ),
    Item(
        "Information sources",
        "9",
        "Main sources that will be searched",
        "information_sources",
        True,
        lambda p: bool(p.information_sources),
    ),
    Item(
        "Draft search strategy",
        "10",
        "Link to search strategy",
        "search.draft_strategy or search.strategies",
        True,
        lambda p: _text(p.search.draft_strategy) or bool(p.search.strategies),
    ),
    Item(
        "Data management",
        "11a",
        None,
        "study_records.data_management",
        True,
        lambda p: _text(p.study_records.data_management),
    ),
    Item(
        "Selection process",
        "11b",
        "Selection process",
        "study_records.selection_process",
        True,
        lambda p: _text(p.study_records.selection_process),
    ),
    Item(
        "Data collection process",
        "11c",
        "Data extraction from published articles and reports",
        "study_records.data_collection_process",
        True,
        lambda p: _text(p.study_records.data_collection_process),
    ),
    Item("Data items", "12", None, "data_items", True, lambda p: bool(p.data_items)),
    Item("Primary outcome(s)", "13", "Main outcomes", "outcomes", True, _primary_outcomes),
    Item(
        "Effect measures for primary outcomes",
        "13",
        "Main outcomes",
        "outcomes[].effect_measure",
        True,
        _primary_effect_measures,
    ),
    Item(
        "Secondary outcome(s)",
        "13",
        "Additional outcomes",
        "outcomes",
        False,
        lambda p: any(o.kind is OutcomeKind.SECONDARY for o in p.outcomes),
    ),
    Item(
        "Risk of bias: tools, level and use in synthesis",
        "14",
        "Study risk of bias or quality assessment",
        "risk_of_bias.tools, .level, .use_in_synthesis",
        True,
        _risk_of_bias,
    ),
    Item(
        "Synthesis plan",
        "15a-b",
        "Strategy for data synthesis",
        "synthesis",
        True,
        lambda p: p.synthesis.model is not None and _text(p.synthesis.criteria_for_pooling),
    ),
    Item(
        "Subgroup / sensitivity analyses",
        "15c",
        "Strategy for data synthesis",
        "synthesis.subgroup_analyses",
        False,
        lambda p: bool(p.synthesis.subgroup_analyses or p.synthesis.sensitivity_analyses),
    ),
    Item(
        "Narrative synthesis approach",
        "15d",
        None,
        "synthesis.narrative_synthesis",
        False,
        lambda p: _text(p.synthesis.narrative_synthesis),
    ),
    Item(
        "Meta-bias(es)",
        "16",
        "Reporting bias assessment",
        "synthesis.meta_biases",
        True,
        lambda p: _text(p.synthesis.meta_biases),
    ),
    Item(
        "Certainty of evidence (GRADE)",
        "17",
        "Certainty assessment",
        "certainty",
        True,
        lambda p: _text(p.certainty.approach) and bool(p.certainty.outcomes),
    ),
    Item(
        "Language",
        None,
        "Search language restrictions",
        "review_languages",
        False,
        lambda p: bool(p.review_languages),
    ),
    Item("Country", None, "Country", "country", False, lambda p: _text(p.country)),
    Item(
        "Dissemination plans",
        None,
        None,
        "dissemination_plans",
        False,
        lambda p: _text(p.dissemination_plans),
    ),
    Item("Keywords", None, "Keywords", "keywords", False, lambda p: bool(p.keywords)),
    Item(
        "Type and method of review",
        None,
        None,
        "registration.review_type",
        False,
        lambda p: _text(p.registration.review_type),
    ),
    Item(
        "Stage of review at submission",
        None,
        "Stage of the review at this submission",
        "registration.stages_started",
        False,
        lambda p: p.registration.stages_started is not None,
    ),
)

#: PROSPERO 2025 fields that registration readiness checks: every field of the 2025
#: record layout that open-sysrev can fill from the protocol. Which of them the 2025 form
#: makes mandatory could not be verified (the form needs a login), so all are checked.
#: Left out: the registration number (assigned by PROSPERO) and items the schema cannot
#: mark as "none planned" (an empty list there may mean "none" or "not yet written").
_NOT_FOR_REGISTRATION = frozenset(
    {"Registration", "Subgroup / sensitivity analyses", "Secondary outcome(s)"}
)
ITEMS = tuple(
    replace(i, for_registration=bool(i.prospero) and i.label not in _NOT_FOR_REGISTRATION)
    for i in ITEMS
)


@dataclass(frozen=True)
class ItemStatus:
    item: Item
    filled: bool


@dataclass(frozen=True)
class CompletenessReport:
    statuses: tuple[ItemStatus, ...]
    notes: tuple[str, ...] = ()  # registration warnings

    @property
    def missing_required(self) -> list[Item]:
        return [s.item for s in self.statuses if s.item.required_for_lock and not s.filled]

    @property
    def missing_recommended(self) -> list[Item]:
        return [s.item for s in self.statuses if not s.item.required_for_lock and not s.filled]

    @property
    def ready_to_lock(self) -> bool:
        return not self.missing_required

    @property
    def missing_for_registration(self) -> list[Item]:
        """Provisional; see :data:`REGISTRATION_CAVEAT`."""
        return [s.item for s in self.statuses if s.item.for_registration and not s.filled]

    @property
    def ready_for_registration(self) -> bool:
        """Provisional; see :data:`REGISTRATION_CAVEAT`."""
        return not self.missing_for_registration and not self.registration_notes

    @property
    def registration_notes(self) -> list[str]:
        return list(self.notes)


def check_completeness(protocol: Protocol) -> CompletenessReport:
    notes: list[str] = []
    started = protocol.registration.stages_started or []
    used = list(dict.fromkeys(started + (protocol.registration.stages_completed or [])))
    old = [s for s in used if s in PRE_2025_STAGES]
    if old:
        notes.append(
            "Stage(s) use pre-2025 PROSPERO names: "
            + ", ".join(f"{s.value} (closest 2025 stage: {PRE_2025_STAGES[s].value})" for s in old)
            + ". Update registration.stages_started/stages_completed (by amendment if locked)."
        )
    if ReviewStage.DATA_EXTRACTION in started:
        notes.append(
            "Data extraction has already started. PROSPERO did not accept registrations made "
            "after data extraction began (rule of the pre-2025 form; not confirmed for the "
            "2025 system; check the current policy)."
        )
    return CompletenessReport(
        tuple(ItemStatus(i, bool(i.filled(protocol))) for i in ITEMS), tuple(notes)
    )
