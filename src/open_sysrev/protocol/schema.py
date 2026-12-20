"""Typed schema for a systematic review protocol of health interventions.

Field groups follow the PRISMA-P 2015 checklist (item numbers in comments) and the
fields of the PROSPERO registration form for intervention reviews. Most content fields
are optional so that a draft protocol can be saved and validated while it is being
written; :mod:`open_sysrev.protocol.completeness` decides what must be filled before the
protocol can be locked.

Unknown keys are rejected everywhere (``extra="forbid"``) so that a misspelt field name
is reported instead of being silently ignored.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from open_sysrev.audit.hashing import hash_value

SCHEMA_VERSION = "1"

#: IDs that screening, extraction and reporting cite (eligibility criteria, outcomes).
Identifier = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,31}$"),
]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# --- Administrative information (PRISMA-P 1-5) ---------------------------------------


class ReviewStage(StrEnum):
    """Stage of the review at submission, as PROSPERO asks for it.

    The first six values are the stages of the 2025 PROSPERO form (see
    :data:`STAGES_2025` for the wording). The four values marked pre-2025 come from the
    earlier form; they are still accepted so that protocols locked before keep their
    content hash, but the registration check flags them (see :data:`PRE_2025_STAGES`).
    """

    PILOT_WORK = "pilot_work"
    FORMAL_SEARCHING = "formal_searching"
    SCREENING = "screening"
    DATA_EXTRACTION = "data_extraction"
    RISK_OF_BIAS = "risk_of_bias"
    DATA_SYNTHESIS = "data_synthesis"
    # pre-2025 form only
    PRELIMINARY_SEARCHES = "preliminary_searches"
    PILOT_SELECTION = "pilot_selection"
    FORMAL_SCREENING = "formal_screening"
    DATA_ANALYSIS = "data_analysis"


#: The 2025 stages with PROSPERO's wording, read from the public 2025 record
#: CRD420251121029 (https://www.crd.york.ac.uk/PROSPERO/view/CRD420251121029, accessed
#: 2026-12-20). The registration help pages do not list the stages.
STAGES_2025: dict[ReviewStage, str] = {
    ReviewStage.PILOT_WORK: "Pilot work",
    ReviewStage.FORMAL_SEARCHING: "Formal searching/study identification",
    ReviewStage.SCREENING: "Screening search results against inclusion criteria",
    ReviewStage.DATA_EXTRACTION: "Data extraction or receipt of IPD",
    ReviewStage.RISK_OF_BIAS: "Risk of bias/quality assessment",
    ReviewStage.DATA_SYNTHESIS: "Data synthesis",
}

#: Pre-2025 values and the 2025 stage closest to each (a suggestion for the author to
#: check, never applied automatically: changing it is a protocol amendment).
PRE_2025_STAGES: dict[ReviewStage, ReviewStage] = {
    ReviewStage.PRELIMINARY_SEARCHES: ReviewStage.PILOT_WORK,
    ReviewStage.PILOT_SELECTION: ReviewStage.PILOT_WORK,
    ReviewStage.FORMAL_SCREENING: ReviewStage.SCREENING,
    ReviewStage.DATA_ANALYSIS: ReviewStage.DATA_SYNTHESIS,
}


class Registration(_Model):
    """PRISMA-P 2 and registry submission details."""

    registry: str | None = Field(default="PROSPERO", description="Registry name.")
    registration_id: str | None = Field(default=None, description="e.g. CRD42026000000.")
    registered_on: date | None = None
    review_type: str | None = Field(
        default=None, description="Type and method of review, e.g. 'intervention review'."
    )
    stages_started: list[ReviewStage] | None = Field(
        default=None,
        description="Stages already started at submission; [] if none, null if not stated.",
    )
    stages_completed: list[ReviewStage] | None = Field(
        default=None,
        description="Stages already completed at submission; [] if none, null if not stated.",
    )

    @model_validator(mode="after")
    def _completed_were_started(self) -> Registration:
        done = set(self.stages_completed or [])
        started = set(self.stages_started or [])
        missing = sorted(s.value for s in done - started)
        if missing:
            raise ValueError(
                "registration.stages_completed lists stage(s) not in stages_started: "
                + ", ".join(missing)
            )
        return self


class Author(_Model):
    """PRISMA-P 3a: names, affiliations and contact details of protocol authors."""

    name: Text
    affiliation: str | None = None
    email: str | None = None
    orcid: str | None = Field(default=None, pattern=r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")
    contact: bool = Field(default=False, description="True for the named contact (guarantor).")
    role: str | None = Field(default=None, description="PRISMA-P 3b: contribution.")


class Support(_Model):
    """PRISMA-P 5a-c: sources of support, sponsor and their roles."""

    funders: list[Text] = Field(default_factory=list)
    sponsor: str | None = None
    role_of_funders: str | None = None


class Dates(_Model):
    anticipated_start: date | None = None
    anticipated_completion: date | None = None

    @model_validator(mode="after")
    def _order(self) -> Dates:
        if (
            self.anticipated_start
            and self.anticipated_completion
            and self.anticipated_completion < self.anticipated_start
        ):
            raise ValueError("anticipated_completion is before anticipated_start")
        return self


# --- Question and eligibility (PRISMA-P 6-8) -----------------------------------------


class PicoElement(_Model):
    description: str | None = None
    details: list[Text] = Field(
        default_factory=list, description="Specific sub-points, e.g. doses, sub-populations."
    )


class StudyDesign(StrEnum):
    RCT = "rct"
    CLUSTER_RCT = "cluster_rct"
    CROSSOVER_RCT = "crossover_rct"
    QUASI_RCT = "quasi_rct"
    NON_RANDOMISED_CONTROLLED = "non_randomised_controlled"
    CONTROLLED_BEFORE_AFTER = "controlled_before_after"
    INTERRUPTED_TIME_SERIES = "interrupted_time_series"
    COHORT = "cohort"
    CASE_CONTROL = "case_control"
    OTHER = "other"


class Pico(_Model):
    """PICO plus study designs, setting and timing (Cochrane Handbook ch. 3)."""

    population: PicoElement = Field(default_factory=PicoElement)
    intervention: PicoElement = Field(default_factory=PicoElement)
    comparator: PicoElement = Field(default_factory=PicoElement)
    study_designs: list[StudyDesign] = Field(default_factory=list)
    study_designs_other: str | None = Field(
        default=None, description="Required when study_designs includes 'other'."
    )
    setting: str | None = None
    timing: str | None = None

    @model_validator(mode="after")
    def _other_design(self) -> Pico:
        if StudyDesign.OTHER in self.study_designs and not self.study_designs_other:
            raise ValueError("study_designs includes 'other': describe it in study_designs_other")
        return self


class CriterionKind(StrEnum):
    INCLUDE = "include"
    EXCLUDE = "exclude"


class CriterionDomain(StrEnum):
    POPULATION = "population"
    INTERVENTION = "intervention"
    COMPARATOR = "comparator"
    OUTCOME = "outcome"
    STUDY_DESIGN = "study_design"
    SETTING = "setting"
    TIMING = "timing"
    LANGUAGE = "language"
    PUBLICATION = "publication"
    OTHER = "other"


class EligibilityCriterion(_Model):
    """PRISMA-P 8. The ``id`` is what screening decisions cite as their reason."""

    id: Identifier
    kind: CriterionKind
    domain: CriterionDomain
    text: Text


# --- Sources and search (PRISMA-P 9-10) ----------------------------------------------


class SourceType(StrEnum):
    DATABASE = "database"
    TRIAL_REGISTER = "trial_register"
    GREY_LITERATURE = "grey_literature"
    REFERENCE_LISTS = "reference_lists"
    CITATION_SEARCH = "citation_search"
    CONTACT_AUTHORS = "contact_authors"
    OTHER = "other"


class InformationSource(_Model):
    name: Text
    type: SourceType
    platform: str | None = Field(default=None, description="Interface, e.g. Ovid, PubMed.")
    coverage: str | None = Field(default=None, description="Planned date coverage.")
    notes: str | None = None


class ApiConnector(StrEnum):
    """Databases open-sysrev can search directly through a public API (Phase 2)."""

    PUBMED = "pubmed"
    EUROPEPMC = "europepmc"
    OPENALEX = "openalex"
    SEMANTICSCHOLAR = "semanticscholar"
    CROSSREF = "crossref"
    CLINICALTRIALS = "clinicaltrials"


#: Parameter names that carry credentials or contact details.
_CREDENTIAL_NAME = re.compile(
    r"(?i)(api[_-]?key|^key$|token|secret|password|authori[sz]ation|e-?mail|mailto)"
)


class DatabaseStrategy(_Model):
    """One database's search exactly as it will be run (PRISMA-S items 1, 8-10).

    ``query`` is sent unchanged. open-sysrev does not translate a strategy between
    databases: write one entry per database. If ``connector`` is set, ``sysrev search
    run`` can execute it; otherwise the searcher runs it on the database's own interface
    and imports the exported results (``sysrev search import --strategy <id>``).
    """

    id: Identifier
    database: Text = Field(description="Database or register, e.g. 'MEDLINE', 'Embase'.")
    interface: str | None = Field(default=None, description="Platform, e.g. 'Ovid', 'PubMed'.")
    connector: ApiConnector | None = Field(
        default=None, description="Set to run the search through open-sysrev's API connector."
    )
    query: Text = Field(description="The full search string, exactly as it will be run.")
    parameters: dict[str, str] = Field(
        default_factory=dict,
        description="Extra API parameters for the connector, e.g. OpenAlex 'filter'.",
    )
    limits: list[Text] = Field(
        default_factory=list, description="PRISMA-S 9: date, language or other limits."
    )
    filters: list[Text] = Field(
        default_factory=list,
        description="PRISMA-S 10: published search filters used, with citation.",
    )
    notes: str | None = None

    @field_validator("parameters")
    @classmethod
    def _no_credentials(cls, value: dict[str, str]) -> dict[str, str]:
        # The protocol is shared and hashed; keys and contact e-mails belong in the user's
        # search configuration (see docs/user-guide/search-and-dedup.md), never here.
        found = sorted(k for k in value if _CREDENTIAL_NAME.search(k))
        if found:
            raise ValueError(
                "parameters must not hold credentials or contact details ("
                + ", ".join(found)
                + "); set them in the search configuration instead"
            )
        return value


class SearchStrategy(_Model):
    """PRISMA-P 10 (draft strategy) and the per-database strategies that will be run.

    ``draft_database``/``draft_strategy`` satisfy PRISMA-P item 10 on their own.
    ``strategies`` holds the final search string for every database; each executed or
    imported search is logged separately by the search stage.
    """

    draft_database: str | None = None
    draft_strategy: str | None = None
    limits: list[Text] = Field(default_factory=list, description="Date, language, other limits.")
    peer_review: str | None = Field(default=None, description="e.g. PRESS 2015 peer review.")
    strategies: list[DatabaseStrategy] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> SearchStrategy:
        ids = [s.id for s in self.strategies]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"search.strategies: duplicate id(s) {', '.join(duplicates)}")
        return self

    def strategy(self, strategy_id: str) -> DatabaseStrategy | None:
        return next((s for s in self.strategies if s.id == strategy_id), None)


# --- Data (PRISMA-P 11-13) -----------------------------------------------------------


class StudyRecords(_Model):
    data_management: str | None = None  # 11a
    selection_process: str | None = None  # 11b
    data_collection_process: str | None = None  # 11c


class OutcomeKind(StrEnum):
    PRIMARY = "primary"
    SECONDARY = "secondary"


class EffectMeasure(StrEnum):
    RISK_RATIO = "risk_ratio"
    ODDS_RATIO = "odds_ratio"
    RISK_DIFFERENCE = "risk_difference"
    MEAN_DIFFERENCE = "mean_difference"
    STANDARDISED_MEAN_DIFFERENCE = "standardised_mean_difference"
    HAZARD_RATIO = "hazard_ratio"
    RATE_RATIO = "rate_ratio"
    OTHER = "other"


class Outcome(_Model):
    """PRISMA-P 13: outcomes, prioritisation, time points and effect measures."""

    id: Identifier
    name: Text
    kind: OutcomeKind
    description: str | None = None
    time_points: list[Text] = Field(default_factory=list)
    effect_measure: EffectMeasure | None = None
    effect_measure_other: str | None = None

    @model_validator(mode="after")
    def _other_measure(self) -> Outcome:
        if self.effect_measure is EffectMeasure.OTHER and not self.effect_measure_other:
            raise ValueError("effect_measure is 'other': describe it in effect_measure_other")
        return self


# --- Appraisal, synthesis, certainty (PRISMA-P 14-17) --------------------------------


class RobTool(StrEnum):
    ROB2 = "rob2"
    ROBINS_I = "robins_i"
    OTHER = "other"


class RobToolPlan(_Model):
    tool: RobTool
    version: str | None = Field(default=None, description="Tool version, e.g. 'V2' for ROBINS-I.")
    name: str | None = Field(default=None, description="Required when tool is 'other'.")
    applies_to: list[StudyDesign] = Field(default_factory=list)

    @model_validator(mode="after")
    def _other_tool(self) -> RobToolPlan:
        if self.tool is RobTool.OTHER and not self.name:
            raise ValueError("tool is 'other': give its name")
        return self


class RiskOfBiasPlan(_Model):
    """PRISMA-P 14."""

    tools: list[RobToolPlan] = Field(default_factory=list)
    level: str | None = Field(default=None, description="e.g. 'outcome' or 'study'.")
    process: str | None = Field(default=None, description="Who assesses, independently, how.")
    use_in_synthesis: str | None = None


class SynthesisModel(StrEnum):
    RANDOM_EFFECTS = "random_effects"
    FIXED_EFFECT = "fixed_effect"
    NO_META_ANALYSIS = "no_meta_analysis"


class SynthesisPlan(_Model):
    """PRISMA-P 15a-d. Defaults follow docs/METHODOLOGY.md."""

    criteria_for_pooling: str | None = None  # 15a
    model: SynthesisModel | None = None  # 15b
    tau2_estimator: str | None = "REML"
    ci_method: str | None = "hartung_knapp"
    heterogeneity: str | None = None
    subgroup_analyses: list[Text] = Field(default_factory=list)  # 15c
    sensitivity_analyses: list[Text] = Field(default_factory=list)  # 15c
    narrative_synthesis: str | None = Field(default=None, description="15d: SWiM approach.")
    meta_biases: str | None = Field(default=None, description="PRISMA-P 16.")


class CertaintyPlan(_Model):
    """PRISMA-P 17."""

    approach: str | None = "GRADE"
    outcomes: list[Identifier] = Field(
        default_factory=list, description="Outcome ids to include in Summary of Findings."
    )
    notes: str | None = None


# --- Lock and amendments ------------------------------------------------------------


class LockInfo(_Model):
    locked_at: datetime
    locked_by: Text
    content_hash: str = Field(pattern=_SHA256.pattern)


class Amendment(_Model):
    """A dated, justified change to a locked protocol (PRISMA-P 4)."""

    version: int = Field(ge=2, description="Protocol version this amendment creates.")
    when: datetime = Field(description="When the amendment was recorded (UTC).")
    author: Text
    what: Text = Field(description="What changed.")
    why: Text = Field(description="Why it changed.")
    changed_fields: list[str] = Field(default_factory=list)
    previous_hash: str = Field(pattern=_SHA256.pattern)
    new_hash: str = Field(pattern=_SHA256.pattern)


# --- Root ----------------------------------------------------------------------------


class Protocol(_Model):
    """A systematic review protocol. See docs/user-guide/protocol-and-audit.md."""

    schema_version: str = SCHEMA_VERSION

    # PRISMA-P 1-5 and PROSPERO administrative fields
    title: str | None = None
    is_update: bool = False  # 1b
    registration: Registration = Field(default_factory=Registration)
    authors: list[Author] = Field(default_factory=list)
    support: Support = Field(default_factory=Support)
    competing_interests: str | None = None
    dates: Dates = Field(default_factory=Dates)
    review_languages: list[Text] = Field(default_factory=lambda: ["English"])
    country: str | None = None
    keywords: list[Text] = Field(default_factory=list)
    dissemination_plans: str | None = None

    # PRISMA-P 6-8
    condition: str | None = Field(default=None, description="Condition or domain studied.")
    rationale: str | None = None
    review_question: str | None = None
    pico: Pico = Field(default_factory=Pico)
    eligibility: list[EligibilityCriterion] = Field(default_factory=list)

    # PRISMA-P 9-13
    information_sources: list[InformationSource] = Field(default_factory=list)
    search: SearchStrategy = Field(default_factory=SearchStrategy)
    study_records: StudyRecords = Field(default_factory=StudyRecords)
    data_items: list[Text] = Field(default_factory=list)
    outcomes: list[Outcome] = Field(default_factory=list)

    # PRISMA-P 14-17
    risk_of_bias: RiskOfBiasPlan = Field(default_factory=RiskOfBiasPlan)
    synthesis: SynthesisPlan = Field(default_factory=SynthesisPlan)
    certainty: CertaintyPlan = Field(default_factory=CertaintyPlan)

    # Managed by `sysrev protocol lock|amend`; do not edit by hand.
    lock: LockInfo | None = None
    amendments: list[Amendment] = Field(default_factory=list)

    @model_validator(mode="after")
    def _cross_checks(self) -> Protocol:
        problems: list[str] = []
        for label, ids in (
            ("eligibility", [c.id for c in self.eligibility]),
            ("outcomes", [o.id for o in self.outcomes]),
        ):
            duplicates = sorted({i for i in ids if ids.count(i) > 1})
            if duplicates:
                problems.append(f"{label}: duplicate id(s) {', '.join(duplicates)}")
        outcome_ids = {o.id for o in self.outcomes}
        unknown = [i for i in self.certainty.outcomes if i not in outcome_ids]
        if unknown:
            problems.append(f"certainty.outcomes: unknown outcome id(s) {', '.join(unknown)}")
        contacts = [a.name for a in self.authors if a.contact]
        if len(contacts) > 1:
            problems.append(f"authors: only one named contact allowed, found {len(contacts)}")
        if self.schema_version != SCHEMA_VERSION:
            problems.append(
                f"schema_version {self.schema_version!r} is not supported "
                f"(this version of open-sysrev reads {SCHEMA_VERSION!r})"
            )
        if self.amendments and self.lock is None:
            problems.append("amendments are present but the protocol has no lock")
        if problems:
            raise ValueError("; ".join(problems))
        return self

    # -- hashing ----------------------------------------------------------------------

    def content(self) -> dict[str, Any]:
        """The scientific content: everything except the lock and amendment records.

        ``search.strategies`` (added in Phase 2) is left out while it is empty, so a
        protocol locked before that field existed keeps the same content hash.
        """
        data = self.model_dump(mode="json", exclude={"lock", "amendments"})
        if not data["search"]["strategies"]:
            del data["search"]["strategies"]
        return data

    def content_hash(self) -> str:
        """SHA-256 of the canonical JSON of :meth:`content`.

        Independent of YAML formatting, key order and comments.
        """
        return hash_value(self.content())

    @property
    def version(self) -> int:
        """0 if unlocked, 1 once locked, +1 per amendment."""
        if self.lock is None:
            return 0
        return 1 + len(self.amendments)

    @property
    def expected_hash(self) -> str | None:
        """The content hash the protocol must have, given its lock and amendments."""
        if self.lock is None:
            return None
        if self.amendments:
            return self.amendments[-1].new_hash
        return self.lock.content_hash
