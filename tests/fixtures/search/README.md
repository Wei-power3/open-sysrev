# Search fixtures

Hand-built, fictional responses in the shape of each API's real output (checked against
live responses on 2026-12-20). No real records, abstracts or personal data: titles,
authors, DOIs (prefix `10.5555`, reserved for examples), PMIDs (`9000000x`) and NCT numbers
are invented, so the files can be redistributed under the project's MIT licence.

The same three fictional studies appear across sources so that deduplication can be tested:

- A: "Supervised exercise for knee osteoarthritis: a randomised controlled trial", Doe 2021,
  doi 10.5555/demo.0001, PMID 90000001, registered as NCT09000001.
- B: "Home-based walking programme in hip osteoarthritis: a pilot trial", Roe 2020,
  doi 10.5555/demo.0002, PMID 90000002.
- C: "Aquatic therapy versus land exercise for knee pain in older adults", Poe 2019,
  PMID 90000003, no DOI (except in `embase.ris`, which gives one through a `UR` link, to
  test DOI extraction and matching when only one copy has a DOI).
- D: "Tai chi for chronic knee pain: a cohort study", Moe 2018 (OpenAlex and Scopus only).
