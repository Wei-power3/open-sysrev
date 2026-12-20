# Architecture

> **Status:** Phase 0. Only the package layout and a `--version` CLI exist. Everything below
> describes the **planned** design; it will change as phases land, and changes of substance
> will be recorded as architecture decision records in [`adr/`](adr/).

## Goals

1. **Reproducibility.** A whole review can be re-run and inspected from one folder.
2. **Auditability.** Every human and AI action that affects the review is recorded in an
   append-only log, so every number in the final report traces to its source events.
3. **Human authority.** Final judgements on inclusion, risk of bias and certainty require a
   human decision (see [ADR-0001](adr/0001-principles.md)).
4. **Replaceable parts.** LLM providers, search sources and optional tools (ASReview,
   PaperQA2, GROBID) sit behind narrow interfaces.

## Package layout

```
src/open_sysrev/
  protocol/     # typed protocol schema, lock + hash, deviation log, PROSPERO-field export
  search/       # source connectors, query builder/translation, deduplication, PRISMA-S log
  screening/    # dual-reviewer engine, LLM screener, ASReview bridge, kappa, conflicts, stopping rules
  fulltext/     # open-access retrieval, PDF parsing (GROBID optional), provenance
  extraction/   # form builder, quote-grounded LLM extractor, verifier, PaperQA2 adapter (optional)
  appraisal/    # RoB 2 and ROBINS-I tool definitions + assistant
  synthesis/    # meta-analysis, SWiM narrative synthesis, GRADE worksheets
  reporting/    # PRISMA flow diagram, checklist, Summary of Findings, methods text, exports
  llm/          # provider-agnostic adapter, versioned prompt registry, response cache
  audit/        # append-only JSONL event log, hashing, run manifest
  cli.py        # `sysrev` entry point
```

In Phase 0 each subpackage contains only a docstring.

## Review folder (planned)

```
my-review/
  protocol.yaml        # versioned protocol; hash recorded at lock
  records.sqlite       # records, decisions, extractions, judgements
  audit.jsonl          # append-only event log
  manifest.json        # package version, models, prompt versions, seeds, dependency versions
  fulltext/            # retrieved or uploaded files, content-addressed by hash
  outputs/             # PRISMA diagram, checklist, SoF table, exports
```

## Data flow (planned)

```
protocol ──lock──▶ search ──dedup──▶ title/abstract screening ──▶ full-text retrieval
                                         (2 independent reviewers,       │
                                          human conflict resolution)     ▼
reporting ◀── certainty (GRADE) ◀── synthesis ◀── risk of bias ◀── extraction
   ▲                                                              (quote-grounded,
   └────────────── every step writes events to audit.jsonl ───────  2 independent)
```

## Audit log (planned, Phase 1)

- JSON Lines, one event per line, never rewritten.
- Each event: timestamp (UTC), actor (human id or `ai:<provider>/<model>`), stage, action,
  payload, and the SHA-256 of the previous line (hash chain) so tampering or truncation is
  detectable.
- LLM events also record prompt id and version, parameters (temperature, max tokens, seed
  where supported), input hash, and raw output.

## LLM layer (planned, Phase 1)

- A thin, provider-agnostic interface. A library such as LiteLLM is a candidate backend;
  the choice will be recorded in an ADR.
- Anthropic Claude is the tested default; other providers are supported but carry no
  validation claim until benchmarked (see [VALIDATION.md](VALIDATION.md)).
- Prompts live in a versioned registry; changing a prompt changes its version and
  invalidates cached responses.
- Response cache keyed by (provider, model, prompt version, parameters, input hash) for
  reproducible re-runs.

## Optional integrations (planned)

| Tool | Licence | Use | How |
|---|---|---|---|
| ASReview | Apache-2.0 | Active-learning prioritised screening | Optional extra, bridged via its public API; not vendored |
| PaperQA2 | Apache-2.0 | Retrieval-grounded question answering over full texts | Optional extra adapter in `extraction/`; not vendored |
| GROBID | Apache-2.0 | Structured PDF parsing | Optional external service |
| R `metafor` | GPL (≥2) | Numerical cross-check of meta-analyses in validation only | Called as an external process in the validation suite; not a runtime dependency |

Licences listed here are as stated by each project and should be re-checked when each
integration is added.

## Quality gates

- CI on every pull request: `ruff` (lint and format), `mypy --strict`, `pytest` on Python
  3.11 and 3.12.
- Each phase adds unit tests, integration tests with recorded API responses, and (from
  Phase 3) a validation subset that fails CI on regression.
