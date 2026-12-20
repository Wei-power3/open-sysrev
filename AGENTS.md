# Rules for AI agents contributing to open-sysrev

These rules apply to every AI agent working on this repository (Claude and Codex). The
maintainer is Wei-Che Lin.

## Roles

- **Claude builds.** Claude is the builder and the only editor of a phase branch.
- **Codex reviews.** Codex reviews each pull request's diff read-only. It never pushes to a
  branch it is reviewing.
- **Audit-log and tamper-protection code** (`audit/`, protocol lock and amendments, hash
  checks) is reviewed by Claude, not Codex.
- **One editor per branch.** Never edit the same branch from two agents at once.

## Independent checks

1. **Spec-based tests.** Codex writes tests on its own branch (`codex/spec-tests-<phase>`)
   from the docs and the plan only, without reading the implementation. A failing test goes
   back to the builder, who fixes the code, or corrects the doc if the spec was wrong.
2. **Second implementations.** From Phase 3, key metrics (recall, precision, WSS@95,
   Cohen's κ) get an independent second implementation by Codex; both must agree on the
   test fixtures. Meta-analysis results are cross-checked against R `metafor`.

## QC loop

- At most two rounds per pull request: a review, then a re-check of the fixes.
- Tag each finding `[blocker]`, `[should-fix]` or `[nit]`, with `file:line`, a failure
  scenario and a proposed fix.
- Blockers are fixed before merge. Nits become GitHub issues.

## Scientific rules for every change

- **AI assists, humans decide** (RAISE). The tool suggests; people make and own decisions.
- Reporting follows PRISMA 2020 and PRISMA-S.
- Every human and AI action is written to the audit log.
- Docs claim nothing the code does not do. Mark planned work as planned.
- Citations are checked against the original source, or marked **unverified**.

## Ask the maintainer first

Agents do not decide these; Wei-Che does:

- spending money or using paid API keys;
- credentials;
- public releases and DOIs;
- deleting data;
- licensing or copyright of datasets or full texts;
- choices that change scientific conclusions (recall targets, stopping rules, default
  models used for judgements).
