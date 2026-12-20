# ADR-0002: Hash-chained JSONL audit log

- **Status:** Accepted (proposed in the Phase 1 pull request)
- **Date:** 2026-12-20
- **Deciders:** Wei-Che Lin (maintainer)

## Context

ADR-0001 commits to logging every human and AI action so that every reported number traces
to logged events, and so that a reader can tell whether the record was altered. The log must
be easy to read and diff, work in a plain folder under version control, need no server, and
make tampering *detectable*. It does not need to make tampering impossible: review authors
control their own machines, and accountability ultimately rests on them (RAISE).

## Decision

1. **Format: JSON Lines**, one event per line, each line the canonical JSON of the event
   (sorted keys, no extra whitespace, UTF-8). Human-readable, line-diffable in git, and
   appendable without rewriting.
2. **Hash chain.** Each event stores `prev_hash` (the previous event's `hash`; 64 zeros for
   the first event) and `hash` = SHA-256 of the canonical JSON of all its other fields,
   including `seq` and `prev_hash`. Editing, inserting, deleting or reordering any event
   breaks the chain at that point.
3. **Hashes, not payloads.** Events carry `inputs_hash` / `outputs_hash` and small `details`.
   Large artefacts (LLM responses, protocol snapshots, later full texts) are stored
   separately, content-addressed, and referenced by hash.
4. **Append discipline.** Appends are flushed and fsynced. Before the first append through an
   `AuditLog` object, and again whenever the file's size or modification time has changed
   since that object last verified or wrote it, the whole chain is verified and the append
   is refused on any error. Repeated appends from one process therefore stay cheap. A
   same-size, same-mtime edit made by another program between two appends is not re-checked
   until the next full `verify`.
   Lines are separated by `\n` only; readers split the raw bytes on `\n` and decode each line
   separately, so text containing U+2028, U+2029 or U+0085 (common in PDF extracts) is not
   mistaken for a line break, and an undecodable line is reported, not raised.
5. **Verification.** `sysrev audit verify` reports every problem with its line number and
   prints the head hash. It never stops at the first error.
6. **Truncation.** Deleting events from the *end* leaves a valid shorter chain. This cannot
   be detected from the file alone; `verify --expect-head <hash>` checks against a head hash
   recorded elsewhere (a git commit, a report, a registry entry). The verify output prompts
   users to record it.
7. **Cross-checks.** The protocol's lock and amendment hashes must match the
   `protocol.lock` / `protocol.amend` events, so editing the protocol and its stored hashes
   together is still caught.
8. **Actors.** Humans are any id without whitespace (username, e-mail, `orcid:...`); AI
   systems are `ai:<model>`. The CLI refuses `ai:` ids for human commands.

## Alternatives considered

- **SQLite table.** Convenient for queries, but binary and not diffable; integrity would
  still need a chain. May be added later as an index *derived* from the JSONL log.
- **Signed events (e.g. per-author keys) or an external timestamping service.** Stronger
  guarantees (non-repudiation, proof of time), but adds key management and network
  dependence. Deferred; the head-hash anchor covers the main truncation risk, and signing
  can be layered on top of the same format later.
- **Merkle tree.** Allows efficient proofs for single events; unnecessary at the scale of a
  single review.

## Consequences

- Any accidental edit to past events is detectable, and the line is named. A deliberate edit
  is detectable unless every later event is rewritten too; an external head anchor exposes
  that.
- Trailing truncation requires an external anchor to detect; this is documented.
- Someone with write access can rebuild an entirely new valid chain; only an external anchor
  (git history, a published head hash) exposes that. The log is evidence of process, not a
  security boundary.
- Single writer at a time. Concurrent appends from several processes are not supported in
  Phase 1; later phases that need parallel work must serialise writes.
- Hash inputs depend on the canonical JSON form and the event schema; changing either needs
  a new schema version and a migration note.
