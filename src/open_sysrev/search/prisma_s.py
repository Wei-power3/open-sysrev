"""PRISMA-S checklist report generated from the search log.

PRISMA-S has 16 items (Rethlefsen et al., Syst Rev 2021;10:39,
doi:10.1186/s13643-020-01542-z). The item names and texts below are quoted from the
checklist in that article, which is published under a Creative Commons Attribution 4.0
licence (checked against the Europe PMC full text, PMC7839230, on 2026-12-20).

Each item is reported as **met**, **unmet** or **not applicable**:

* Items the tool can see in the audit log (databases and platforms, full strategies,
  dates, record counts, deduplication) are assessed from it.
* Items about work done outside the tool (browsing, citation searching, contacting
  authors, prior work, peer review, ...) can only be *declared* by a person with
  ``sysrev search declare <item> --status met|not_applicable --text "..."``. Each
  declaration is an audit event; the latest one for an item counts. Until declared, the
  item is unmet. The tool never marks such an item met on its own.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum

from open_sysrev.audit import AuditEvent
from open_sysrev.protocol.schema import Protocol, SourceType
from open_sysrev.search.log import SearchLogEntry

PRISMA_S_CITATION = (
    "Rethlefsen ML, Kirtley S, Waffenschmidt S, Ayala AP, Moher D, Page MJ, Koffel JB; "
    "PRISMA-S Group. PRISMA-S: an extension to the PRISMA Statement for Reporting Literature "
    "Searches in Systematic Reviews. Syst Rev. 2021;10:39. doi:10.1186/s13643-020-01542-z "
    "(CC BY 4.0)"
)


class Status(StrEnum):
    MET = "met"
    UNMET = "unmet"
    NOT_APPLICABLE = "not_applicable"


#: (number, section, name, checklist text) quoted from the PRISMA-S checklist.
ITEMS: tuple[tuple[int, str, str, str], ...] = (
    (1, "Information sources and methods", "Database name",
     "Name each individual database searched, stating the platform for each."),
    (2, "Information sources and methods", "Multi-database searching",
     "If databases were searched simultaneously on a single platform, state the name of the "
     "platform, listing all of the databases searched."),
    (3, "Information sources and methods", "Study registries",
     "List any study registries searched."),
    (4, "Information sources and methods", "Online resources and browsing",
     "Describe any online or print source purposefully searched or browsed (e.g., tables of "
     "contents, print conference proceedings, web sites), and how this was done."),
    (5, "Information sources and methods", "Citation searching",
     "Indicate whether cited references or citing references were examined, and describe any "
     "methods used for locating cited/citing references (e.g., browsing reference lists, using "
     "a citation index, setting up email alerts for references citing included studies)."),
    (6, "Information sources and methods", "Contacts",
     "Indicate whether additional studies or data were sought by contacting authors, experts, "
     "manufacturers, or others."),
    (7, "Information sources and methods", "Other methods",
     "Describe any additional information sources or search methods used."),
    (8, "Search strategies", "Full search strategies",
     "Include the search strategies for each database and information source, copied and "
     "pasted exactly as run."),
    (9, "Search strategies", "Limits and restrictions",
     "Specify that no limits were used, or describe any limits or restrictions applied to a "
     "search (e.g., date or time period, language, study design) and provide justification "
     "for their use."),
    (10, "Search strategies", "Search filters",
     "Indicate whether published search filters were used (as originally designed or "
     "modified), and if so, cite the filter(s) used."),
    (11, "Search strategies", "Prior work",
     "Indicate when search strategies from other literature reviews were adapted or reused for "
     "a substantive part or all of the search, citing the previous review(s)."),
    (12, "Search strategies", "Updates",
     "Report the methods used to update the search(es) (e.g., rerunning searches, email "
     "alerts)."),
    (13, "Search strategies", "Dates of searches",
     "For each search strategy, provide the date when the last search occurred."),
    (14, "Peer review", "Peer review", "Describe any search peer review process."),
    (15, "Managing records", "Total records",
     "Document the total number of records identified from each database and other "
     "information sources."),
    (16, "Managing records", "Deduplication",
     "Describe the processes and any software used to deduplicate records from multiple "
     "database searches and other information sources."),
)  # fmt: skip

#: Items only a person can settle (work outside the tool, or a justification).
DECLARABLE = frozenset({2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 14})


@dataclass(frozen=True)
class Declaration:
    item: int
    status: Status
    text: str
    actor: str
    timestamp: str


@dataclass(frozen=True)
class ItemResult:
    number: int
    section: str
    name: str
    checklist_text: str
    status: Status
    report: str  # what to write in the review, from the log or the declaration
    basis: str  # "audit log", "declaration by <actor> on <date>", or what is missing


def declarations(events: list[AuditEvent]) -> dict[int, Declaration]:
    latest: dict[int, Declaration] = {}
    for event in events:
        if event.action != "search.declare":
            continue
        d = event.details
        latest[int(d["item"])] = Declaration(
            int(d["item"]), Status(d["status"]), d["text"], event.actor, event.timestamp[:10]
        )
    return latest


def _declared(number: int, decl: dict[int, Declaration]) -> tuple[Status, str, str] | None:
    found = decl.get(number)
    if found is None:
        return None
    return found.status, found.text, f"declaration by {found.actor} on {found.timestamp}"


def assess(
    protocol: Protocol, entries: list[SearchLogEntry], events: list[AuditEvent]
) -> list[ItemResult]:
    decl = declarations(events)
    dedup_runs = [e for e in events if e.action == "dedup.run"]
    by_strategy: dict[str, list[SearchLogEntry]] = defaultdict(list)
    for e in entries:
        by_strategy[e.strategy_id].append(e)
    results: list[ItemResult] = []
    need = "not declared: run 'sysrev search declare {n} --status met|not_applicable --text ...'"

    for number, section, name, text in ITEMS:
        status, report, basis = Status.UNMET, "", need.format(n=number)
        declared = _declared(number, decl)
        if number == 1:
            if entries:
                pairs = sorted(
                    {f"{e.database} ({e.interface or 'platform not stated'})" for e in entries}
                )
                missing = [e.run_id for e in entries if not e.interface]
                status = Status.UNMET if missing else Status.MET
                report = "Databases searched: " + "; ".join(pairs) + "."
                basis = "audit log" + (f"; no platform for {', '.join(missing)}" if missing else "")
            else:
                basis = "no searches recorded"
        elif number == 3:
            # Every register the protocol plans must be in the log, or explained by a person.
            registries = sorted(
                s.name for s in protocol.information_sources if s.type is SourceType.TRIAL_REGISTER
            )
            logged = {e.database.casefold() for e in entries}
            searched = sorted(
                {
                    e.database
                    for e in entries
                    if e.database.casefold() in {r.casefold() for r in registries}
                    or e.details.get("connector") == "clinicaltrials"
                }
            )
            missing = [r for r in registries if r.casefold() not in logged]
            report = "Registries searched: " + "; ".join(searched) + "." if searched else ""
            if declared:
                status, text, basis = declared
                report = f"{report} {text}".strip()
                if missing:
                    basis += f"; not in the search log: {', '.join(missing)}"
            elif searched and not missing:
                status, basis = Status.MET, "audit log"
            elif missing:
                basis = (
                    "protocol lists registries not in the search log ("
                    + ", ".join(missing)
                    + "); search them, or explain: "
                    + need.format(n=3)
                )
            elif searched:
                status, basis = Status.MET, "audit log"
        elif number == 8:
            if entries:
                status = Status.MET
                report = "Full strategies, exactly as run, are in the search log (one per search)."
                basis = "audit log"
            else:
                basis = "no searches recorded"
        elif number == 9:
            without = sorted({e.strategy_id for e in entries if not e.limits})
            if declared:
                status, report, basis = declared
            elif entries and not without:
                status = Status.UNMET
                report = "; ".join(
                    sorted({f"{e.strategy_id}: {', '.join(e.limits)}" for e in entries})
                )
                basis = (
                    "limits are in the log, but PRISMA-S also asks for a justification: "
                    + need.format(n=9)
                )
            elif without:
                basis = (
                    f"no limits recorded for {', '.join(without)}; state 'no limits', or the "
                    "limits with a justification: " + need.format(n=9)
                )
        elif number == 10:
            # A label in the log is not a citation: a person names and cites each published
            # filter and says whether it was modified.
            used = sorted({f for e in entries for f in e.filters})
            recorded = "Filters recorded in the strategies: " + "; ".join(used) + "."
            if declared:
                status, report, basis = declared
                if used:
                    report = f"{report} ({recorded})"
            elif used:
                report = recorded
                basis = (
                    "cite each published filter and say whether it was modified: "
                    + need.format(n=10)
                )
        elif number == 12:
            repeated = sorted(s for s, runs in by_strategy.items() if len(runs) > 1)
            if declared:
                status, report, basis = declared
            elif repeated:
                status = Status.MET
                report = (
                    "Searches re-run: "
                    + "; ".join(
                        f"{s} ({', '.join(r.date_searched for r in by_strategy[s])})"
                        for s in repeated
                    )
                    + "."
                )
                basis = "audit log"
        elif number == 13:
            if entries:
                status = Status.MET
                report = "; ".join(
                    f"{s}: {max(r.date_searched for r in runs)}"
                    for s, runs in sorted(by_strategy.items())
                )
                basis = "audit log (date of the last search per strategy)"
            else:
                basis = "no searches recorded"
        elif number == 14:
            if declared:
                status, report, basis = declared
            elif protocol.search.peer_review:
                basis = (
                    f"protocol plans: '{protocol.search.peer_review}'; record what happened: "
                    + need.format(n=14)
                )
        elif number == 15:
            if entries:
                incomplete = [e.run_id for e in entries if not e.complete]
                status = Status.UNMET if incomplete else Status.MET
                report = "; ".join(f"{e.database} ({e.run_id}): {e.record_count}" for e in entries)
                report += f". Total: {sum(e.record_count for e in entries)}."
                basis = "audit log" + (
                    f"; incomplete retrieval in {', '.join(incomplete)}" if incomplete else ""
                )
            else:
                basis = "no searches recorded"
        elif number == 16:
            if dedup_runs:
                last = dedup_runs[-1].details
                status = Status.MET
                report = (
                    f"Records were deduplicated with open-sysrev {last.get('package_version', '')} "
                    f"(rules: {', '.join(last.get('rules', []))}; automatic merges only for exact "
                    "identifier matches or near-identical title, year and first author; uncertain "
                    "pairs decided by a person). See docs/adr/0004-deduplication.md."
                )
                basis = "audit log (dedup.run)"
                current = {e.run_id: e.records_hash for e in entries}
                if last.get("searches") != current:
                    status = Status.UNMET
                    basis += (
                        "; the last deduplication run does not cover the current searches "
                        "(searches added or changed since): run 'sysrev dedup run' again"
                    )
                elif last.get("pending_review"):
                    status = Status.UNMET
                    basis += f"; {last['pending_review']} pair(s) still await human review"
            else:
                basis = "deduplication not run yet ('sysrev dedup run')"
        elif declared:
            status, report, basis = declared
        results.append(ItemResult(number, section, name, text, status, report, basis))
    return results


_LABEL = {Status.MET: "Met", Status.UNMET: "**Unmet**", Status.NOT_APPLICABLE: "Not applicable"}


def render(results: list[ItemResult], entries: list[SearchLogEntry], protocol: Protocol) -> str:
    met = sum(r.status is Status.MET for r in results)
    na = sum(r.status is Status.NOT_APPLICABLE for r in results)
    out = [
        "# PRISMA-S checklist report",
        "",
        f"- Protocol version {protocol.version}, hash `{protocol.content_hash()}`",
        f"- Searches in the log: {len(entries)}",
        f"- Items met: {met}; not applicable: {na}; unmet: {len(results) - met - na} (of 16)",
        "",
        "> Generated from the audit log by open-sysrev. Items about searching done outside",
        "> the tool are only 'met' when a person has declared them. This report supports,",
        "> and does not replace, the review team's own check against PRISMA-S.",
        "",
        "| # | Item | Status | Basis |",
        "|---|---|---|---|",
    ]
    out += [f"| {r.number} | {r.name} | {_LABEL[r.status]} | {_cell(r.basis)} |" for r in results]
    out.append("")
    section = None
    for r in results:
        if r.section != section:
            section = r.section
            out += [f"## {section}", ""]
        out += [
            f"### {r.number}. {r.name}: {_LABEL[r.status]}",
            "",
            f"_PRISMA-S: {r.checklist_text}_",
            "",
        ]
        out += [r.report or "_Nothing to report yet._", ""]
    out += ["## Reference", "", PRISMA_S_CITATION, ""]
    return "\n".join(out)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
