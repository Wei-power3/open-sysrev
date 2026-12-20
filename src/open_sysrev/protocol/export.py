"""PROSPERO-style Markdown export.

The export is a drafting aid for registration: it lists each PROSPERO field with its
content from the protocol, and marks fields that are still missing. open-sysrev does not
submit anything to PROSPERO.

PROSPERO revised its registration form in 2025. Field names, order and which fields are
mandatory here follow the pre-2025 form and have not been verified against the revised
one; the export says so, and reports registration readiness separately from (and only
provisionally, unlike) lock readiness.
"""

from __future__ import annotations

from collections.abc import Callable

from open_sysrev.protocol.completeness import REGISTRATION_CAVEAT, check_completeness
from open_sysrev.protocol.schema import Outcome, OutcomeKind, PicoElement, Protocol, ReviewStage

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


def _searches(protocol: Protocol) -> str:
    lines = []
    for s in protocol.information_sources:
        line = f"- {s.name} ({s.type.value.replace('_', ' ')})"
        if s.platform:
            line += f" via {s.platform}"
        if s.coverage:
            line += f"; coverage: {s.coverage}"
        lines.append(line)
    if protocol.search.limits:
        lines.append("Limits: " + "; ".join(protocol.search.limits))
    return "\n".join(lines)


def _eligibility(protocol: Protocol) -> str:
    return "\n".join(
        f"- **{c.id}** ({c.kind.value}, {c.domain.value.replace('_', ' ')}): {c.text}"
        for c in protocol.eligibility
    )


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
    for stage in ReviewStage:
        name = stage.value.replace("_", " ").capitalize()
        rows.append(
            f"| {name} | {'Yes' if stage in started else 'No'} "
            f"| {'Yes' if stage in done else 'No'} |"
        )
    return "\n".join(rows)


def _contact_email(protocol: Protocol) -> str:
    return next((a.email or "" for a in protocol.authors if a.contact), "")


#: (PROSPERO field, extractor). Order follows the PROSPERO form.
FIELDS: tuple[tuple[str, Callable[[Protocol], str]], ...] = (
    ("Review title", lambda p: p.title or ""),
    ("Anticipated or actual start date", lambda p: str(p.dates.anticipated_start or "")),
    ("Anticipated completion date", lambda p: str(p.dates.anticipated_completion or "")),
    ("Stage of review at time of submission", _stages),
    ("Named contact", lambda p: next((a.name for a in p.authors if a.contact), "")),
    ("Named contact email", _contact_email),
    ("Review team members and their organisational affiliations", _team),
    ("Funding sources/sponsors", _funding),
    ("Conflicts of interest", lambda p: p.competing_interests or ""),
    ("Review question", lambda p: p.review_question or ""),
    ("Searches", _searches),
    ("Search strategy (draft)", lambda p: p.search.draft_strategy or ""),
    ("Condition or domain being studied", lambda p: p.condition or ""),
    ("Participants/population", lambda p: _element(p.pico.population)),
    ("Intervention(s), exposure(s)", lambda p: _element(p.pico.intervention)),
    ("Comparator(s)/control", lambda p: _element(p.pico.comparator)),
    (
        "Types of study to be included",
        lambda p: (
            ", ".join(d.value.replace("_", " ") for d in p.pico.study_designs)
            + (f" ({p.pico.study_designs_other})" if p.pico.study_designs_other else "")
        ),
    ),
    ("Context", lambda p: p.pico.setting or ""),
    ("Eligibility criteria", _eligibility),
    ("Main outcome(s)", lambda p: _outcomes(p, OutcomeKind.PRIMARY)),
    ("Additional outcome(s)", lambda p: _outcomes(p, OutcomeKind.SECONDARY)),
    (
        "Data extraction (selection and coding)",
        lambda p: "\n\n".join(
            x
            for x in (p.study_records.selection_process, p.study_records.data_collection_process)
            if x
        ),
    ),
    ("Risk of bias (quality) assessment", _rob),
    ("Strategy for data synthesis", _synthesis),
    ("Analysis of subgroups or subsets", _subgroups),
    ("Type and method of review", lambda p: p.registration.review_type or ""),
    ("Language", lambda p: ", ".join(p.review_languages)),
    ("Country", lambda p: p.country or ""),
    ("Dissemination plans", lambda p: p.dissemination_plans or ""),
    ("Keywords", lambda p: ", ".join(p.keywords)),
)


def export_prospero_markdown(protocol: Protocol) -> str:
    """Render the protocol as PROSPERO-style Markdown with a filled/missing summary."""
    rendered = [(name, extract(protocol).strip()) for name, extract in FIELDS]
    report = check_completeness(protocol)
    filled = sum(1 for _, text in rendered if text)
    status = "locked" if protocol.lock else "draft (not locked)"
    out: list[str] = [
        f"# PROSPERO registration draft: {protocol.title or 'Untitled review'}",
        "",
        f"- Protocol status: {status}, version {protocol.version}",
        f"- Protocol content hash: `{protocol.content_hash()}`",
        f"- PROSPERO fields filled: {filled} of {len(rendered)}",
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
        "> Drafting aid generated by open-sysrev. It is not a submission. Field names and",
        "> requirements follow the pre-2025 PROSPERO form and have not been checked against",
        "> the 2025 revision: compare with the live form before registering.",
        "",
        "## Field status",
        "",
        "| PROSPERO field | Status |",
        "|---|---|",
    ]
    out += [f"| {name} | {'Filled' if text else '**Missing**'} |" for name, text in rendered]
    out += ["", "## Fields", ""]
    for name, text in rendered:
        out += [f"### {name}", "", text or _MISSING, ""]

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
            ref = f"PRISMA-P {item.prisma_p}" if item.prisma_p else "PROSPERO"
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
