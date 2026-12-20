# Methodology

This document states the methodological standard that each stage of `open-sysrev` will
implement, and what the tool will do to meet it. **Everything in the "What the tool will do"
column is planned, except the protocol stage (built in Phase 1) and the search stage (built
in Phase 2); the stage sections below say exactly what is built.** The standards are the contract:
code that cannot meet them will not be merged.

Scope for v1: systematic reviews of the effects of health and clinical interventions,
following the *Cochrane Handbook for Systematic Reviews of Interventions* [H].

Reference keys in square brackets (e.g. [1]) point to the [References](#references) section.
Every reference was checked against its original record on the date given there; any item
that could not be fully verified is marked **(unverified)**.

## Summary table

| Stage | Standard(s) | What the tool will do (planned) |
|---|---|---|
| Protocol | PRISMA-P 2015 [1, 2]; PROSPERO registration fields; PICO framing [H ch. 3] | Versioned YAML protocol validated against a schema; content hash at lock; every change after lock recorded as a dated, justified deviation; PRISMA-P checklist and a PROSPERO-style export that reports which fields are filled or missing |
| Search | PRISMA-S [3]; PRESS 2015 [4]; Cochrane Handbook ch. 4 [H, H4] | **Built:** multi-database search with exact strings, platforms, dates and hit counts logged; import of exports from other platforms; syntax checks and a PRESS worksheet for human peer review; PRISMA-S report; auditable, reversible deduplication. No automatic query translation |
| Screening | Dual independent screening [H ch. 4; 5]; Cohen's κ [6]; stopping rules for prioritised screening [7, 8] | Two independent reviewers per record (human + human, human + AI, or AI + AI for piloting only); blinded until both decide; κ and percentage agreement reported; conflict queue resolved by a human; exclusion reasons required at full text; optional ASReview active learning with a pre-specified stopping rule (e.g. SAFE) |
| Full text | Legal access only | Open-access retrieval (Unpaywall, PubMed Central, Europe PMC); manual upload otherwise; file hashes and provenance logged |
| Extraction | Cochrane Handbook ch. 5 [H] | Extraction forms generated from the protocol; every extracted value carries a verbatim quote and page/location; second independent extraction with discrepancy report; human adjudication |
| Risk of bias | RoB 2 for randomised trials [9; H ch. 8]; ROBINS-I for non-randomised studies [10; H ch. 25] | Signalling questions pre-filled with quoted evidence as *suggestions*; the tool's published algorithms propose a domain judgement; a human confirms or overrides every domain and overall judgement |
| Synthesis | Cochrane Handbook ch. 10 [H]; REML τ² [11]; Hartung-Knapp(-Sidik-Jonkman) CIs [12, 13]; I² [14]; prediction intervals [15]; small-study effects [16, 17]; SWiM [18] | Random-effects meta-analysis with REML τ² and Hartung-Knapp confidence intervals by default; τ², I² and prediction intervals reported; pre-specified subgroup and sensitivity analyses only; funnel plot and Egger test only when k ≥ 10; SWiM-compliant narrative synthesis when pooling is inappropriate; numerical cross-check against R `metafor` [19] |
| Certainty | GRADE [20, 21]; Cochrane Handbook ch. 14 [H] | GRADE domain worksheet per outcome (risk of bias, inconsistency, indirectness, imprecision, publication bias; upgrading domains where applicable); Summary of Findings table; human sign-off required |
| Reporting | PRISMA 2020 [22] (statement, abstract checklist, flow diagram); PRISMA-S [3] | PRISMA flow diagram generated from logged counts; PRISMA 2020 checklist pre-filled with locations; methods text drafted from the audit log, including an AI-use disclosure aligned with RAISE [23, 24] |

## Stage-by-stage detail

### 1. Protocol

**Standard.** PRISMA-P 2015 is a 17-item checklist for systematic review protocols [1], with an
explanation and elaboration paper [2]. Cochrane reviews define eligibility using PICO
(population, intervention, comparator, outcome) and pre-specify how studies will be grouped
for synthesis [H ch. 3].

**Why it matters.** A protocol written and registered before the review starts guards against
selective reporting and data-driven changes to methods.

**Implementation (built in Phase 1).** See the
[protocol and audit user guide](user-guide/protocol-and-audit.md).
- A YAML protocol validated against a typed schema whose fields map to PRISMA-P 2015 items and
  PROSPERO registration fields. Eligibility criteria and outcomes carry IDs that later stages
  cite. `lock` refuses until every PRISMA-P item from 6 to 17 is filled, except the conditional
  items 15c and 15d (this includes the draft search strategy, data management, data items, the
  risk-of-bias tools, level and use in synthesis, and meta-bias plans).
- `lock` computes a content hash and records it in the protocol and the audit log. After lock,
  the content can only change through a recorded *amendment*: what changed, why, when, by
  whom, and the hashes before and after. Any unrecorded change is refused. (The PRISMA-P
  checklist calls this "amendments"; a later departure from the protocol *during* the review
  is often called a deviation. Both are recorded the same way.)
- PROSPERO-style Markdown export listing which fields are filled or missing, with a separate,
  provisional registration-readiness check. Since Phase 2 the field names and sections follow
  the 2025 PROSPERO record layout (the new system went live on 24 February 2025 [P1]),
  checked against a public 2025 record [P2] on 2026-12-20. Which fields the 2025 form makes
  mandatory could not be verified, because the form is only visible after login, so every
  field the tool can fill is checked (**unverified**). The stage-of-review list uses the 2025
  wording from the same record; pre-2025 stage names still load (so earlier locks stay
  valid) but are flagged before registration. Under the 2025 system a named
  guarantor must approve the record and all team members must confirm it [P3]. The tool does
  not submit to PROSPERO. **Planned:** carrying amendments into the final report (Phase 6).

### 2. Search

**Standards.** PRISMA-S is a 16-item extension for reporting literature searches [3]. PRESS 2015
is the evidence-based checklist for peer review of electronic search strategies, built on six
elements: translation of the research question; Boolean and proximity operators; subject
headings; text word search; spelling, syntax and line numbers; and limits and filters [4].
The Cochrane Handbook chapter 4 sets out sources and methods for searching and selecting
studies, and says that all search strategies should be peer reviewed before they are run
(section 4.2.2) [H4].

**Implementation (built in Phase 2).** See the
[search and deduplication guide](user-guide/search-and-dedup.md).
- Search strategies are part of the locked protocol: one per database, in that database's
  syntax. Every search refuses to run against an unlocked protocol and records the protocol
  hash.
- API connectors: PubMed (NCBI E-utilities, within NCBI's published rate limits), Europe PMC,
  OpenAlex, Semantic Scholar, Crossref and ClinicalTrials.gov (API v2). Databases without an
  open API (e.g. Embase, CENTRAL, CINAHL, Web of Science, Scopus) are supported by importing
  RIS, MEDLINE/NBIB or CSV exports, recorded like an API search (database, date, export
  date, file hash, count).
- For every search: database, platform, full search string as run, parameters, date, limits
  and filters, reported and retrieved counts, and hashes of the records and raw responses are
  written to the audit log. A search that retrieves fewer records than the database reported
  is refused unless the user accepts it, and is then marked incomplete.
- **No automatic query translation.** Translating a strategy between databases needs a
  searcher's judgement; each translation is written by a person as its own strategy. The tool
  offers syntax checks only.
- A PRESS 2015 worksheet for a second searcher, with automated syntax notes attached. The
  tool never marks a search as peer reviewed; a person declares it (PRISMA-S item 14).
- A PRISMA-S report: each of the 16 items is met, unmet or not applicable. Items that depend
  on work outside the tool, or on a justification, are unmet until a person declares them.
- Rule-based, deterministic deduplication. Only strong evidence merges records
  automatically; uncertain pairs go to a human review queue; every merge records its rule and
  reason; human decisions are audit events and reversible. Rationale and defaults:
  [ADR-0004](adr/0004-deduplication.md). The defaults are **not yet validated**;
  validation against labelled duplicate datasets is planned for Phase 3.
- Completeness is not inferred from equal counts alone: repeated pages, repeated tokens and
  records returned twice make a run incomplete, and a missing total makes it unknown.
- Titles and abstracts are not committed to the review folder by default (copyright); a
  slim index of record ids and hashes is, so the audit trail stays verifiable.

**Planned.** Linking several reports (e.g. a trial registration and its publications) to one
study; search updates that show only new records; validation of deduplication.

### 3. Screening (title/abstract and full text)

**Standards.** Cochrane recommends that study selection be done by at least two people
independently, with a process for resolving disagreements [H ch. 4]. A methodological
systematic review found that single screening misses substantially more studies than
double screening: across the included evaluations, single screening missed a median of 5% of
relevant studies (range 0–58%) [5]. Agreement between
reviewers is commonly summarised with Cohen's κ [6].

**Active learning and stopping.** Prioritised screening with active learning (e.g. ASReview [7])
can surface relevant records early, but a review that stops before screening everything must
use a pre-specified, documented stopping rule. The SAFE procedure is one published, conservative
set of stopping heuristics [8].

**Planned implementation.**
- Two independent decisions per record; neither reviewer sees the other's decision until both
  have decided.
- Reviewer configurations: human + human (reference standard), human + AI, or AI + AI (piloting
  and validation only; flagged in the report and not allowed as the final configuration by
  default).
- Cohen's κ (with confidence interval) and raw percentage agreement reported per stage.
- All conflicts go to a human-resolved queue. Full-text exclusions require a reason from a
  protocol-defined list (PRISMA 2020 item 16b and flow diagram).
- If active learning is used, the stopping rule must be declared in the protocol before
  screening starts; when it triggers, the tool records the rule, the counts, and the
  remaining unscreened records.

### 4. Full text

**Planned implementation.** Retrieval only through legal open-access routes (Unpaywall,
PubMed Central, Europe PMC) or manual upload by the reviewer. Each file is hashed and its source
recorded. No paywall circumvention.

### 5. Data extraction

**Standard.** Cochrane Handbook chapter 5 covers what data to collect, piloting of forms, and
extraction by more than one person to reduce errors [H].

**Planned implementation.**
- Extraction forms generated from the protocol's outcomes and study characteristics.
- An extracted value without a verbatim supporting quote and location is rejected
  ("quote-grounding"). Quotes are checked for exact presence in the source text.
- A second, independent extraction (human or AI) and an automatic discrepancy report; every
  discrepancy adjudicated by a human.

### 6. Risk of bias

**Standards.** RoB 2 for randomised trials [9; H ch. 8]: five domains (randomisation process;
deviations from intended interventions; missing outcome data; measurement of the outcome;
selection of the reported result), assessed per result. ROBINS-I for non-randomised studies of
interventions [10; H ch. 25]. A revised ROBINS-I version 2 was released in 2025 (announced by
Cochrane; journal publication not verified here — **unverified**); the tool will track the
official tool documents at riskofbias.info.

**Planned implementation.** The tool pre-fills signalling questions with quoted evidence from
the full text and applies the published algorithms to *suggest* a domain judgement. A human
must confirm or override every domain-level and overall judgement; both the suggestion and the
final human judgement are logged. No AI-only risk-of-bias judgement can be exported as final by
default.

### 7. Synthesis

**Standards.** Cochrane Handbook chapter 10 covers meta-analysis [H]. Defaults chosen from the
methodological literature:
- **Between-study variance (τ²):** restricted maximum likelihood (REML), one of the estimators
  recommended over DerSimonian-Laird in a comprehensive review of τ² estimators [11].
- **Confidence interval for the pooled effect:** Hartung-Knapp [12] (also called
  Hartung-Knapp-Sidik-Jonkman), which keeps error rates closer to nominal than the standard
  DerSimonian-Laird approach, particularly with few studies [13]. Caution remains warranted
  with very few studies of unequal size [13].
- **Heterogeneity:** τ² and I² [14] reported together; **prediction intervals** reported for
  random-effects meta-analyses [15].
- **Small-study effects:** funnel plots and Egger's regression test [16] only when there are at
  least 10 studies, following published recommendations [17].
- **Synthesis without meta-analysis:** when pooling is not appropriate, a narrative synthesis
  reported to the SWiM guideline (9 items) [18].

**Planned implementation.** Python implementation with a numerical cross-check against R
`metafor` [19] on reference datasets (see [VALIDATION.md](VALIDATION.md)). Subgroup and
sensitivity analyses run only if pre-specified in the protocol; post hoc analyses are labelled
as such.

### 8. Certainty of evidence

**Standard.** GRADE rates certainty of evidence for each outcome across risk of bias,
inconsistency, indirectness, imprecision and publication bias, and presents results in
Summary of Findings tables [20, 21; H ch. 14].

**Planned implementation.** A per-outcome GRADE worksheet populated from the synthesis and
risk-of-bias results, with each downgrade or upgrade requiring a written human rationale.
Summary of Findings table export. Human sign-off required before export.

### 9. Reporting

**Standard.** PRISMA 2020: 27-item checklist, abstract checklist, and revised flow diagrams
[22]. Search reporting per PRISMA-S [3].

**Planned implementation.** The PRISMA flow diagram is generated only from counts in the audit
log, so every number is traceable. The PRISMA 2020 checklist is pre-filled with the location of
each item. The methods section is drafted from the audit log, including a statement of how AI
was used, which models and prompt versions, and how outputs were checked, consistent with the
joint position statement and RAISE [23, 24].

## References

Verification: each journal article below was checked against its PubMed record (title,
authors, journal, volume, pages, DOI) on 2026-12-20. Non-PubMed items were checked against the
publisher or repository record on the same date. Items marked **(unverified)** could not be
fully confirmed.

- **[H]** Higgins JPT, Thomas J, Chandler J, Cumpston M, Li T, Page MJ, Welch VA (editors).
  *Cochrane Handbook for Systematic Reviews of Interventions*. Version 6.5 (updated August
  2024). Cochrane, 2024. Available from https://www.cochrane.org/handbook. A corrections
  release, version 6.5.1 (2025), is listed on the Handbook's versions page. Print edition:
  2nd edition, Chichester (UK): John Wiley & Sons, 2019. Chapters referred to: 3 (eligibility
  criteria and grouping), 4 (searching for and selecting studies), 5 (collecting data),
  8 (risk of bias in randomised trials), 10 (analysing data and undertaking meta-analyses),
  12 (synthesis using other methods), 14 (Summary of Findings and GRADE), 25 (risk of bias in
  non-randomised studies). *Version and editors verified; chapter 10 title verified; other
  chapter numbers/topics given from the Handbook's v6 structure and not individually
  re-checked against v6.5.1 (partly unverified).*
- **[H4]** Lefebvre C, Glanville J, Briscoe S, Featherstone R, Littlewood A, Metzendorf M-I,
  Noel-Storr A, Paynter R, Rader T, Thomas J, Wieland LS. Chapter 4: Searching for and
  selecting studies. In: Higgins JPT, Thomas J, Chandler J, Cumpston M, Li T, Page MJ, Welch
  VA (editors). *Cochrane Handbook for Systematic Reviews of Interventions*. Version 6.5.1.
  Cochrane, 2025 (chapter last updated March 2025).
  https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-04
  *(Authors, title, version and section 4.2.2 checked on the Cochrane page, 2026-12-20.)*
- **[1]** Moher D, Shamseer L, Clarke M, Ghersi D, Liberati A, Petticrew M, Shekelle P,
  Stewart LA; PRISMA-P Group. Preferred reporting items for systematic review and meta-analysis
  protocols (PRISMA-P) 2015 statement. *Syst Rev*. 2015;4:1. doi:10.1186/2046-4053-4-1
- **[2]** Shamseer L, Moher D, Clarke M, et al.; PRISMA-P Group. Preferred reporting items for
  systematic review and meta-analysis protocols (PRISMA-P) 2015: elaboration and explanation.
  *BMJ*. 2015;350:g7647. doi:10.1136/bmj.g7647 (correction: *BMJ* 2016;354:i4086)
- **[3]** Rethlefsen ML, Kirtley S, Waffenschmidt S, Ayala AP, Moher D, Page MJ, Koffel JB;
  PRISMA-S Group. PRISMA-S: an extension to the PRISMA Statement for Reporting Literature
  Searches in Systematic Reviews. *Syst Rev*. 2021;10:39. doi:10.1186/s13643-020-01542-z
- **[4]** McGowan J, Sampson M, Salzwedel DM, Cogo E, Foerster V, Lefebvre C. PRESS Peer Review
  of Electronic Search Strategies: 2015 Guideline Statement. *J Clin Epidemiol*.
  2016;75:40-46. doi:10.1016/j.jclinepi.2016.01.021
- **[5]** Waffenschmidt S, Knelangen M, Sieben W, Bühn S, Pieper D. Single screening versus
  conventional double screening for study selection in systematic reviews: a methodological
  systematic review. *BMC Med Res Methodol*. 2019;19:132. doi:10.1186/s12874-019-0782-0
- **[6]** Cohen J. A coefficient of agreement for nominal scales. *Educ Psychol Meas*.
  1960;20(1):37-46. doi:10.1177/001316446002000104 *(verified against indexing services,
  not the publisher's page.)*
- **[7]** van de Schoot R, de Bruin J, Schram R, et al. An open source machine learning
  framework for efficient and transparent systematic reviews. *Nat Mach Intell*.
  2021;3:125-133. doi:10.1038/s42256-020-00287-7 *(Title, journal, volume, pages, DOI and
  first author verified; co-authors after the first not individually checked.)*
- **[8]** Boetje J, van de Schoot R. The SAFE procedure: a practical stopping heuristic for
  active learning-based screening in systematic reviews and meta-analyses. *Syst Rev*.
  2024;13:81. doi:10.1186/s13643-024-02502-7
- **[9]** Sterne JAC, Savović J, Page MJ, Elbers RG, Blencowe NS, Boutron I, et al. RoB 2: a
  revised tool for assessing risk of bias in randomised trials. *BMJ*. 2019;366:l4898.
  doi:10.1136/bmj.l4898
- **[10]** Sterne JA, Hernán MA, Reeves BC, Savović J, Berkman ND, Viswanathan M, et al.
  ROBINS-I: a tool for assessing risk of bias in non-randomised studies of interventions.
  *BMJ*. 2016;355:i4919. doi:10.1136/bmj.i4919
- **[11]** Veroniki AA, Jackson D, Viechtbauer W, Bender R, Bowden J, Knapp G, Kuss O,
  Higgins JPT, Langan D, Salanti G. Methods to estimate the between-study variance and its
  uncertainty in meta-analysis. *Res Synth Methods*. 2016;7(1):55-79. doi:10.1002/jrsm.1164
- **[12]** Hartung J, Knapp G. A refined method for the meta-analysis of controlled clinical
  trials with binary outcome. *Stat Med*. 2001;20(24):3875-3889. doi:10.1002/sim.1009
- **[13]** IntHout J, Ioannidis JPA, Borm GF. The Hartung-Knapp-Sidik-Jonkman method for random
  effects meta-analysis is straightforward and considerably outperforms the standard
  DerSimonian-Laird method. *BMC Med Res Methodol*. 2014;14:25. doi:10.1186/1471-2288-14-25
- **[14]** Higgins JPT, Thompson SG. Quantifying heterogeneity in a meta-analysis. *Stat Med*.
  2002;21(11):1539-1558. doi:10.1002/sim.1186
- **[15]** Riley RD, Higgins JPT, Deeks JJ. Interpretation of random effects meta-analyses.
  *BMJ*. 2011;342:d549. doi:10.1136/bmj.d549
- **[16]** Egger M, Davey Smith G, Schneider M, Minder C. Bias in meta-analysis detected by a
  simple, graphical test. *BMJ*. 1997;315(7109):629-634. doi:10.1136/bmj.315.7109.629
- **[17]** Sterne JAC, Sutton AJ, Ioannidis JPA, et al. Recommendations for examining and
  interpreting funnel plot asymmetry in meta-analyses of randomised controlled trials. *BMJ*.
  2011;343:d4002. doi:10.1136/bmj.d4002
- **[18]** Campbell M, McKenzie JE, Sowden A, Katikireddi SV, Brennan SE, Ellis S,
  Hartmann-Boyce J, Ryan R, Shepperd S, Thomas J, Welch V, Thomson H. Synthesis without
  meta-analysis (SWiM) in systematic reviews: reporting guideline. *BMJ*. 2020;368:l6890.
  doi:10.1136/bmj.l6890
- **[19]** Viechtbauer W. Conducting meta-analyses in R with the metafor package. *J Stat
  Softw*. 2010;36(3):1-48. doi:10.18637/jss.v036.i03
- **[20]** Guyatt GH, Oxman AD, Vist GE, Kunz R, Falck-Ytter Y, Alonso-Coello P,
  Schünemann HJ; GRADE Working Group. GRADE: an emerging consensus on rating quality of
  evidence and strength of recommendations. *BMJ*. 2008;336(7650):924-926.
  doi:10.1136/bmj.39489.470347.AD
- **[21]** Guyatt G, Oxman AD, Akl EA, Kunz R, Vist G, Brozek J, et al. GRADE guidelines: 1.
  Introduction—GRADE evidence profiles and summary of findings tables. *J Clin Epidemiol*.
  2011;64(4):383-394. doi:10.1016/j.jclinepi.2010.04.026
- **[22]** Page MJ, McKenzie JE, Bossuyt PM, Boutron I, Hoffmann TC, Mulrow CD, et al. The
  PRISMA 2020 statement: an updated guideline for reporting systematic reviews. *BMJ*.
  2021;372:n71. doi:10.1136/bmj.n71
- **[23]** Flemyng E, Noel-Storr A, Macura B, Gartlehner G, Thomas J, Meerpohl JJ, Jordan Z,
  Minx J, Eisele-Metzger A, Hamel C, Jemioło P, Porritt K, Grainger M. Position statement on
  artificial intelligence (AI) use in evidence synthesis across Cochrane, the Campbell
  Collaboration, JBI, and the Collaboration for Environmental Evidence 2025. *JBI Evid Synth*.
  2025;23(11):2162-2166. doi:10.11124/JBIES-25-00480. Published simultaneously in
  *Campbell Systematic Reviews* (2025;21:e70074, doi:10.1002/cl2.70074), *Environmental
  Evidence* (2025;14:20, doi:10.1186/s13750-025-00374-5) and the *Cochrane Database of
  Systematic Reviews* (Cochrane DOI not verified).
- **[24]** Thomas J, Flemyng E, Noel-Storr A, Moy W, Marshall IJ, Hajji R, et al. Responsible
  use of AI in evidence SynthEsis (RAISE) 1: recommendations for practice; RAISE 2: building
  and evaluating AI evidence synthesis tools; RAISE 3: selecting and using AI evidence
  synthesis tools. Open Science Framework. doi:10.17605/OSF.IO/FWAUD. *Reference details taken
  from the reference list of [23]; the OSF record itself and the current version number were
  not opened (partly unverified). RAISE is a living guidance; the latest version applies.*
- **[P1]** PROSPERO. Frequently asked questions (new PROSPERO system launched 24 February
  2025). Centre for Reviews and Dissemination, University of York.
  https://www.crd.york.ac.uk/PROSPERO/faq *(accessed 2026-12-20)*
- **[P2]** PROSPERO record CRD420251121029 (a public record created in the 2025 system, used
  only to read the field headings). https://www.crd.york.ac.uk/PROSPERO/view/CRD420251121029
  *(accessed 2026-12-20)*
- **[P3]** PROSPERO. How to register a review. https://www.crd.york.ac.uk/PROSPERO/help/register
  *(accessed 2026-12-20)*
