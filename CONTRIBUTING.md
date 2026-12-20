# Contributing to open-sysrev

Thank you for considering a contribution. This project needs methodologists, information
specialists, statisticians, clinicians and developers.

By participating you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Ground rules

1. **Methods before code.** A feature that implements part of the review process must name the
   methodological standard it follows (see [docs/METHODOLOGY.md](docs/METHODOLOGY.md)) and cite
   it with a full reference (authors, year, journal, DOI) that you have checked against the
   original source.
2. **AI assists, humans decide.** Do not add features that make AI-only final judgements on
   inclusion, risk of bias or certainty of evidence by default (see
   [ADR-0001](docs/adr/0001-principles.md)).
3. **No unvalidated claims.** Do not describe an AI feature as accurate, or compare it with
   humans, without results in [docs/VALIDATION.md](docs/VALIDATION.md).
4. **Log it.** Anything that changes review state must write an audit event (from Phase 1).
5. **Licences.** Contributions are under MIT. Do not copy code from incompatible licences.
   Prefer optional dependencies over vendoring.

## Development setup

```bash
git clone https://github.com/Wei-power3/open-sysrev.git
cd open-sysrev
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

Before opening a pull request, run:

```bash
ruff check . && ruff format --check . && mypy && pytest
```

## Pull requests

- One logical change per pull request; link the related issue.
- Add or update tests. Network calls in tests must use recorded responses.
- Update `CHANGELOG.md` under "Unreleased".
- Significant design decisions need an ADR in `docs/adr/` (copy the format of ADR-0001).
- Fill in the pull request template, including the methods checklist.

## Reporting bugs and proposing features

Use the issue templates. For methodological concerns (e.g. a stage does not meet its stated
standard), use the "Methodology issue" template — these are treated as high priority.

## Security

Do not open public issues for vulnerabilities; see [SECURITY.md](SECURITY.md).
