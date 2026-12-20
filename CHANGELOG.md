# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project intends to follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html) from v0.1.0.

## [Unreleased]

### Added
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
