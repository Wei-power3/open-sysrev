# ADR-0001: Core principles

- **Status:** Accepted
- **Date:** 2026-12-20
- **Deciders:** Wei-Che Lin (maintainer)

## Context

AI tools for literature review are spreading quickly, but most are closed, do not follow
systematic review methods end to end, and give users little ability to inspect or reproduce
what the AI did. Evidence synthesis organisations (Cochrane, Campbell, JBI, CEE) have endorsed
the RAISE recommendations, which keep review authors accountable and require transparent
reporting of AI use.

## Decision

1. **AI assists, humans decide.** By default, no AI-only final judgement on study inclusion,
   risk of bias, or certainty of evidence. Overriding this default is an explicit, logged
   configuration change that is flagged in generated reports.
2. **Standards are the contract.** Each stage implements a named, published methodological
   standard (see [METHODOLOGY.md](../METHODOLOGY.md)). Departures need an ADR.
3. **Everything is logged.** Human and AI actions go to an append-only, hash-chained audit
   log; every reported number must trace to logged events.
4. **Validate before claiming.** No AI feature is described as accurate until results are
   published in [VALIDATION.md](../VALIDATION.md) with model versions.
5. **Model-agnostic, Claude-tested.** Provider-agnostic LLM interface; Anthropic Claude is the
   tested default.
6. **Initial scope:** systematic reviews of health and clinical interventions.
7. **Open and reusable.** MIT licence. Mature open-source tools (ASReview, PaperQA2) are
   optional dependencies, not vendored.
8. **Legal full text only.** No circumvention of access controls.

## Consequences

- Fully automated "one-click" reviews are out of scope by design.
- Some features will be slower to ship because validation is required first.
- The audit log and manifest add storage and engineering cost but make reviews reproducible
  and reportable under PRISMA 2020 and RAISE.
