# open-sysrev

**Open-source, AI-assisted, human-decided systematic reviews of health interventions.**

> **Status: pre-alpha (Phase 0 — scaffold).** Nothing in this repository can run a review yet.
> This release contains the package skeleton, governance documents, the methodological
> standards the tool will implement, and the validation plan. Every feature described below
> as *planned* does not exist yet.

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
| 0 | Scaffold: repository, licence, governance, CI, methodology and validation plans, ADR-0001 | **In progress (this release)** |
| 1 | Protocol schema (versioned, hashed, deviation log), append-only audit log, provider-agnostic LLM adapter | Planned |
| 2 | Search connectors (PubMed, Europe PMC, OpenAlex, Crossref, ClinicalTrials.gov and others), deduplication, PRISMA-S search log | Planned |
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
pip install -e ".[dev]"
sysrev --version
pytest
```

The only working command today is `sysrev --version` (and `--help`).

## Documentation

- [Methodology](docs/METHODOLOGY.md): the standard behind each stage, with full references
- [Architecture](docs/ARCHITECTURE.md)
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
