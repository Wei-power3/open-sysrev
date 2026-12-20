# Architecture

> **Status:** Phase 2. Built: the `protocol`, `audit`, `llm` and `search` subpackages, the
> review folder, and the `sysrev init | protocol | audit | search | dedup` commands. Every other part of this page is
> marked **planned**; it will change as phases land, and changes of substance are recorded as
> architecture decision records in [`adr/`](adr/).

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
  protocol/        # BUILT: schema, YAML I/O, completeness, lock + amendments, PROSPERO export
  audit/           # BUILT: canonical hashing, hash-chained JSONL log, run manifest
  llm/             # BUILT: provider interface, LiteLLM + fake providers, prompt registry,
                   #        response cache, client with audit logging and structured output
  review_folder.py # BUILT: ties protocol + audit together for the CLI
  cli.py           # BUILT: `sysrev init | protocol ... | audit verify | search ... | dedup ...`
  search/          # BUILT (Phase 2): API connectors, export import, search log, PRISMA-S
                   #        report, syntax checks, PRESS worksheet, deduplication
  screening/       # planned (Phase 3): dual review, LLM screener, ASReview bridge, kappa
  fulltext/        # planned (Phase 4): open-access retrieval, PDF parsing, provenance
  extraction/      # planned (Phase 4): quote-grounded extraction, second extraction
  appraisal/       # planned (Phase 5): RoB 2 and ROBINS-I
  synthesis/       # planned (Phase 5): meta-analysis, SWiM, GRADE worksheets
  reporting/       # planned (Phase 6): PRISMA flow diagram, checklist, SoF table, exports
```

Planned subpackages contain only a docstring.

## Review folder

Built (Phase 1):

```
my-review/
  protocol.yaml        # the protocol; lock and amendment records live inside it
  audit.jsonl          # append-only, hash-chained event log
  manifest.json        # package/Python/platform/dependency versions, seeds, protocol hash
  protocol_history/    # canonical JSON snapshot of each locked version (v1.json, v2.json, ...)
  llm_cache/           # recorded LLM responses, content-addressed (created on first use)
  search/runs/S001.jsonl  # full normalised records of each search; git-ignored (Phase 2)
  search/runs/S001.index.jsonl  # record ids and hashes; committed (Phase 2)
  search/raw/          # raw API pages and import copies; git-ignored (copyright)
  dedup/D001.json      # each deduplication run: groups, merges, queue, counts (Phase 2)
```

Planned: `records.sqlite` (records, decisions, extractions, judgements), `fulltext/`
(content-addressed files) and `outputs/` (PRISMA diagram, checklist, SoF table, exports).

## Hashing

All hashes are SHA-256 over **canonical JSON** (sorted keys, no insignificant whitespace,
UTF-8; `open_sysrev.audit.hashing`). Equal data always hashes the same, regardless of YAML
layout, key order or comments.

## Protocol (built)

- **Schema** (`protocol/schema.py`, pydantic v2): administrative fields, PICO plus study
  designs, setting and timing, eligibility criteria with IDs, information sources, a search
  strategy placeholder, study-record processes, outcomes (primary/secondary, time points,
  effect measures), risk-of-bias tools, synthesis plan, GRADE plan, and lock/amendment
  records. Field groups follow PRISMA-P 2015. Unknown keys are rejected so typos are caught.
- **Two levels of checking.** *Structure* (types, allowed values, unique IDs, references
  between fields) must always pass. *Completeness* (`protocol/completeness.py`) maps each
  item to its PRISMA-P item and PROSPERO field; a draft may be incomplete, but `lock`
  requires every item marked required.
- **Content hash** covers everything except the `lock` and `amendments` records.
- **Lock and amendments** (`protocol/lock.py`). `lock` stores the content hash (version 1).
  After that, the only way to change content is `amend`, which appends an amendment with
  what/why/when/who, the changed field paths, and the hashes before and after (version
  N+1). The amendments form their own small hash chain from the lock hash.
- **Integrity** is checked on every load of a locked protocol: the current content hash
  must equal the last recorded hash, the amendment chain must be intact, and (in a review
  folder) the lock and amendment hashes must match the `protocol.lock` / `protocol.amend`
  events in the audit log. Removing the lock by hand, or editing content and the stored
  hash together, is therefore detected.
- **Export** (`protocol/export.py`): PROSPERO-style Markdown with a filled/missing table.

## Audit log (built)

See [ADR-0002](adr/0002-audit-hash-chain.md).

- JSON Lines, one canonical-JSON event per line, appended and fsynced, never rewritten.
- Each event: `seq`, UTC `timestamp`, `actor` (a human id, or `ai:<model>`), `stage`,
  `action` (e.g. `protocol.lock`, `llm.call`), optional `inputs_hash` / `outputs_hash`,
  free-form JSON `details`, `prev_hash` (previous event's hash; 64 zeros for the first) and
  `hash` (SHA-256 of all other fields).
- `sysrev audit verify` checks every event, the sequence numbers and the chain. Removing
  events from the end leaves a valid shorter chain; that is detected only with
  `--expect-head <hash>` recorded elsewhere.
- Appending refuses to extend a log whose last line is damaged.
- Single writer at a time; concurrent appends from several processes are not supported.

Events written in Phase 1: `review.init`, `protocol.create`, `protocol.lock`,
`protocol.amend`, `protocol.export` (file exports only), `llm.call`, `llm.error`,
`llm.output_invalid`.

Events written in Phase 2: `search.run` (API search), `search.import` (imported export),
`search.declare` (a person's PRISMA-S declaration), `search.press_export` and
`search.prisma_s_export` (file exports only), `dedup.run`, `dedup.decision`.

## Run manifest (built)

`manifest.json`: package version, Python version and implementation, platform, versions of
runtime dependencies (including optional LiteLLM, or "not installed"), protocol hash and
version, random seeds (user-given or generated and recorded at `init`), and the default LLM
model. It is refreshed on lock and amend, and its hash is recorded in the audit event.

## LLM layer (built; no stage uses it yet)

See [ADR-0003](adr/0003-llm-adapter.md).

- **Interface.** `Provider.complete(LLMRequest) -> LLMResponse`. Backends: `LiteLLMProvider`
  (optional extra `open-sysrev[litellm]`, imported lazily) and `FakeProvider` (offline,
  scripted; used by all tests).
- **Default model**: `anthropic/claude-opus-5-5` (LiteLLM naming), overridable per call, per
  client, or with `SYSREV_LLM_MODEL`. Default parameters: `max_tokens=16000`; no
  temperature, because current Claude models reject sampling parameters and reproducibility
  comes from the cache instead.
- **Prompt registry.** Files at `<root>/<prompt_id>/v<N>.md` with YAML front matter (`id`,
  `version`, `description`, `inputs`, optional `system`) and a `${name}` template body.
  Identity = id + version + SHA-256 of the file. Inputs must match the declared names
  exactly. `check_hashes` flags a published version whose content changed.
- **Cache.** Key = hash of (model, prompt id/version/hash, template inputs, parameters,
  exact messages). Content-addressed JSON files, written atomically. A cache hit replays
  the recorded response without calling the provider.
- **Audit.** Every call (provider or cache) writes `llm.call` with actor `ai:<model>`,
  prompt id/version/hash, parameters, token counts, request hash, response hash and
  `cache_hit`. Response text lives in the cache, not in the log.
- **Structured output.** The pydantic model's JSON Schema is appended to the prompt; the
  reply is validated; on failure the errors are sent back for another attempt, at most
  `max_retries` (default 2, hard cap 5). Each invalid attempt logs `llm.output_invalid`.
  Transport retries are left to the backend.

## Search (built)

See the [search and deduplication guide](user-guide/search-and-dedup.md) and
[ADR-0004](adr/0004-deduplication.md).

- **Strategies live in the protocol** (`search.strategies`: id, database, interface,
  optional connector, query, extra API parameters, limits, filters). They are locked and
  amended with the rest of the protocol. An empty list is left out of the content hash, so
  protocols locked in Phase 1 keep their hash.
- **Connectors** (`search/connectors/`) share one interface: `search(query, parameters,
  key_prefix, max_records) -> SearchResult` with normalised `Record`s (`search/records.py`:
  title, abstract, authors, year, journal, DOI, PMID, PMCID, trial ids, publication types,
  source database and record id, raw-record hash), the reported total, a completeness flag,
  the request as sent (secrets removed) and the raw pages. Built: PubMed (E-utilities
  ESearch + EFetch with the history server), Europe PMC, OpenAlex, Semantic Scholar (bulk
  search), Crossref, ClinicalTrials.gov (API v2).
- **HTTP** (`search/http.py`): standard library only. One polite client per connector with
  a minimum interval between requests, retries with exponential back-off on 429/5xx and
  network errors, `Retry-After` honoured (capped at 300 s). The `Transport` interface lets
  tests replace the network; CI never touches it.
- **Configuration** (`search/config.py`): contact e-mail, NCBI tool/e-mail/API key and other
  keys from environment variables or a user config file, never from the repository; the
  audit log records only whether each was set.
- **Imports** (`search/imports.py`): RIS, MEDLINE/NBIB, CSV/TSV, with tolerant parsing and
  every skipped line or column reported.
- **Search log** (`search/log.py`): derived from `search.run` / `search.import` events, so it
  cannot drift from the audit log. Each run writes full records (git-ignored, for copyright)
  and a slim index of ids and hashes (committed); both hashes are in the event, and both are
  checked whenever they are read (`sysrev search verify`).
- **Paging guard** (`connectors/base.py: Pager`): tracks source ids and continuation tokens;
  repeated tokens, pages with nothing new or repeated ids make a run incomplete, and a
  missing total is unknown, never zero.
- **PRISMA-S** (`search/prisma_s.py`): assesses the 16 items from the log and from
  `search.declare` events. **Syntax checks** (`search/syntax.py`) and the **PRESS
  worksheet** (`search/press.py`) support, but never replace, human peer review.
- **Deduplication** (`search/dedup.py`, `search/dedup_log.py`): rule-based, deterministic,
  union-find with cannot-link constraints from human `separate` decisions, and identifier
  and register/publication checks across whole groups; see ADR-0004.

## Data flow (planned)

```
protocol ──lock──▶ search ──dedup──▶ title/abstract screening ──▶ full-text retrieval
                                         (2 independent reviewers,       │
                                          human conflict resolution)     ▼
reporting ◀── certainty (GRADE) ◀── synthesis ◀── risk of bias ◀── extraction
   ▲                                                              (quote-grounded,
   └────────────── every step writes events to audit.jsonl ───────  2 independent)
```

## Optional integrations (planned)

| Tool | Licence | Use | How |
|---|---|---|---|
| ASReview | Apache-2.0 | Active-learning prioritised screening | Optional extra, bridged via its public API; not vendored |
| PaperQA2 | Apache-2.0 | Retrieval-grounded question answering over full texts | Optional extra adapter in `extraction/`; not vendored |
| GROBID | Apache-2.0 | Structured PDF parsing | Optional external service |
| R `metafor` | GPL (≥2) | Numerical cross-check of meta-analyses in validation only | Called as an external process in the validation suite; not a runtime dependency |

LiteLLM (MIT for its core, as stated by the project; its enterprise features are licensed
separately and are not used) is an optional runtime extra as of Phase 1.
Licences listed here are as stated by each project and should be re-checked when each
integration is added.

## Quality gates

- CI on every pull request: `ruff` (lint and format), `mypy --strict`, `pytest` with
  coverage (minimum 90%) on Python 3.11 and 3.12. Tests use no network.
- Later phases add integration tests with recorded API responses and (from Phase 3) a
  validation subset that fails CI on regression.
