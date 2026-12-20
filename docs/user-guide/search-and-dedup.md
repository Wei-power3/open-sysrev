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
  with an API key, as NCBI requires) and retries with back-off on errors, honouring
  `Retry-After`;
- writes the normalised records to `search/runs/S00N.jsonl` and the raw responses to
  `search/raw/S00N/`;
- writes a `search.run` audit event with the query, parameters, the request as sent (keys
  and e-mail addresses removed), endpoint, date, reported total, record count, PubMed's
  query translation, hashes of the records and raw pages, and the protocol hash.

If fewer records come back than the database reported (PubMed's E-utilities return at most
10,000 records per search; `--max-records` also caps a run), **nothing is saved** unless you
pass `--allow-incomplete`, and the log then marks the run INCOMPLETE. For a large PubMed
search, split it (e.g. by publication year) into strategies below the limit.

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
format, encoding and record count. With `--reported-total`, a mismatch with the file's count
is flagged (COUNT MISMATCH). A copy of the file is kept in `search/raw/`. Anything the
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
assessed automatically; registers (item 3) and updates (item 12) also count as met when the
log shows a register search or a re-run. Items about work done outside the tool or needing
a reason (registers searched on their websites, online resources, citation searching,
contacting authors, other methods, the justification for limits, search filters, prior
work, updates, peer review) are **unmet until a person declares them**:

```bash
sysrev search declare 5 --status met --text "Reference lists of included studies screened"
sysrev search declare 6 --status not_applicable --text "No authors or manufacturers contacted"
```

An incomplete run makes item 15 unmet; pairs still waiting in the deduplication queue make
item 16 unmet.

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
word, and similarity between 0.90 and 0.97. Trial-register records are never paired with
publications. See [ADR-0004](../adr/0004-deduplication.md) for the reasoning.

Each decision is an audit event and re-runs deduplication. The latest decision on a pair
counts, so a mistake is undone by making the opposite decision. A `separate` decision also
stops any chain of automatic merges from joining the two records.

## 7. Files and sharing

```
my-review/
  search/
    runs/S001.jsonl     # normalised records; hash in the audit log
    raw/                # raw API pages and import copies; git-ignored
  dedup/D001.json       # groups, merges, queue, counts; hash in the audit log
```

`search/raw/` is git-ignored because it may contain copyrighted abstracts. The normalised
records in `search/runs/` also contain titles and abstracts as supplied by the databases:
check the databases' terms before publishing a review folder that includes them.

Editing a records file after the search is detected: every command that reads it checks
its hash against the audit log.
