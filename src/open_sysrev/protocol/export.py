"""PROSPERO-style Markdown export.

The export is a drafting aid for registration: it lists each PROSPERO field with its
content from the protocol, and marks fields that are still missing. open-sysrev does not
submit anything to PROSPERO.

PROSPERO moved to a new system with a revised form on 24 February 2025. Sections and
field names here follow the 2025 record layout as displayed in a public record
(https://www.crd.york.ac.uk/PROSPERO/view/CRD420251121029, accessed 2026-12-20). Which
fields the 2025 form makes mandatory, and the exact wording and order of the form's own
questions, are not verified (the form is shown only after login). Fields the protocol does
not hold are listed as such, not as missing. Registration readiness is reported
separately from, and only provisionally, unlike, lock readiness.
"""

from __future__ import annotations

from collections.abc import Callable

from open_sysrev.protocol.completeness import REGISTRATION_CAVEAT, check_completeness
from open_sysrev.protocol.schema import (
    PRE_2025_STAGES,
    STAGES_2025,
    CriterionDomain,
    CriterionKind,
    Outcome,
    OutcomeKind,
    PicoElement,
    Protocol,
    ReviewStage,
    SourceType,
)

_MISSING = "_Missing._"


def _element(element: PicoElement) -> str:
    parts = [element.description or ""]
    parts += [f"- {d}" for d in element.details]
    return "\n".join(p for p in parts if p).strip()


def _outcomes(protocol: Protocol, kind: OutcomeKind) -> str:
    lines = []
    for o in protocol.outcomes:
        if o.kind is not kind:
            continue
        line = f"- **{o.id}: {o.name}**"
        if o.description:
            line += f": {o.description}"
        extras = []
        if o.time_points:
            extras.append("time points: " + ", ".join(o.time_points))
        if o.effect_measure:
            extras.append("effect measure: " + _measure(o))
        if extras:
            line += f" ({'; '.join(extras)})"
        lines.append(line)
    return "\n".join(lines)


def _measure(o: Outcome) -> str:
    if o.effect_measure is None:
        return ""
    if o.effect_measure_other:
        return o.effect_measure_other
    return o.effect_measure.value.replace("_", " ")


def _team(protocol: Protocol) -> str:
    rows = []
    for a in protocol.authors:
        line = f"- {a.name}"
        if a.affiliation:
            line += f", {a.affiliation}"
        if a.contact:
            line += " (named contact)"
        rows.append(line)
    return "\n".join(rows)


def _rob(protocol: Protocol) -> str:
    plan = protocol.risk_of_bias
    lines = []
    for t in plan.tools:
        name = t.name or {"rob2": "RoB 2", "robins_i": "ROBINS-I"}.get(t.tool.value, t.tool.value)
        if t.version:
            name += f" ({t.version})"
        if t.applies_to:
            name += " for " + ", ".join(d.value.replace("_", " ") for d in t.applies_to)
        lines.append(f"- {name}")
    if plan.process:
        lines.append(plan.process)
    return "\n".join(lines)


def _synthesis(protocol: Protocol) -> str:
    s = protocol.synthesis
    lines = []
    if s.criteria_for_pooling:
        lines.append(s.criteria_for_pooling)
    if s.model:
        model = s.model.value.replace("_", " ")
        detail = [x for x in (s.tau2_estimator, s.ci_method) if x]
        if detail and s.model.value == "random_effects":
            model += f" (τ²: {s.tau2_estimator}; CI: {s.ci_method})"
        lines.append(f"Model: {model}.")
    if s.heterogeneity:
        lines.append(f"Heterogeneity: {s.heterogeneity}")
    if s.narrative_synthesis:
        lines.append(f"Narrative synthesis: {s.narrative_synthesis}")
    if protocol.certainty.approach:
        lines.append(f"Certainty of evidence: {protocol.certainty.approach}.")
    return "\n".join(lines)


def _subgroups(protocol: Protocol) -> str:
    s = protocol.synthesis
    lines = [f"- Subgroup: {x}" for x in s.subgroup_analyses]
    lines += [f"- Sensitivity: {x}" for x in s.sensitivity_analyses]
    return "\n".join(lines)


def _funding(protocol: Protocol) -> str:
    parts = list(protocol.support.funders)
    if protocol.support.sponsor:
        parts.append(f"Sponsor: {protocol.support.sponsor}")
    return "; ".join(parts)


def _stages(protocol: Protocol) -> str:
    reg = protocol.registration
    if reg.stages_started is None:
        return ""
    started = set(reg.stages_started)
    done = set(reg.stages_completed or [])
    rows = ["| Stage | Started | Completed |", "|---|---|---|"]
    for stage, name in STAGES_2025.items():
        rows.append(
            f"| {name} | {'Yes' if stage in started else 'No'} "
            f"| {'Yes' if stage in done else 'No'} |"
        )
    old = [s for s in ReviewStage if s in PRE_2025_STAGES and (s in started or s in done)]
    if old:
        rows += [
            "",
            "Pre-2025 stage names in the protocol (update them before registering): "
            + ", ".join(
                f"{s.value} (closest 2025 stage: {STAGES_2025[PRE_2025_STAGES[s]]})" for s in old
            )
            + ".",
        ]
    return "\n".join(rows)


def _contact(protocol: Protocol) -> str:
    for a in protocol.authors:
        if a.contact:
            text = a.name + (f" ({a.email})" if a.email else "")
            return text + " (review guarantor and contact)"
    return ""


def _designs(protocol: Protocol) -> str:
    text = ", ".join(d.value.replace("_", " ") for d in protocol.pico.study_designs)
    if protocol.pico.study_designs_other:
        text += f" ({protocol.pico.study_designs_other})"
    return text


def _eligibility_for(protocol: Protocol, *domains: CriterionDomain) -> str:
    lines = []
    for kind, label in ((CriterionKind.INCLUDE, "Included"), (CriterionKind.EXCLUDE, "Excluded")):
        items = [
            f"- {c.id}: {c.text}"
            for c in protocol.eligibility
            if c.kind is kind and c.domain in domains
        ]
        if items:
            lines += [f"{label}:", *items]
    return "\n".join(lines)


def _with_criteria(text: str, criteria: str) -> str:
    return "\n\n".join(x for x in (text, criteria) if x)


def _main_sources(protocol: Protocol) -> str:
    keep = {SourceType.DATABASE, SourceType.TRIAL_REGISTER}
    lines = []
    for s in protocol.information_sources:
        if s.type not in keep:
            continue
        line = f"- {s.name} ({s.type.value.replace('_', ' ')})"
        if s.platform:
            line += f" via {s.platform}"
        if s.coverage:
            line += f"; coverage: {s.coverage}"
        lines.append(line)
    return "\n".join(lines)


def _other_methods(protocol: Protocol) -> str:
    skip = {SourceType.DATABASE, SourceType.TRIAL_REGISTER}
    return "\n".join(
        f"- {s.name} ({s.type.value.replace('_', ' ')})" + (f": {s.notes}" if s.notes else "")
        for s in protocol.information_sources
        if s.type not in skip
    )


def _strategy_text(protocol: Protocol) -> str:
    parts = []
    if protocol.search.draft_strategy:
        label = protocol.search.draft_database or "draft"
        parts.append(f"Draft strategy ({label}):\n\n{protocol.search.draft_strategy}")
    for st in protocol.search.strategies:
        parts.append(f"{st.database} ({st.id}):\n\n{st.query}")
    return "\n\n".join(parts)


def _timeline(protocol: Protocol) -> str:
    d = protocol.dates
    if not (d.anticipated_start or d.anticipated_completion):
        return ""
    return f"Start date: {d.anticipated_start or 'not stated'}. End date: " + (
        f"{d.anticipated_completion or 'not stated'}."
    )


def _review_affiliation(protocol: Protocol) -> str:
    return next((a.affiliation or "" for a in protocol.authors if a.contact), "")


def _certainty(protocol: Protocol) -> str:
    c = protocol.certainty
    if not c.approach:
        return ""
    text = f"Approach: {c.approach}."
    if c.outcomes:
        text += " Outcomes: " + ", ".join(c.outcomes) + "."
    return text + (f" {c.notes}" if c.notes else "")


def _synthesis_all(protocol: Protocol) -> str:
    return "\n\n".join(x for x in (_synthesis(protocol), _subgroups(protocol)) if x)


#: Text shown for 2025 fields that the protocol does not hold.
NOT_HELD = "_Not held in the open-sysrev protocol: complete this on the PROSPERO form._"

#: (section, PROSPERO 2025 field, extractor or None if not held in the protocol). Sections
#: and field names follow the 2025 record layout as displayed in a public PROSPERO record
#: (CRD420251121029, accessed 2026-12-20). Field order within the live form, and which
#: fields are mandatory, are not verified.
_BASIC = "Review title and basic details"
_ELIG = "Eligibility criteria"
_SEARCH = "Searching and screening"
_DATA = "Data collection process"
_TEAM = "Review affiliation, funding and peer review"
_OTHER_DOMAINS = (
    CriterionDomain.OUTCOME,
    CriterionDomain.TIMING,
    CriterionDomain.LANGUAGE,
    CriterionDomain.PUBLICATION,
    CriterionDomain.OTHER,
)


def _pico_field(attr: str, domain: CriterionDomain) -> Callable[[Protocol], str]:
    def extract(p: Protocol) -> str:
        element: PicoElement = getattr(p.pico, attr)
        return _with_criteria(_element(element), _eligibility_for(p, domain))

    return extract


def _design_field(p: Protocol) -> str:
    return _with_criteria(_designs(p), _eligibility_for(p, CriterionDomain.STUDY_DESIGN))


def _context_field(p: Protocol) -> str:
    return _with_criteria(p.pico.setting or "", _eligibility_for(p, CriterionDomain.SETTING))


def _extraction(p: Protocol) -> str:
    return p.study_records.data_collection_process or ""


def _other_criteria(p: Protocol) -> str:
    return _eligibility_for(p, *_OTHER_DOMAINS)


FIELDS: tuple[tuple[str, str, Callable[[Protocol], str] | None], ...] = (
    (_BASIC, "Review title", lambda p: p.title or ""),
    (_BASIC, "Condition or domain being studied", lambda p: p.condition or ""),
    (_BASIC, "Rationale for the review", lambda p: p.rationale or ""),
    (_BASIC, "Review objectives", lambda p: p.review_question or ""),
    (_BASIC, "Keywords", lambda p: ", ".join(p.keywords)),
    (_BASIC, "Country", lambda p: p.country or ""),
    (_ELIG, "Population", _pico_field("population", CriterionDomain.POPULATION)),
    (
        _ELIG,
        "Intervention(s) or exposure(s)",
        _pico_field("intervention", CriterionDomain.INTERVENTION),
    ),
    (_ELIG, "Comparator(s) or control(s)", _pico_field("comparator", CriterionDomain.COMPARATOR)),
    (_ELIG, "Study design", _design_field),
    (_ELIG, "Context", _context_field),
    (_ELIG, "Other eligibility criteria (not a PROSPERO field)", _other_criteria),
    ("Timeline of the review", "Review timeline", _timeline),
    ("Availability of full protocol", "Availability of full protocol", None),
    (_SEARCH, "Search for unpublished studies", None),
    (_SEARCH, "Main sources that will be searched", _main_sources),
    (_SEARCH, "Other important or specialist databases that will be searched", None),
    (_SEARCH, "Search language restrictions", lambda p: ", ".join(p.review_languages)),
    (_SEARCH, "Search date restrictions", lambda p: "; ".join(p.search.limits)),
    (_SEARCH, "Other methods of identifying studies", _other_methods),
    (_SEARCH, "Link to search strategy", _strategy_text),
    (_SEARCH, "Selection process", lambda p: p.study_records.selection_process or ""),
    (_SEARCH, "Other relevant information about searching and screening", None),
    (_DATA, "Data extraction from published articles and reports", _extraction),
    (_DATA, "Study risk of bias or quality assessment", _rob),
    (_DATA, "Reporting bias assessment", lambda p: p.synthesis.meta_biases or ""),
    (_DATA, "Certainty assessment", _certainty),
    ("Outcomes to be analysed", "Main outcomes", lambda p: _outcomes(p, OutcomeKind.PRIMARY)),
    (
        "Outcomes to be analysed",
        "Additional outcomes",
        lambda p: _outcomes(p, OutcomeKind.SECONDARY),
    ),
    ("Planned data synthesis", "Strategy for data synthesis", _synthesis_all),
    ("Current review stage", "Stage of the review at this submission", _stages),
    ("Current review stage", "Review status", None),
    ("Current review stage", "Publication of review results", None),
    (_TEAM, "Review team members", _team),
    (_TEAM, "Named contact", _contact),
    (_TEAM, "Review affiliation", _review_affiliation),
    (_TEAM, "Funding source", _funding),
    (_TEAM, "Peer review", None),
    (
        "Additional information",
        "Review conflict of interest",
        lambda p: p.competing_interests or "",
    ),
    ("Additional information", "Medical Subject Headings", None),
    ("Similar reviews", "Check for similar records already in PROSPERO", None),
)


def export_prospero_markdown(protocol: Protocol) -> str:
    """Render the protocol as PROSPERO-style Markdown with a filled/missing summary."""
    rendered = [
        (section, name, None if extract is None else extract(protocol).strip())
        for section, name, extract in FIELDS
    ]
    report = check_completeness(protocol)
    held = [text for _, _, text in rendered if text is not None]
    filled = sum(1 for text in held if text)
    status = "locked" if protocol.lock else "draft (not locked)"
    out: list[str] = [
        f"# PROSPERO registration draft: {protocol.title or 'Untitled review'}",
        "",
        f"- Protocol status: {status}, version {protocol.version}",
        f"- Protocol content hash: `{protocol.content_hash()}`",
        f"- PROSPERO 2025 fields filled from the protocol: {filled} of {len(held)} "
        f"({len(rendered) - len(held)} more are completed on the PROSPERO form)",
        "- Lock readiness (open-sysrev's PRISMA-P gate): "
        + ("ready" if report.ready_to_lock else f"{len(report.missing_required)} item(s) missing"),
        "- Registration readiness ("
        + REGISTRATION_CAVEAT
        + "): "
        + (
            "no missing fields found"
            if report.ready_for_registration
            else f"{len(report.missing_for_registration)} field(s) missing"
            + (", see notes" if report.registration_notes else "")
        ),
        "",
        "> Drafting aid generated by open-sysrev. It is not a submission. Sections and field",
        "> names follow the 2025 PROSPERO record layout; which fields are mandatory on the",
        "> 2025 form is not verified: compare with the live form before registering. A named",
        "> guarantor must approve the record, and every team member must confirm their",
        "> participation, before PROSPERO publishes it.",
        "",
        "## Field status",
        "",
        "| Section | PROSPERO field | Status |",
        "|---|---|---|",
    ]
    for section, name, text in rendered:
        state = "On the PROSPERO form" if text is None else ("Filled" if text else "**Missing**")
        out.append(f"| {section} | {name} | {state} |")
    out += ["", "## Fields", ""]
    current = None
    for section, name, text in rendered:
        if section != current:
            current = section
            out += [f"### {section}", ""]
        out += [f"#### {name}", "", NOT_HELD if text is None else (text or _MISSING), ""]

    out += ["## Registration readiness (provisional)", "", f"_{REGISTRATION_CAVEAT}._", ""]
    if report.missing_for_registration or report.registration_notes:
        out += [f"- Missing: {i.prospero} (`{i.path}`)" for i in report.missing_for_registration]
        out += [f"- Note: {n}" for n in report.registration_notes]
    else:
        out.append("No missing fields found.")
    out.append("")

    out += ["## PRISMA-P items still missing", ""]
    missing = report.missing_required + report.missing_recommended
    if missing:
        for item in missing:
            need = "required to lock" if item.required_for_lock else "recommended"
            ref = f"PRISMA-P {item.prisma_p}" if item.prisma_p else "registration"
            out.append(f"- {item.label} ({ref}; `{item.path}`; {need})")
    else:
        out.append("None.")
    out.append("")

    if protocol.amendments:
        out += ["## Amendments", "", "| Version | Date (UTC) | What | Why |", "|---|---|---|---|"]
        for a in protocol.amendments:
            out.append(f"| {a.version} | {a.when:%Y-%m-%d} | {_cell(a.what)} | {_cell(a.why)} |")
        out.append("")
    return "\n".join(out)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
