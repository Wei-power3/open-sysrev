# ADR-0004: Deterministic, explainable deduplication with a human review queue

- **Status:** Proposed (Phase 2 pull request)
- **Date:** 2026-12-20
- **Deciders:** Wei-Che Lin (maintainer)

## Context

A systematic review searches several databases, and the same study report turns up in more
than one. Duplicates must be removed before screening, and the PRISMA 2020 flow diagram
reports how many were removed. PRISMA-S item 16 asks authors to describe the method.

Two kinds of error matter:

- **A false merge** (two different reports treated as one) can silently remove an eligible
  study from the review. This is the more harmful error, because nobody screens the record
  that disappeared.
- **A missed duplicate** costs screening time and, if both copies are included, can count a
  study twice. Screening and study linking usually catch it.

Many tools merge on a similarity score with no record of why. ADR-0001 requires every
decision to be logged, explainable and reversible, and humans to make the uncertain calls.

## Decision

1. **Rules, not a model.** Deduplication is a fixed sequence of rules over normalised
   fields. No machine learning and no LLM. The same records and decisions always give the
   same result, byte for byte.
2. **Automatic merges only on strong evidence**, tried in this order:
   1. `same_source_record`: the same record id from the same database (e.g. a re-run).
   2. `doi`, then `pmid`, then `pmcid`: an identical identifier.
   3. `exact_metadata`: identical normalised title, same year and same first-author surname.
   4. `fuzzy_title`: title similarity ≥ `auto_threshold` (default 0.97, Python's
      `difflib.SequenceMatcher` ratio on normalised titles), same year and same first-author
      surname, **and** the titles differ only in British/American spelling (randomised /
      randomized, tumour / tumor, paediatric / pediatric). A character score alone is not
      enough: "supervised" vs "unsupervised exercise" scores 0.98.
3. **Never automatic.** A pair goes to the review queue instead of being merged when the
   identifiers conflict (two different DOIs or PMIDs, even if another identifier matches;
   checked across both whole groups, so a chain A–B–C cannot end with two DOIs in one
   group),
   when either title has fewer than four words, when the year or first author is missing or
   different, when the titles differ by a word, or when the similarity is between
   `review_threshold` (default 0.90) and `auto_threshold`.
4. **Register records are never merged with publications automatically**, not by title and
   not by a shared identifier; the check covers whole groups. A ClinicalTrials.gov record
   and a journal article about the same trial are different reports of one study. Linking
   reports to studies is a later phase, not deduplication. A note counts the identifier
   matches that were not applied, and a person can still merge true duplicates.
5. **Human decisions win.** `sysrev dedup review --merge A B` or `--separate A B` writes a
   `dedup.decision` audit event with the reason. A `separate` decision is a cannot-link
   constraint: no chain of automatic merges may put those two records in one group, and a
   rule-based link that would do so goes to the queue. The latest decision on a pair
   counts, so every decision can be reversed by making the opposite one.
6. **Everything is recorded.** Each run writes `dedup/D00N.json` (groups, every merge with
   its rule, score and reason, every pending pair, the counts, thresholds and method
   version) and a `dedup.run` audit event with the file hash and the hash of every search
   result file it read. Records are grouped, never deleted: the original records stay in
   `search/runs/`.
7. **Blocking for speed.** Titles are compared only within blocks that share a first-author
   surname, the first 24 characters or the last 24 characters of the normalised title.
   Blocks larger than 2,000 records are skipped and a note says so; identifier matching
   still applies to them.

## Consequences

- The review queue will hold some pairs a person can resolve in seconds (e.g. "vs" vs
  "versus", a preprint with a slightly different title). This is the intended cost of
  avoiding silent false merges.
- Missed duplicates are possible where titles differ by a few words and no identifier is
  shared. Screening will see both copies; study linking (later phase) will join them.
- The defaults (0.97 and 0.90, four-word minimum, spelling-only automatic merges) are
  scientific choices. They are recorded in every run and can be changed per run with
  `--auto-threshold` and `--review-threshold`. They were accepted by the maintainer on
  2026-12-20 but are **not yet validated**: validation against labelled duplicate datasets
  is planned for Phase 3 ([VALIDATION](../VALIDATION.md)).
- Changing a rule changes `METHOD_VERSION`, so old runs stay explainable.

## Alternatives considered

- **Merge on any shared identifier.** Rejected: indexing errors do produce wrong PMIDs and
  DOIs; a conflict between identifiers is a signal to ask a person.
- **A learned or LLM classifier.** Rejected for v1: harder to explain and reproduce, and
  no labelled validation data yet. Could be added later as a suggestion that only reorders
  the review queue.
- **Third-party libraries (e.g. fuzzy-matching packages).** Not needed; the standard library
  is enough at review scale, and it keeps the dependency list short.
