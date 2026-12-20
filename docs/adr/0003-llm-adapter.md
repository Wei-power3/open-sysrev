# ADR-0003: LLM adapter: own small interface, LiteLLM as the default backend

- **Status:** Accepted (proposed in the Phase 1 pull request)
- **Date:** 2026-12-20
- **Deciders:** Wei-Che Lin (maintainer)

## Context

ADR-0001 requires a model-agnostic LLM layer with Anthropic Claude as the tested default,
and full disclosure of every AI step (model, prompt version, parameters). Reviews must be
reproducible even though model outputs are not deterministic, and the test suite must run
without network access or API keys.

## Decision

1. **Our own narrow interface.** `Provider.complete(LLMRequest) -> LLMResponse`, with
   provider-neutral pydantic types (`open_sysrev/llm/types.py`). Everything that matters for
   rigour (prompt registry, cache, audit logging, structured-output validation and retries)
   sits above this interface and is ours, so swapping backends cannot silently change what
   is logged or how outputs are checked.
2. **LiteLLM as the default backend**, installed as an optional extra
   (`pip install 'open-sysrev[litellm]'`) and imported lazily. It covers many providers with
   one call signature, so model-agnosticism does not require us to maintain per-provider
   code. A provider-specific SDK backend (for example the official Anthropic SDK) can be
   added behind the same interface if LiteLLM lags a feature we need or proves unreliable.
3. **Offline fake provider** (`FakeProvider`) for tests and dry runs. No test uses a network.
4. **Default model `anthropic/claude-opus-5-5`** (LiteLLM naming), configurable per call, per
   client, or via `SYSREV_LLM_MODEL`. Default parameters `max_tokens=16000` and no sampling
   parameters: current Claude models reject `temperature`, and setting it would not make
   outputs reproducible anyway.
5. **Reproducibility through a response cache**, not through sampling. The cache key is the
   SHA-256 of model id, prompt id/version/hash, template inputs, parameters and the exact
   messages. Re-running replays recorded responses; changing a prompt version, model,
   parameter or input is a cache miss by construction.
6. **Versioned prompt files** with IDs and content hashes; a published version is never
   edited (a new version is created), and `check_hashes` detects violations.
7. **Every call is audited** (`llm.call`, also on cache hits) with actor `ai:<model>`, prompt
   id/version/hash, parameters, token counts, request and response hashes. Provider failures
   log `llm.error`.
8. **Structured output by schema-in-prompt plus validation**, not provider-native modes: the
   pydantic model's JSON Schema is appended to the prompt, the reply is validated, and the
   validation errors are fed back for a bounded number of retries (default 2, cap 5). Each
   failed attempt is logged (`llm.output_invalid`). This behaves the same for every
   provider. Provider-native structured output may be added later as an optimisation behind
   the same contract.

## Alternatives considered

- **Call the Anthropic SDK directly.** Simplest for Claude and closest to its newest
  features, but makes every other provider a separate integration and conflicts with the
  model-agnostic commitment. Kept as a possible additional backend.
- **Use LiteLLM directly throughout the code base.** Less code, but ties logging, caching
  and retries to a third-party API that changes quickly, and makes the backend hard to
  replace.
- **LangChain or similar frameworks.** Much larger dependency surface than needed for
  single-call workflows; harder to audit.

## Consequences

- Swapping or adding providers touches one small module.
- LiteLLM is not tested against live providers in CI; a live smoke test (manually run, with
  the user's own key) is a planned addition before any stage depends on it.
- The schema-in-prompt approach costs some prompt tokens and may need more retries than
  native structured output; retries are bounded and logged, so the cost is visible.
- Cached responses become part of the review's reproducibility record and should be kept
  with the review folder.
