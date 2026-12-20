# Search and deduplication

This guide covers Phase 2: writing search strategies into the protocol, running them
through database APIs, importing exports from other databases, the PRISMA-S search log and
report, the PRESS worksheet, and deduplication.

The rule throughout: **the tool records and checks; people decide.** It runs the exact
query the protocol states, never rewrites a query for another database, and never
"approves" a search.

## 1. Write the strategies into the protocol

Each database search is an entry under `search.strategies` in `protocol.yaml`:

```yaml
search:
  draft_database: MEDLINE
  draft_strategy: '"knee osteoarthritis"[tiab] AND exercise*[tiab]'
  strategies:
    - id: medline
      database: MEDLINE          # as it should appear in the report and PRISMA flow
      interface: PubMed          # PRISMA-S item 1: the platform
      connector: pubmed          # optional: run it from the tool through the API
      query: '("knee osteoarthritis"[tiab] OR "Osteoarthritis, Knee"[mh]) AND exercis*[tiab]'
      parameters: {datetype: pdat, mindate: "2000", maxdate: "3000"}   # extra API parameters
      limits: ["Publication date from 2000"]
      filters: ["None"]
    - id: embase
      database: Embase
      interface: Ovid
      query: |
        1. exp knee osteoarthritis/
        2. exercise.ti,ab.
        3. 1 and 2
      filters: ["Cochrane RCT filter for Embase"]
```

Connectors: `pubmed`, `europepmc`, `openalex`, `semanticscholar`, `crossref`,
`clinicaltrials`. A strategy without a connector is run on the database platform and its
export imported (section 4).

Write one strategy per database, in that database's own syntax. The tool does **not**
translate queries between databases: translation needs a searcher's judgement (subject
headings, field codes and operators differ), so each translation is a strategy in its own
right.

`parameters` must not hold API keys, tokens or e-mail addresses: the protocol is shared and
hashed, so validation refuses them. Put them in the search configuration (section 3).
Detection goes by parameter **name** (`api_key`, `token`, `secret`, `password`, `email`,
`mailto` and similar): a secret placed under an unrelated name cannot be recognised, so
never put one in the protocol.

Strategies are part of the protocol, so add them before `sysrev protocol lock`, or record
them later with `sysrev protocol amend`. Every search refuses to run against an unlocked
protocol and records the protocol hash it ran against.

## 2. Check syntax and prepare peer review

```bash
sysrev search check --dir my-review
sysrev search press --dir my-review -o press-worksheet.md
```

`search check` finds mechanical problems: unbalanced parentheses or quotes, typographic
quotes, two operators in a row, an operator with nothing on one side, lower-case `and`/`or`,
mixed AND/OR without parentheses, `NOT` (a note), unknown PubMed field tags, PubMed
truncation with fewer than four letters, and in numbered (Ovid-style) strategies, wrong
numbering and references to lines that do not exist yet. It exits with status 1 when it
finds an error. A clean result is not a peer review.

`search press` writes a worksheet structured on the six PRESS 2015 elements (McGowan et al.,
2016) for each strategy, with the syntax findings attached, for a second searcher to fill
in. The Cochrane Handbook (chapter 4, section 4.2.2) says all search strategies should be
peer reviewed before they are run. When the review is done, record it as PRISMA-S item 14:

```bash
sysrev search declare 14 --status met --text "Peer reviewed by A. Librarian with PRESS 2015, 2027-01-08"
```

## 3. Run API searches

```bash
sysrev search run medline --dir my-review          # by strategy id
sysrev search run pubmed --dir my-review           # or by connector, if only one strategy uses it
```

Each run:

- sends the strategy's query and parameters exactly as written;
- pages through all results, with polite rate limits (PubMed: 3 requests per second, 10
  with an API key, as NCBI requires) and retries with back-off on errors. A `Retry-After`
  header (seconds or a date) is honoured in full; if it asks for more than 10 minutes, the
  search stops with a message instead of retrying early;
- writes the normalised records to `search/runs/S00N.jsonl` and the raw responses to
  `search/raw/S00N/`;
- writes a `search.run` audit event with the query, parameters, the request as sent (keys
  and e-mail addresses removed), endpoint, date, reported total, record count, PubMed's
  query translation, hashes of the records and raw pages, and the protocol hash.

**Equal counts alone do not prove a search is complete.** If a database repeats a page or
its results change while the tool is paging, duplicates can stand in for missing records.
So each run also tracks record ids and continuation tokens: a repeated token, a page with
nothing new, or a record returned twice makes the run incomplete. A database that reports
no total gives a run whose completeness is unknown, which also counts as incomplete.

If fewer records come back than the database reported (PubMed's E-utilities return at most
10,000 records per search; `--max-records` also caps a run), **nothing is saved** unless you
pass `--allow-incomplete`, and the log then marks the run INCOMPLETE. For a large PubMed
search, split it (e.g. by publication year) into strategies below the limit.

OpenAlex needs a free API key to page past the first page of results (checked on
2026-12-20); without one, a search with more results than one page stops with a message.

Crossref's `query` is relevance-ranked free text, not a Boolean search; the run notes say
so. Semantic Scholar's bulk-search totals are approximate.

### Configuration (contact details and keys)

Nothing is hard-coded. Set environment variables, or a YAML file at
`~/.config/open-sysrev/config.yaml` (or the path in `SYSREV_CONFIG`):

```yaml
contact_email: team@example.org     # sent to OpenAlex, Crossref and Europe PMC as their polite-use contact
ncbi: {tool: open-sysrev, email: team@example.org, api_key: ...}
openalex: {api_key: ...}
semantic_scholar: {api_key: ...}
```

Environment variables override the file: `SYSREV_CONTACT_EMAIL`, `SYSREV_NCBI_TOOL`,
`SYSREV_NCBI_EMAIL`, `SYSREV_NCBI_API_KEY`, `SYSREV_OPENALEX_API_KEY`,
`SYSREV_S2_API_KEY`. The audit log records only whether each item was configured, never the
value.

## 4. Import exports from other databases

For Embase, CENTRAL, CINAHL, Web of Science, Scopus and any database searched on its own
platform, export the results and import the file:

```bash
sysrev search import embase-2027-01-10.ris --strategy embase --date-searched 2027-01-10 \
  --reported-total 412 --dir my-review
```

Formats: RIS, MEDLINE/NBIB (PubMed's "PubMed format"), and CSV or tab-delimited text
(Scopus CSV, Web of Science tab-delimited, and others with recognisable column names). The
format is detected from the extension or content; override with `--format`. The import is
recorded like an API search: database, date searched, export date, file name and hash,
format, encoding and record count. **Always give `--reported-total`** (the hit count the
database showed): a mismatch with the file's count is flagged (COUNT MISMATCH), and without
it the tool prints a warning and logs that the count was not checked.

Parsing is strict where a mistake could lose records silently. A CSV/TSV row with more or
fewer cells than the header, a duplicated column name or broken quoting stops the import.
In MEDLINE files, records are separated by blank lines, so a record without a PMID is never
folded into its neighbour, and a repeated single-use tag (PMID, TI, BTI, CTI, AB, DP, JT,
TA, SO) in one record stops the import. Some mistakes cannot be seen in the file at all: a
record without a PMID and with no blank line before it, whose tags do not overlap with its
neighbour's, reads like one valid record. So **a MEDLINE import needs `--reported-total`**
and is refused unless the count matches; nothing is saved otherwise. A copy of the file is kept in `search/raw/`. Anything the
parser skipped (unknown columns, stray lines, a non-UTF-8 file) is listed in the notes.

## 5. Search log and PRISMA-S report

```bash
sysrev search log --dir my-review                     # table
sysrev search log --format markdown --dir my-review   # every query verbatim
sysrev search prisma-s --dir my-review -o prisma-s.md
```

The PRISMA-S report lists all 16 items (Rethlefsen et al., 2021) as **met**, **unmet** or
**not applicable**, with the evidence for each. Items the tool can check from the log
(databases and platforms, full strategies, dates, total records, deduplication) are
assessed automatically; updates (item 12) also count as met when the log shows a re-run, and
registers (item 3) when every register the protocol lists is in the log (otherwise the
missing ones are named and need a declaration). Search filters (item 10) always need a
declaration that cites each published filter and says whether it was modified: a filter
name in the strategy is not a citation. Items about work done outside the tool or needing
a reason (registers searched on their websites, online resources, citation searching,
contacting authors, other methods, the justification for limits, search filters, prior
work, updates, peer review) are **unmet until a person declares them**:

```bash
sysrev search declare 5 --status met --text "Reference lists of included studies screened"
sysrev search declare 6 --status not_applicable --text "No authors or manufacturers contacted"
```

An incomplete run makes item 15 unmet. Item 16 is unmet while pairs wait in the
deduplication queue, and also when searches were added or changed after the last
deduplication run.

## 6. Deduplicate

```bash
sysrev dedup run --dir my-review
sysrev dedup review --dir my-review
sysrev dedup review --merge S001/4 S003/12 --reason "same trial; preprint title" --dir my-review
sysrev dedup review --separate S001/7 S002/9 --reason "different follow-up reports" --dir my-review
```

Record keys are `<search run>/<position>`. `dedup run` groups duplicate records and prints
the counts for the PRISMA flow diagram (identified per database, duplicates removed, unique
records, pairs awaiting review). It never deletes a record.

Automatic merges need strong evidence: the same record id from the same database, the same
DOI, PMID or PMCID, the same normalised title, year and first author, or a near-identical
title (similarity ≥ 0.97) with the same year and first author that differs only in
British/American spelling. Everything uncertain goes to the review queue: conflicting
identifiers, short titles, missing or different years or authors, titles that differ by a
word, and similarity between 0.90 and 0.97. Every check covers whole groups, not only the
two records being compared: a chain of matches can never put two different DOIs or PMIDs
in one group. Trial-register records are never merged with publications automatically, even
when they share an identifier. See [ADR-0004](../adr/0004-deduplication.md) for the
reasoning.

These defaults are **not yet validated**. Validation against labelled duplicate datasets is
planned for Phase 3.

Each decision is an audit event and re-runs deduplication. The latest decision on a pair
counts, so a mistake is undone by making the opposite decision. A `separate` decision also
stops any chain of automatic merges from joining the two records.

## 7. Files and sharing

```
my-review/
  search/
    runs/S001.jsonl        # full normalised records; NOT committed by default
    runs/S001.index.jsonl  # record ids and hashes only; committed
    runs/.gitignore        # keeps full records out of git (delete it to opt in)
    raw/                   # raw API pages and import copies; always git-ignored
  dedup/D001.json          # groups, merges, queue, counts; hash in the audit log
```

**Record content is not committed by default.** Titles, abstracts and author lists come
from the databases and may be copyrighted. So `search/runs/*.jsonl` is git-ignored, and
each search also writes a slim index (`S001.index.jsonl`: record key, database, source id,
DOI, PMID, PMCID and hashes, no text) that is committed. Its hash is in the audit log, so a
shared review folder stays verifiable without the records:

```bash
sysrev search verify --dir my-review
```

`search verify` checks every index against the audit log, and the full records too where
they are present. Commands that need the records themselves (deduplication, review)
explain what is missing when a folder holds only the indexes.

**Sharing full records is an explicit opt-in.** Check the terms of every database you
searched first; many do not allow abstracts to be redistributed. Then delete
`search/runs/.gitignore`. The tool creates that file only when `search/runs/` is first
made, so your choice stands for later searches. `search/raw/` stays git-ignored either way.

Editing a records file or an index after the search is detected: every command that reads
one checks its hash against the audit log.
