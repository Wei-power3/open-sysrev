# Validation plan

> **No validation results exist yet.** This page describes the benchmarks and metrics that
> will be used. Results will be added, with model versions and dates, as each phase lands.
> Until a feature has published results here, it carries no performance claim.

## Principles

- Validate each AI-assisted step against human performance on public, labelled data.
- Report the model, version, prompt version, parameters and date for every result.
- Report recall first for screening; a missed eligible study matters more than extra work.
- Publish negative results.
- Re-run a small validation subset in CI so that regressions fail the build.

## Screening (Phase 3)

**Datasets.**
- **SYNERGY**: open dataset of 26 systematic reviews with 169,288 records labelled for
  inclusion by the original review authors [S1].
- **CLEF eHealth TAR** (technology-assisted review) collections, e.g. the 2017 task built on
  Cochrane diagnostic test accuracy reviews [S2]. Note the 2017 topics are diagnostic accuracy
  reviews rather than intervention reviews; this will be reported as a limitation.

**Metrics.** Recall (planned target ≥ 95% at the title/abstract stage, to be justified and
pre-registered before results), precision, work saved over sampling at 95% recall
(WSS@95) [S3], and Cohen's κ between AI and human labels.

**Design.** The exact protocol (subsets, prompts, thresholds, stopping rules) will be written
and committed before results are generated.

## Extraction (Phase 4)

Gold-standard sets derived from published Cochrane reviews (data tables vs. source trial
reports). Metrics: field-level accuracy, and quote-faithfulness rate (share of supporting
quotes that occur verbatim in the source and support the value). Dataset selection will be
documented before evaluation.

## Meta-analysis (Phase 5)

Numerical cross-check of pooled estimates, confidence intervals, τ², I² and prediction
intervals against R `metafor` [S4] on reference datasets, with a pre-declared tolerance.

## Results

*None yet.*

## References

- **[S1]** De Bruin J, Ma Y, Ferdinands G, Teijema J, van de Schoot R. SYNERGY – Open machine
  learning dataset on study selection in systematic reviews. DataverseNL; 2023. Version 1.0.
  doi:10.34894/HE6NAQ
- **[S2]** Kanoulas E, Li D, Azzopardi L, Spijker R. CLEF 2017 technologically assisted reviews
  in empirical medicine overview. In: *Working Notes of CLEF 2017*. CEUR Workshop Proceedings,
  vol. 1866. 2017. https://ceur-ws.org/Vol-1866/invited_paper_12.pdf
- **[S3]** Cohen AM, Hersh WR, Peterson K, Yen PY. Reducing workload in systematic review
  preparation using automated citation classification. *J Am Med Inform Assoc*.
  2006;13(2):206-219. doi:10.1197/jamia.M1929
- **[S4]** Viechtbauer W. Conducting meta-analyses in R with the metafor package. *J Stat
  Softw*. 2010;36(3):1-48. doi:10.18637/jss.v036.i03

Verified 2026-12-20 against PubMed (S3), the DataverseNL/B2FIND record (S1), CEUR-WS (S2)
and the Journal of Statistical Software record (S4).
