# Light systematic review playbook

A set of written instructions that an AI coding agent (Claude Code, Codex, or Gemini in
Antigravity) follows to run a small, careful literature review on one question.

It needs no software install, no paid API and no API key. It uses PubMed, which is free,
and the AI subscription you already have.

> **Status:** v0, a trial. It has not yet been tested on a real review. The open-sysrev
> software in this repository is a separate, paused effort; this playbook does not use it.

---

## What this produces, honestly

A **light review**, closer to what methodologists call a *rapid review* than to a full
Cochrane systematic review. It keeps the core of the scientific method: rules set before
searching, a logged and repeatable search, two independent judges for each paper, data
backed by quotes, and an honest report. It cuts some things, and the report must say so:

- One database (PubMed), not several.
- No grey literature and no hand-searching of reference lists.
- No meta-analysis (pooling numbers). Results are summarised in tables and words.
- AI does the first-pass work; the human settles every disagreement and signs off.

---

## Who does what

| Role | Who | Job |
|---|---|---|
| **Lead** | The agent running this playbook (default: Claude Code) | Does every step and keeps every file. |
| **Second reviewer** | An AI from a **different model family** (e.g. Codex/GPT or Gemini when the lead is Claude), in a **fresh session** | Screens papers, assesses full texts and checks extracted data **without seeing the lead's answers**. |
| **Human** | The person who asked the question | Approves the rules, settles disagreements, signs off the report. |

Two different model families make different mistakes, so their disagreements are
informative. Record both model names in `run_log.md`.

---

## Hard rules (the lead and the second reviewer must follow all of them)

1. **Never invent a paper, number or quote.** Every paper must come from the saved PubMed
   results. Every extracted value must have a word-for-word quote, or be marked.
2. **Never skip a record.** Every row gets a decision and a reason. If there are too many,
   stop and ask the human; never sample silently.
3. **Rules first, frozen.** After the human approves `00_protocol.md`, do not edit it.
   Any later change goes in `00_deviations.md` with the date, the reason, and the human's
   approval.
4. **Save a file at every step.** If a step's file is missing, the step did not happen.
5. **Counts must add up.** Every number in the report must be traceable to a file, and
   the arithmetic must check out (step 7).
6. **Stop at every gate** (marked 🛑) and wait for the human.
7. **Log what you did.** Append one line per action to `run_log.md`: date-time, who
   (lead, second reviewer, human), what, which file.
8. **Free and legal sources only.** No paywall workarounds. Papers you cannot get go on a
   list for the human.
9. **When unsure, say so.** Mark it `unsure`, `unclear` or `not reported`; never guess.
10. **Stop on errors.** If a download fails, a batch is incomplete or counts do not match,
    stop and retry. Never treat partial results as complete.
11. **Each reviewer edits only their own files.** If a file has a gap or error, the reviewer
    who made it repairs it.

---

## Folder layout

Create one folder per review: `reviews/<short-name>/`

```
reviews/<short-name>/
  00_protocol.md             question and rules (frozen after approval)
  00_deviations.md           dated, human-approved changes to the protocol
  01_search_log.md           exact search, date, counts
  02_records_raw.csv         every record PubMed returned, untouched
  02_records.csv             the same records after duplicates are removed
  03a_screen_lead.csv        lead's title/abstract decisions
  03b_screen_second.csv      second reviewer's decisions (made independently)
  03c_screen_final.csv       agreed decisions, with who settled each conflict
  03c_agreement.md           agreement statistics
  04a_fulltext_lead.csv      lead's full-text decisions
  04b_fulltext_second.csv    second reviewer's full-text decisions (independent)
  04c_fulltext_final.csv     agreed full-text decisions
  05_extraction.csv          data table with quotes
  05b_extraction_check.csv   second reviewer's check, with the human's resolution
  06_quality.csv             study quality notes
  07_report.md               the final report
  run_log.md                 one line per action
  fulltext/                  open-access texts (do not commit to a public repository)
```

---

## Step 1: Protocol (the rules) 🛑

Write `00_protocol.md` with these sections, then show it to the human.

- **Question** in one sentence.
- **PICO**: Population, Intervention (or exposure), Comparison, Outcomes. Mark the
  **main outcome**.
- **Include if** and **Exclude if**: short numbered criteria, each with a code (I1, I2…
  and E1, E2…). Example: `E3: not a primary study (review, editorial, commentary)`.
- **Study designs** accepted (e.g. trials, cohort studies, before/after studies).
- **Date range and languages.**
- **Data to extract**: the list of fields for step 5.
- **Planned search** (draft of step 2), and if possible 2–3 known relevant papers the
  search should find.

🛑 **Gate 1.** Wait for the human to approve or edit. Then add the line
`Approved by <name> on <date>` at the top and treat the file as frozen.

---

## Step 2: Search

1. Build the PubMed search. Combine synonyms within each concept with `OR`. Combine the
   concepts needed to identify the question (usually population and intervention) with
   `AND`. **Do not require an outcome or comparison term** unless the human approves that,
   because many relevant abstracts do not mention them. Use MeSH terms plus free-text
   words in title/abstract (`[tiab]`). Apply the protocol's date and language limits.
2. Run it through PubMed's free E-utilities. Without a key, NCBI allows at most 3 requests
   per second from one IP address; stay under that and wait and retry on a rate-limit
   error.

   ```bash
   # count and IDs
   curl -s "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&retmax=10000&retmode=json&term=<URL-encoded query>"
   # records, in batches of up to 200 IDs
   curl -s "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&retmode=xml&id=<id1,id2,...>"
   ```

3. **Check the search.** If the protocol lists known relevant papers, confirm the search
   finds them. If not, show the human and propose a fix.
4. **Size check.** If the count is over **300**, stop. Do not narrow the search just to get
   under 300. Show the human the count and a proposed change, with what it would likely
   leave out. Rerun only after the human approves. Keep both searches in the log and
   record the change in `00_deviations.md`.
5. Save every record to `02_records_raw.csv`, with columns
   `pmid, doi, pmcid, title, abstract, year, journal, authors, publication_type`.
   Leave a cell empty if PubMed has no value. Take `pmcid` from the XML's article ID list.
   Do not edit titles or abstracts. **Check that the PMIDs fetched exactly match the
   PMIDs the search returned.**
6. Remove duplicates into `02_records.csv`. Same PMID: remove. Same DOI but different
   PMID: check by hand (title, authors, year) before removing, because DOIs are sometimes
   wrong. Log each removed PMID and why.
7. Write `01_search_log.md`:
   - database and interface (PubMed via E-utilities),
   - the **exact** query string, copied character for character,
   - date and time run (with time zone),
   - count returned, count saved (they must match), duplicates removed,
   - limits applied, and whether the known papers were found.

---

## Step 3: Title and abstract screening

The aim is to keep everything that *might* fit. A wrong exclusion loses a study for good;
a wrong inclusion only costs a full-text read.

### 3a. Lead screens

For **every** row in `02_records.csv`, write a row to `03a_screen_lead.csv`:

`pmid, decision, criterion, reason`

- `decision` is `include`, `exclude` or `unsure`.
- `criterion` is the code from the protocol (e.g. `E3`); for `include`/`unsure` write `-`.
- `reason` is one short sentence about this paper.
- Judge from the title and abstract only. No abstract → `unsure`.

Save the file before the second reviewer starts.

### 3b. Second reviewer screens, independently

The human opens a **fresh session** with an AI from a different model family. That
session should see only the playbook, the protocol and the records: not the lead's
decisions, the run log, or any summary from the lead. Give it this prompt:

> You are the second reviewer for a literature review. Read `playbook/PLAYBOOK.md` (hard
> rules and step 3) and `reviews/<short-name>/00_protocol.md`. Screen every record in
> `reviews/<short-name>/02_records.csv` and write `03b_screen_second.csv` with the same
> columns as step 3a. **Open no other file in `reviews/<short-name>/`.** Change no other
> file. When done, report your model name and the number of rows you wrote.

If the human cannot make sure the second reviewer was kept apart from the lead's answers,
the report must say so.

### 3c. Compare and settle

1. Check that both files contain exactly the same set of PMIDs as `02_records.csv`, each
   once. If not, the reviewer who made the gap repairs it.
2. Treat `unsure` as `include` (both mean "read the full text"). A **disagreement** means
   one reviewer says `exclude` and the other says `include` or `unsure`.
3. Write `03c_agreement.md` with:
   - the 2×2 counts (both include, both exclude, lead-only include, second-only include),
   - percentage agreement,
   - **Cohen's kappa** (κ), which corrects agreement for chance:
     `κ = (po − pe) / (1 − pe)`, where `po` is the share of records where both agree and
     `pe = (lead_incl × second_incl + lead_excl × second_excl) / N²`.
     If `pe = 1` or `N = 0`, write "κ not calculable" and give raw agreement only.
     κ can look low when almost all records are excluded, so report it next to the 2×2
     counts rather than judging it alone.
4. Both `exclude` → excluded. Both `include`/`unsure` → go to full text.
5. Show the human every disagreement in a short table (title, both decisions and reasons).

🛑 **Gate 2.** The human decides each disagreement. Write `03c_screen_final.csv`:
`pmid, lead, second, final, settled_by, reason`.

---

## Step 4: Full-text assessment

1. For each record still in, try to get the full text **legally and free**:
   - if it has a `pmcid`, fetch it from Europe PMC:
     `https://www.ebi.ac.uk/europepmc/webservices/rest/<PMCID>/fullTextXML`
     and check the response really is this article's full text, not an error or only
     metadata (only Europe PMC's open-access subset is served this way);
   - otherwise, or if that fails, look for a legal free copy (e.g. the publisher's page
     marked open access);
   - record each source tried. If none works, mark it `not retrieved`.
2. 🛑 Give the human the `not retrieved` list. They may supply PDFs (put them in
   `fulltext/`) or accept that those papers are missing.
3. **Lead assesses.** Write `04a_fulltext_lead.csv`, one row per report sought:
   `pmid, study_id, retrieved (yes/no), final, criterion, reason`.
   - `retrieved = no` → `final = not assessed`, criterion blank. A paper you could not
     read is never `include` or `exclude`.
   - `retrieved = yes` → `final` is `include` or `exclude`. Give **one main reason** per
     exclusion, using the protocol codes.
   - `study_id`: several papers can report the same study (e.g. a trial and its follow-up).
     Give them the same `study_id` (e.g. first author + year of the main paper).
4. **Second reviewer assesses independently.** In a fresh session, as in 3b, the second
   reviewer reads every retrieved full text and the protocol, and writes
   `04b_fulltext_second.csv` with the same columns. It must not open `04a_fulltext_lead.csv`.
5. Compare. Show every disagreement (in decision or in `study_id`) to the human.

🛑 **Gate 3.** The human settles each disagreement. Write `04c_fulltext_final.csv`:
`pmid, study_id, retrieved, lead, second, final, criterion, settled_by, reason`.

---

## Step 5: Data extraction

1. For each included **study** (`study_id`), fill one row of `05_extraction.csv` with the
   protocol's fields, drawing on all its reports. Always include: `study_id, pmids,
   design, country, setting, participants (n), intervention, comparison, outcome, result,
   follow-up`.
2. **Every value has two companion columns:** `<field>_quote` (word-for-word from the
   paper) and `<field>_where` (PMID plus section, table or page). If the paper does not
   report it, write `not reported`. If you believe it is reported but cannot find a
   supporting quote, write `quote not located`; these must be resolved at gate 4.
3. Copy numbers exactly as written, with units, confidence intervals and p-values. Do not
   calculate new numbers here.
4. **Second reviewer checks** each value: does the quote exist in the paper, and does it
   support the value? Write `05b_extraction_check.csv`:
   `study_id, field, verdict (ok/wrong/quote-not-found), note, human_resolution`.
   - 10 studies or fewer: check every value.
   - More than 10: check the main outcome for every study, plus a random 20% of the other
     values. Save the list of sampled cells and how they were chosen.
5. 🛑 **Gate 4.** The human resolves every `wrong`, `quote-not-found` and
   `quote not located`, and the result is written in `human_resolution`. The lead applies
   the corrections to `05_extraction.csv` before step 6.

---

## Step 6: Study quality (light)

For each included study, write `06_quality.csv`:

`study_id, design, how groups were formed, missing data, how the outcome was measured,
selective reporting, funding/conflicts, overall concern (low/some/high), rationale`

- For each item, give a short judgement and the passage it rests on. The judgement is
  yours; the quote is only the evidence for it.
- If the paper does not give enough information, write `unclear` and say what is missing.
- This is an AI-drafted aid, **not** a formal RoB 2 or ROBINS-I assessment, and the report
  must say so. The human confirms or changes each `overall concern`.

---

## Step 7: Synthesis and report 🛑

### Summarise

- Group studies by outcome (and by design if mixed). Say **how** you grouped them.
- For each outcome, give a table of each study's effect estimate and its uncertainty
  (confidence interval) as reported, with its design, size and quality concern. Then
  describe in plain words what the studies show, how consistent they are, and what may
  explain differences.
- Do not treat a large study as reliable just because it is large; a large, biased study
  can mislead.
- No pooling of numbers. No claims beyond what the extracted data shows.

### Check the counts (PRISMA 2020 flow)

Fill these numbers **from the files**, then check each line:

| Box | Source | Check |
|---|---|---|
| Records identified (PubMed) | `02_records_raw.csv` rows | = count in search log |
| Duplicates removed | raw − `02_records.csv` rows | matches the log |
| Records screened | `03c_screen_final.csv` rows | = identified − duplicates |
| Records excluded | `03c` final = exclude | |
| Reports sought for retrieval | `03c` final ≠ exclude | = screened − excluded |
| Reports not retrieved | `04c` retrieved = no | |
| Reports assessed for eligibility | `04c` retrieved = yes | = sought − not retrieved |
| Reports excluded, by reason | `04c` final = exclude, grouped by criterion | reasons add up |
| Reports included | `04c` final = include | = assessed − excluded |
| **Studies included** | unique `study_id` among included reports | ≤ reports included |

If any check fails, fix the files before writing the report.

### Write `07_report.md`

1. **Question and short answer**, with how sure we are, in plain words.
2. **Methods**: protocol date and any deviations; the search (exact string in an
   appendix); independent screening and full-text assessment by two AI reviewers from
   different model families, with human resolution; κ; extraction with quote checks
   (and their coverage); quality notes.
3. **PRISMA flow** as a simple text or Mermaid diagram with the checked numbers.
4. **Results**: study table, then outcome-by-outcome summary.
5. **Limitations** (always include): one database; AI screening and extraction; light
   quality assessment; papers not retrieved; extraction values not checked (if sampled);
   whether reviewer independence could be confirmed; any deviations from the protocol.
6. **AI use statement**: which tools and models did which steps, and what the human
   checked.
7. **References**: only papers in `02_records.csv`, with PMID.

🛑 **Gate 5.** The human reads and signs off. Add `Signed off by <name> on <date>`.

---

## Final checklist (the lead fills this in at the end of `07_report.md`)

- [ ] Protocol approved before the search and never edited; deviations dated and approved
- [ ] Exact search string, date and counts logged; fetched PMIDs match the search
- [ ] Every record has a lead and a second-reviewer screening decision
- [ ] Second reviewer used a different model family and worked without the lead's answers
      (or the report says this could not be confirmed)
- [ ] κ and 2×2 counts reported; every disagreement settled by the human
- [ ] Every full-text report has two independent decisions; unretrieved reports marked
      "not assessed"; exclusions have one coded reason each
- [ ] Reports linked to studies by `study_id`
- [ ] Every extracted value has a quote and location or a marker; checks done as specified,
      with unchecked values disclosed; all problems resolved by the human
- [ ] Every PRISMA number traced to a file, and the arithmetic checks out
- [ ] Limitations and AI use statement included
- [ ] Human signed off

---

## How to start

In Claude Code (or another agent), from the repository folder:

> Follow `playbook/PLAYBOOK.md` to review this question: **<your question>**. Use the
> folder `reviews/<short-name>/`. Start with step 1 and stop at each gate.
