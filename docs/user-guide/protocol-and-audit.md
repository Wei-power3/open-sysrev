# User guide: protocol and audit log

This page covers what works in Phase 1: creating a review folder, writing and locking a
protocol, recording amendments, exporting a PROSPERO-style draft, and verifying the audit
log. Searching and deduplication are covered in the
[search and deduplication guide](search-and-dedup.md); screening and later stages are not
built yet.

## 1. Create a review folder

```bash
sysrev init my-review --title "Exercise therapy for knee osteoarthritis"
```

This creates:

| File | Purpose |
|---|---|
| `protocol.yaml` | Commented protocol template to fill in |
| `audit.jsonl` | Append-only audit log (starts with `review.init` and `protocol.create`) |
| `manifest.json` | Package, Python, platform and dependency versions; random seed; default LLM model |
| `.gitignore` | Excludes `llm_cache/` (only written if the folder has none): cached model responses can quote copyrighted records |

Options: `--seed N` sets the global random seed (otherwise one is generated and recorded);
`--actor ID` sets your id in the audit log.

**Who you are in the log.** Commands that change the review record an *actor*. It defaults to
the `SYSREV_ACTOR` environment variable, then your login name. Use a stable id, such as an
e-mail address or `orcid:0000-0002-1825-0097`. Ids starting with `ai:` are reserved for AI
systems.

## 2. Write the protocol

Edit `protocol.yaml`. The template is grouped by PRISMA-P 2015 item, with item numbers in the
comments. Key points:

- **Eligibility criteria** each need a unique `id` (for example `I1`, `E3`), a `kind`
  (`include` or `exclude`), a `domain` and the `text`. Screening decisions will cite these ids
  as reasons.
- **Outcomes** each need an `id`, a `name`, a `kind` (`primary` or `secondary`), and for
  primary outcomes an `effect_measure`. Add `time_points`.
- **Certainty** lists the outcome ids that will go into the Summary of Findings table.
- The `lock` and `amendments` sections are managed by the tool. Do not edit them.

Check your work at any time:

```bash
sysrev protocol validate --dir my-review
```

Validation has two levels:

1. **Structure** must always be correct: field names, allowed values, unique ids, and
   references between fields (for example a certainty outcome id that does not exist).
   Errors name the exact field, for example:

   ```
   error: my-review/protocol.yaml is not a valid protocol
     - outcomes[0].kind: Input should be 'primary' or 'secondary' (got 'main')
     - titel: unknown field (check the spelling; see the protocol template)
   ```

2. **Completeness**: a list of items *required before locking* and items *recommended*.
   A draft may be incomplete. Add `--require-complete` to make the command fail (exit code 1)
   while required items are missing, for use in scripts.

Note: when the tool rewrites `protocol.yaml` (on lock and amend) the template comments are
not kept. The content is unchanged.

## 3. Lock the protocol

When the protocol is complete (and ideally registered), lock it:

```bash
sysrev protocol lock --dir my-review
```

Locking:

- refuses if required items are missing. The lock gate is every PRISMA-P 2015 item from 6 to
  17 except the conditional items 15c and 15d, plus title, named contact, team, competing
  interests, condition and PICO. `sysrev protocol validate` lists what is missing;
- computes the **content hash** (SHA-256 of the protocol content in canonical form, so YAML
  layout, key order and comments do not matter) and stores it in `protocol.yaml` under `lock`;
- saves a snapshot to `protocol_history/v1.json`;
- updates `manifest.json` with the protocol hash and version;
- writes a `protocol.lock` event to the audit log.

The protocol is now **version 1**.

## 4. Change a locked protocol: amendments

After locking, every change must be recorded. Edit `protocol.yaml`, then:

```bash
sysrev protocol amend --dir my-review \
  --what "Added 6-month time point for pain" \
  --why "Most included trials report 6-month follow-up (advice from clinical co-author)"
```

The amendment records what changed, why, when (UTC), who, the list of changed fields, and the
content hash before and after. The protocol becomes version 2 (then 3, and so on), and a
`protocol.amend` event is written to the audit log.

**Silent changes are refused.** If you edit a locked protocol and do not record an amendment,
`validate`, `export` and every later command that reads the protocol stop with an error such
as:

```
error: my-review/protocol.yaml fails its integrity check
  - protocol content has changed since version 1 without a recorded amendment ...
```

Either record the change with `amend`, or revert the edit.

The tool also detects hand-edits to the records themselves: deleting the `lock` section,
editing an amendment, or changing content together with the stored hash. These are checked
against the audit log, which records every lock and amendment hash.

`amend` refuses when the protocol is not locked (just edit it), when nothing changed, or
when the change leaves a required item empty.

## 5. Export a PROSPERO-style draft

```bash
sysrev protocol export --dir my-review                 # print to the terminal
sysrev protocol export --dir my-review -o prospero.md  # write a file (logged in the audit log)
```

The Markdown lists each PROSPERO registration field with its content, grouped in the
sections of the 2025 PROSPERO form, a table of which fields are **filled**, **missing** or
completed **on the PROSPERO form** itself (e.g. peer review, MeSH terms), a **registration readiness** section, the PRISMA-P
items still missing, and the amendment history. It is a drafting aid only: open-sysrev does
not submit to PROSPERO.

Registration readiness is reported separately from lock readiness: a protocol can be ready
to lock but not to register (for example, without a contact e-mail, dates, or the stage of
review at submission under `registration.stages_started`), and the other way round. The
registration check is **provisional**: field names follow the 2025 PROSPERO record layout
(checked against a public 2025 record on 2026-12-20), but which fields the 2025 form makes
mandatory could not be verified (the form is only visible after login), so every field the
tool can fill is checked. Compare with the live form before submitting. Under the 2025
system a named guarantor must approve the record and all team members must confirm it.
`registration.stages_started` and `stages_completed` use the 2025 stages: `pilot_work`,
`formal_searching`, `screening`, `data_extraction`, `risk_of_bias`, `data_synthesis`. The
pre-2025 names (`preliminary_searches`, `pilot_selection`, `formal_screening`,
`data_analysis`) still load, so earlier locks stay valid, but the check flags them and
suggests the closest 2025 stage. The check also warns if `data_extraction` is listed as started; that rule
comes from the pre-2025 form and is not confirmed for the 2025 system.

## 6. Verify the audit log

```bash
sysrev audit verify --dir my-review
```

Output on success:

```
Audit log OK: 5 events, hash chain intact.
  head: 3f1c...e9
```

Each event in `audit.jsonl` contains the hash of the event before it. Editing, inserting,
deleting or reordering any event breaks the chain, and `verify` names the line. It exits
with code 1 on any problem.

**Record the head hash somewhere else** (for example in a commit message, a report or a
registry entry). Deleting events from the *end* of the log leaves a valid but shorter chain;
only a comparison with an earlier head hash reveals it:

```bash
sysrev audit verify --dir my-review --expect-head 3f1c...e9
```

If the log is committed to git, git history serves the same purpose.

## What is recorded

| Action | When | Hashes |
|---|---|---|
| `review.init` | `sysrev init` | outputs: manifest |
| `protocol.create` | `sysrev init` | outputs: template content |
| `protocol.lock` | `sysrev protocol lock` | outputs: locked content |
| `protocol.amend` | `sysrev protocol amend` | inputs: previous content; outputs: new content |
| `protocol.export` | `sysrev protocol export -o FILE` | inputs: content; outputs: exported text |
| `llm.call`, `llm.error`, `llm.output_invalid`, `llm.cache_rejected` | every LLM call (no stage makes calls yet); credentials are redacted | inputs: request (redacted); outputs: response |

## Limitations (Phase 1)

- One writer at a time: do not run two `sysrev` commands on the same folder at once.
- Every command verifies the whole audit log before its first append and refuses to extend a
  damaged log; run `sysrev audit verify` to see what is wrong.
- The audit log proves the *order and integrity* of recorded events; it does not prove *who*
  ran a command (no signatures) or *when* beyond the recorded clock time.
- Amendments are not yet carried into a final report; reporting is planned for Phase 6.
