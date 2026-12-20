# Governance

## Current model

`open-sysrev` is a young project with a single maintainer, Wei-Che Lin
([@Wei-power3](https://github.com/Wei-power3)), who has final say on merges, releases and
roadmap. This is a "benevolent maintainer" model, intended to be temporary.

## Decision making

- Day-to-day changes are decided in pull request review.
- Significant technical or methodological decisions are recorded as Architecture Decision
  Records (ADRs) in [`docs/adr/`](docs/adr/), proposed by pull request and open for comment
  for at least 7 days before acceptance, except for urgent fixes.
- Changes to the core principles in [ADR-0001](docs/adr/0001-principles.md), in particular
  "AI assists, humans decide", require a new superseding ADR with public discussion.

## Methodology review

Changes to anything listed in [docs/METHODOLOGY.md](docs/METHODOLOGY.md) should be reviewed by
someone with relevant evidence-synthesis expertise. Until a methods advisory group exists, the
maintainer will seek external review for such changes and note it in the pull request.

## Becoming a maintainer

Contributors with a sustained record of high-quality contributions may be invited to become
maintainers. As the contributor base grows, the project intends to move to a small
maintainer team with a separate methods advisory group, documented by ADR.

## Code of Conduct

All participants follow the [Code of Conduct](CODE_OF_CONDUCT.md). The maintainer(s) enforce it.

## Funding and conflicts of interest

The project currently has no funding. Maintainers and contributors are asked to declare
relevant conflicts of interest (for example, employment by an AI or evidence-synthesis
vendor) in pull requests that touch validation or methodology.
