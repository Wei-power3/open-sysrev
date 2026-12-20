"""PRESS 2015 peer-review worksheet for a human reviewer.

PRESS 2015 (McGowan et al., J Clin Epidemiol 2016;75:40-46,
doi:10.1016/j.jclinepi.2016.01.021) retains six elements for peer review of electronic
search strategies: translation of the research question; Boolean and proximity
operators; subject headings; text word search; spelling, syntax and line numbers; and
limits and filters (element names as listed in the article's abstract, checked against
PubMed record 27005575 on 2026-12-20).

The worksheet lays out the review question, eligibility criteria and every strategy with
space for the reviewer's comments under each element. The tool adds only the mechanical
findings of :mod:`open_sysrev.search.syntax` as notes. It never marks a search as
approved: the reviewer's verdict is recorded by a person (``sysrev search declare 14``).
The official PRESS 2015 Evidence-Based Checklist and Guideline Assessment Form are in the
article; this worksheet follows their six elements but is not a copy of those forms.
"""

from __future__ import annotations

from open_sysrev.protocol.schema import Protocol
from open_sysrev.search.syntax import check_query

PRESS_CITATION = (
    "McGowan J, Sampson M, Salzwedel DM, Cogo E, Foerster V, Lefebvre C. PRESS Peer Review "
    "of Electronic Search Strategies: 2015 Guideline Statement. J Clin Epidemiol. "
    "2016;75:40-46. doi:10.1016/j.jclinepi.2016.01.021"
)

ELEMENTS: tuple[str, ...] = (
    "Translation of the research question",
    "Boolean and proximity operators",
    "Subject headings",
    "Text word search",
    "Spelling, syntax and line numbers",
    "Limits and filters",
)


def press_worksheet(protocol: Protocol) -> str:
    out = [
        f"# PRESS 2015 peer-review worksheet: {protocol.title or 'Untitled review'}",
        "",
        f"- Protocol version {protocol.version}, hash `{protocol.content_hash()}`",
        f"- Strategies to review: {len(protocol.search.strategies)}",
        "",
        "> For a human peer reviewer, ideally an information specialist who did not write the",
        "> search. open-sysrev does not approve searches. The automated notes below only flag",
        "> mechanical slips; they are not a judgement on the search's quality.",
        "",
        "## Review question and eligibility",
        "",
        f"**Question:** {protocol.review_question or '_not stated_'}",
        "",
        f"- Population: {protocol.pico.population.description or '_not stated_'}",
        f"- Intervention: {protocol.pico.intervention.description or '_not stated_'}",
        f"- Comparator: {protocol.pico.comparator.description or '_not stated_'}",
        "- Study designs: "
        + (
            ", ".join(d.value.replace("_", " ") for d in protocol.pico.study_designs)
            or "_not stated_"
        ),
        "",
    ]
    out += [f"- **{c.id}** ({c.kind.value}): {c.text}" for c in protocol.eligibility]
    out.append("")
    if not protocol.search.strategies:
        out += ["_No strategies in `search.strategies` yet._", ""]
    for s in protocol.search.strategies:
        out += [
            f"## Strategy {s.id}: {s.database}" + (f" via {s.interface}" if s.interface else ""),
            "",
        ]
        out += ["```text", s.query, "```", ""]
        if s.parameters:
            out.append(
                "Parameters: " + ", ".join(f"`{k}={v}`" for k, v in sorted(s.parameters.items()))
            )
        out.append("Limits: " + ("; ".join(s.limits) if s.limits else "none stated"))
        out.append("Filters: " + ("; ".join(s.filters) if s.filters else "none stated"))
        out.append("")
        findings = check_query(s.query, dialect=s.connector.value if s.connector else None)
        out += ["**Automated syntax notes (not a review):**", ""]
        out += [f"- {f}" for f in findings] or ["- none found"]
        out.append("")
        for number, element in enumerate(ELEMENTS, start=1):
            out += [
                f"### {number}. {element}",
                "",
                "- [ ] No revision needed  - [ ] Revision suggested  - [ ] Revision required",
                "",
                "Comments:",
                "",
                "",
            ]
    out += [
        "## Overall assessment (reviewer)",
        "",
        "- [ ] Accept  - [ ] Revisions suggested  - [ ] Revisions required",
        "",
        "Reviewer name: ____________  Date: ____________",
        "",
        "Record the outcome in the audit log with "
        '`sysrev search declare 14 --status met --text "<who reviewed, how, outcome>"`.',
        "",
        "## Reference",
        "",
        PRESS_CITATION,
        "",
    ]
    return "\n".join(out)
