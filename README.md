# open-sysrev

**Open-source, AI-assisted, human-decided systematic reviews of health interventions.**

> **Development is paused (since 21 December 2026), with no date set for resuming.**
> Phases 0–2 are merged. The next step would be Phase 3, screening.
>
> **Status: pre-alpha (Phase 2 — search).** The tool cannot run a whole review yet. What
> works today: creating a review folder, writing and validating a protocol, locking it and
> recording amendments, a hash-chained audit log with verification, a provider-agnostic LLM
> layer (not yet used by any review stage), and the search stage: API searches (PubMed,
> Europe PMC, OpenAlex, Semantic Scholar, Crossref, ClinicalTrials.gov), imports of RIS,
> MEDLINE and CSV exports, a PRISMA-S search log and report, a PRESS worksheet, and
> deduplication with a human review queue. Screening, extraction, appraisal, synthesis and
> reporting are *planned* and do not exist yet.

## What it is

`open-sysrev` aims to be a transparent, auditable, open-source alternative to commercial
AI research assistants, built specifically for **systematic reviews done to Cochrane-level
standards**. It covers the whole review workflow, not only "AI summarises papers":

protocol → search → screening → full text → extraction → appraisal → synthesis → reporting

Version 1 is scoped to **systematic reviews of health and clinical interventions**
(Cochrane-style intervention reviews). Other review types (diagnostic accuracy, prognosis,
qualitative, scoping) may follow later.

## Guiding principle: AI assists, humans decide

`open-sysrev` follows the **RAISE** recommendations (Responsible use of AI in evidence
SynthEsis), endorsed in a 2025 joint position statement by Cochrane, the Campbell
Collaboration, JBI and the Collaboration for Environmental Evidence. In practice:

- **Humans make the final call** on study inclusion, risk-of-bias judgements and certainty of
  evidence. The tool does not make AI-only final judgements on these by default.
- **Every AI step is disclosed**: model identifier, prompt version, parameters and output are
  written to an append-only audit log, and the reporting stage drafts an AI-use statement.
- **Every AI step is validated** against human performance on public benchmarks before it is
  recommended, and results are published with model versions (see
  [docs/VALIDATION.md](docs/VALIDATION.md)).
- **Every AI suggestion is overridable**, and overrides are logged.

See [docs/AI_USE_AND_LIMITATIONS.md](docs/AI_USE_AND_LIMITATIONS.md) and
[docs/adr/0001-principles.md](docs/adr/0001-principles.md).

## Design commitments (planned)

- **Methodological standards first.** Each stage maps to a published standard
  (PRISMA-P 2015, PRISMA-S, PRESS 2015, the Cochrane Handbook, RoB 2, ROBINS-I, SWiM, GRADE,
  PRISMA 2020). See [docs/METHODOLOGY.md](docs/METHODOLOGY.md).
- **Reproducible review folders.** A review lives in one folder (versioned protocol, records
  database, audit log, run manifest) that can be shared and re-run.
- **Model-agnostic.** A provider-agnostic LLM layer; Anthropic Claude will be the tested
  default, but no single vendor is required.
- **Reuse, not reinvention.** Mature open-source tools such as ASReview (active-learning
  screening) and PaperQA2 (retrieval-grounded question answering), both Apache-2.0, are
  planned as *optional* dependencies, not vendored code.
- **Legal full text only.** Open-access retrieval (e.g. Unpaywall, PubMed Central,
  Europe PMC) plus manual upload; no circumvention of paywalls.

## Roadmap

Each phase lands as its own pull request and ends with passing tests.

| Phase | Scope | Status |
|---|---|---|
| 0 | Scaffold: repository, licence, governance, CI, methodology and validation plans, ADR-0001 | Merged |
| 1 | Protocol schema (versioned, hashed, amendment log), append-only audit log, provider-agnostic LLM adapter | Merged |
| 2 | Search connectors (PubMed, Europe PMC, OpenAlex, Semantic Scholar, Crossref, ClinicalTrials.gov), export import, deduplication, PRISMA-S search log, PRESS worksheet | Merged |
| 3 | Dual independent screening, Cohen's κ, conflict resolution, ASReview bridge, documented stopping rule; SYNERGY validation | Planned |
| 4 | Legal full-text retrieval, quote-grounded extraction with second independent extraction; extraction validation | Planned |
| 5 | Risk of bias (RoB 2, ROBINS-I), meta-analysis (REML + Hartung-Knapp), SWiM, GRADE | Planned |
| 6 | Reporting: PRISMA 2020 flow diagram and checklist, Summary of Findings table, worked example, minimal screening UI | Planned |
| 7 | v0.1.0 release, Zenodo DOI, published validation report | Planned |

## Installation (development only)

Requires Python ≥ 3.11.

```bash
git clone https://github.com/Wei-power3/open-sysrev.git
cd open-sysrev
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"          # add ,litellm to install the LiteLLM backend
sysrev --version
pytest
```

Working commands today:

```bash
sysrev init my-review --title "..."   # review folder: protocol template, audit log, manifest
sysrev protocol validate --dir my-review
sysrev protocol lock --dir my-review
sysrev protocol amend --dir my-review --what "..." --why "..."
sysrev protocol export --dir my-review -o prospero.md
sysrev audit verify --dir my-review
```

The search stage adds `sysrev search` and `sysrev dedup`. See the user guides for
[protocol and audit](docs/user-guide/protocol-and-audit.md) and
[search and deduplication](docs/user-guide/search-and-dedup.md).

## Documentation

- [Methodology](docs/METHODOLOGY.md): the standard behind each stage, with full references
- [Architecture](docs/ARCHITECTURE.md)
- [User guide: protocol and audit log](docs/user-guide/protocol-and-audit.md)
- [User guide: search and deduplication](docs/user-guide/search-and-dedup.md)
- [Light review playbook](playbook/PLAYBOOK.md): a separate trial, written instructions for
  an AI coding agent; it does not use this software
- [AI use and limitations](docs/AI_USE_AND_LIMITATIONS.md)
- [Validation plan](docs/VALIDATION.md)
- [Architecture decision records](docs/adr/)

Build the docs site locally with `pip install -e ".[docs]" && mkdocs serve`.

## Contributing

Contributions from methodologists, information specialists, statisticians and developers are
welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
and [GOVERNANCE.md](GOVERNANCE.md). Security issues: see [SECURITY.md](SECURITY.md).

## Citation

If you refer to this project, please cite it using [CITATION.cff](CITATION.cff). A Zenodo DOI is
planned for the v0.1.0 release.

## Disclaimer

`open-sysrev` is research software. It is not a medical device and does not provide medical
advice. Review authors remain responsible and accountable for their reviews, including the
decision to use AI.

## Licence

[MIT](LICENSE) © 2026 Wei-Che Lin
