# AI use and limitations

> **Status:** Phase 1. The LLM *infrastructure* exists (provider-agnostic adapter, versioned
> prompts, response cache, audit logging of every call; see [ADR-0003](adr/0003-llm-adapter.md)),
> but no review stage uses an LLM yet, and no AI feature has been validated. This page states
> the rules that AI features must follow when they are added, and the known limitations users
> should expect.

## Principles

`open-sysrev` aligns with the RAISE recommendations (Responsible use of AI in evidence
SynthEsis) and the 2025 joint position statement of Cochrane, the Campbell Collaboration,
JBI and the Collaboration for Environmental Evidence (see [METHODOLOGY.md](METHODOLOGY.md),
references 23–24). The key points we take from them:

- Review authors remain responsible and accountable for the review, including the decision
  to use AI.
- AI may be used only where it does not compromise methodological rigour, and its use must
  be justified and reported.
- Any AI that makes or suggests judgements must be fully and transparently reported.
- Tool developers should build and evaluate tools in line with RAISE.

## Where AI is planned to assist

| Stage | Planned AI role | Human role |
|---|---|---|
| Protocol | Check completeness against PRISMA-P; suggest missing fields | Writes and locks the protocol |
| Search | Suggest synonyms and controlled vocabulary; propose per-database translations; PRESS self-check | Information specialist designs, approves and peer-reviews the strategy |
| Screening | Act as one of two independent reviewers; prioritise records | At least one human reviewer by default; resolves all conflicts |
| Extraction | Propose values with verbatim quotes and locations | Independent second extraction or verification; adjudicates discrepancies |
| Risk of bias | Pre-fill signalling questions with quoted evidence; suggest judgements | Confirms or overrides every domain and overall judgement |
| Synthesis | None for statistics (deterministic code); may draft narrative text | Chooses analyses per protocol; edits all text |
| Certainty | Pre-populate GRADE worksheet from data | Makes and justifies every rating |
| Reporting | Draft methods text and AI-use disclosure from the audit log | Edits and approves |

## Defaults that protect against over-reliance

- No AI-only final judgement on inclusion, risk of bias or certainty of evidence. Changing
  this default requires an explicit, logged configuration change and is flagged in the
  generated report.
- AI + AI screening is for piloting and validation only.
- Extracted values without a verbatim, verifiable quote are rejected.
- Every AI output is stored with model id, prompt version and parameters.

## Known limitations of LLMs relevant to systematic reviews

- **Fabrication.** LLMs can produce plausible but false statements and citations. Mitigation:
  quote-grounding with exact-match checks; no AI-generated references.
- **Non-determinism and model drift.** The same prompt can give different outputs, and hosted
  models change over time. Mitigation: record model versions and parameters; cache responses;
  re-validate when the model changes.
- **Uneven performance.** Accuracy varies by topic, study design, language and how well a
  record is reported. Benchmark results on one dataset do not guarantee performance on
  another.
- **Recall is what matters in screening.** Missing an eligible study can bias a review; high
  precision does not compensate. Validation will report recall first (see
  [VALIDATION.md](VALIDATION.md)).
- **Data protection.** Sending text to a hosted model shares it with that provider. Users are
  responsible for checking that this is allowed for their material; local models will be
  supported through the provider-agnostic layer.
- **Bias.** Models may reflect biases in their training data, for example favouring
  English-language or high-profile journals.

## Reporting AI use (planned)

The reporting stage will draft a disclosure listing: which stages used AI; provider, model
and version; prompt versions; how outputs were checked by humans; agreement statistics
between AI and human reviewers; and any deviations from the default human-in-the-loop
configuration.
