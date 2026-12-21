# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project intends to follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html) from v0.1.0.

## [Unreleased]

Development paused on 2026-12-21 after Phase 2, with no date set for resuming.

### Added
- `playbook/PLAYBOOK.md`: a light literature-review playbook for AI coding agents (v0,
  trial). It is separate from the software. One trial run stopped after title and abstract
  screening, so the later steps are untested.
- `AGENTS.md` (with a one-line `CLAUDE.md` that imports it): rules for AI agents
  contributing to the project: roles (Claude builds, Codex reviews read-only), independent
  spec-based tests and second implementations, the QC loop, scientific rules, and what
  needs the maintainer.
- Phase 2: search.
  - `search/`: connectors behind one interface for PubMed (NCBI E-utilities), Europe PMC,
    OpenAlex, Semantic Scholar, Crossref and ClinicalTrials.gov (API v2), returning
    normalised records (title, abstract, authors, year, journal, DOI, PMID, PMCID, trial ids,
    source database and record id, raw-record hash). Paging, retries with back-off,
    `Retry-After`, polite per-source rate limits (NCBI: 3/s, 10/s with a key). Contact e-mail
    and API keys from environment variables or a user config file; never logged.
  - Import of RIS, MEDLINE/NBIB and CSV/TSV exports (Embase, CENTRAL, CINAHL, Web of
    Science, Scopus), recorded like an API search (database, dates, file hash, count).
  - Search strategies in the protocol (`search.strategies`); searches refuse an unlocked
    protocol. PRISMA-S search log derived from the audit log, with record files checked
    against their hashes; incomplete retrievals refused unless explicitly accepted.
  - PRISMA-S 2021 checklist report (met/unmet/not applicable) with human declarations for
    items outside the tool; syntax checks; PRESS 2015 worksheet for human peer review. No
    automatic query translation; the tool never approves a search.
  - Rule-based, deterministic deduplication with a human review queue, reversible
    decisions and cannot-link constraints (ADR-0004). Fuzzy title matches merge
    automatically only when titles differ in spelling alone.
  - CLI: `sysrev search run|import|log|check|press|prisma-s|declare`,
    `sysrev dedup run|review`.
  - Docs: search and deduplication user guide; ADR-0004; architecture and methodology
    updates. Offline test fixtures (fictional records) for every connector and format.
  - QC round 1 (Codex review, 12 findings): deduplication checks identifiers and
    register/publication status across whole groups (blockers 1 and 2); PRISMA-S items 3,
    10 and 16 no longer pass on partial evidence; strict CSV/TSV parsing; credentials
    refused in strategy parameters and redacted in the log; MEDLINE records split on blank
    lines; paging guard for repeated tokens, repeated ids and missing totals; PubMed book
    records and position-based paging; `Retry-After` honoured as seconds or HTTP-date, with
    a stop above a configurable maximum.
  - Maintainer decisions: full search records are git-ignored by default, with a committed
    index of ids and hashes and `sysrev search verify`; deduplication defaults kept and
    labelled not yet validated (validation planned for Phase 3); review stages use the 2025
    PROSPERO wording, with pre-2025 names still accepted and flagged.
  - QC re-check: MEDLINE imports require a matching `--reported-total` (record boundaries
    cannot always be seen in the file); more single-use tags checked; PRISMA-S item 10 shows
    the logged filter labels next to a declaration; header-redaction test; credential
    detection documented as name-based.
- Phase 1: protocol, audit log and LLM adapter.
  - `protocol/`: pydantic v2 schema aligned with PRISMA-P 2015 items and PROSPERO fields
    (PICO plus study designs, setting and timing; eligibility criteria and outcomes with
    citable IDs; information sources; search strategy placeholder; outcomes with time points
    and effect measures; risk-of-bias, synthesis and GRADE plans). YAML load/save with
    readable validation errors; completeness check; canonical SHA-256 content hash; lock;
    dated amendments (what, why, when, who, hashes before/after); refusal of any unrecorded
    change after lock; PROSPERO-style Markdown export with filled/missing fields.
  - `audit/`: append-only, hash-chained JSONL event log with verification (including an
    optional expected head hash to detect trailing truncation); run manifest (package,
    Python, platform and dependency versions, protocol hash, seeds).
  - `llm/`: provider interface with a LiteLLM backend (optional extra `[litellm]`) and an
    offline fake provider; versioned prompt registry with content hashes; deterministic
    on-disk response cache; audit logging of every call; structured output with pydantic
    validation and bounded retries. Default model `anthropic/claude-opus-5-5`.
  - CLI: `sysrev init`, `sysrev protocol validate|lock|amend|export`, `sysrev audit verify`.
  - QC review fixes (PR #2): credentials redacted from the audit log, cache and error text;
    cache entries no longer store prompt messages, are namespaced by provider and endpoint,
    and are replayed only when the audit log recorded the same response hash; every
    provider failure and cache-write failure is logged (type, HTTP status and message hash,
    never the message text); the response hash covers the whole response, not just its
    text; `sysrev init` git-ignores
    `llm_cache/`. The lock gate now requires every non-conditional PRISMA-P item from 6 to
    17; a separate, provisional PROSPERO registration-readiness check (stage of review,
    review type, dates, contact e-mail; unverified against the 2025 form) is reported by
    `validate` and the export. The audit log splits lines on `\n` only (Unicode line
    separators in text no longer break verification), reports undecodable lines instead of
    raising, and verifies the whole chain before appending.
  - Docs: user guide for protocol and audit log; ADR-0002 (hash-chained audit log);
    ADR-0003 (LLM adapter); architecture and status updates.
  - Runtime dependencies: `pydantic>=2.6`, `pyyaml>=6`. CI enforces 90% test coverage.
- Phase 0 scaffold: Python ≥ 3.11 package skeleton (`src/open_sysrev/` with empty
  subpackages for each pipeline stage), `sysrev --version` CLI, smoke tests.
- Governance: MIT licence, Code of Conduct (Contributor Covenant 2.1), contributing guide,
  security policy, governance document, citation file.
- Documentation (MkDocs): methodology standards with verified references, architecture,
  AI use and limitations, validation plan, ADR-0001 (core principles).
- CI: ruff, mypy (strict) and pytest on Python 3.11 and 3.12; issue and pull request templates.

### Changed
- PROSPERO export and registration check restructured to the 2025 PROSPERO sections and
  field names (verified against the public FAQ, registration help page and a 2025 record on
  2026-12-20); mandatory status remains unverified. Language is no longer treated as
  mandatory (it was not starred on the pre-2025 form); review affiliation added.
- Protocol content hash leaves out an empty `search.strategies`, so Phase 1 locks stay valid.
