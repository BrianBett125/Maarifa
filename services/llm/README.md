# LLM gateway

This Django app is the only project entry point for model calls. Product code must call `services.llm.gateway.call()` and must not import a model provider or embedding library directly. Version 1 capability inputs and outputs are in [`contracts/llm/v1/`](../../contracts/llm/v1/); prompts live beside the Claude adapter under `prompts/<capability>@<version>.md`. The gateway resolves the highest numbered prompt and records that version in the cache key, response, and audit row.

Successful calls return `{ok, result, model, prompt_version, usage, cached, request_id}`. Failures return a typed `{ok: false, error: {code, message, retry_after_s}, request_id}` envelope with no traceback or provider stderr. Error codes include quota, input, output-contract, and model-availability failures.

## Model adapters

- Text generation invokes the local Claude Code CLI in print mode. It has no shell, file, browser, or MCP tools, gets user JSON on stdin, and runs in `/tmp` with a filtered environment. `LLM_CLAUDE_EXECUTABLE`, `LLM_CLAUDE_MODEL`, and `LLM_CLAUDE_TIMEOUT_SECONDS` configure the process. This checkout has no Claude Code binary, so the adapter is tested with a fake process and fails with a typed error when the binary is missing.
- Embeddings use local ONNX inference with FastEmbed and `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`. It returns 384-dimensional vectors. `LLM_EMBEDDING_CACHE_DIR` selects a persistent weight cache; `LLM_EMBEDDING_LOCAL_FILES_ONLY=True` prevents a download when weights are absent. The model is Apache-2.0 licensed and listed by FastEmbed as multilingual. No text-embedding API is configured.
- Both adapters are replaceable through the `generate(capability, payload, schema)` port. Outputs are validated by the service even when a provider also validates them.

## Privacy, consent, quotas, and audit

Text generation requires both the global `ai` kill switch and a saved per-user consent. `GET /ai/status/` returns the authenticated learner's enabled capabilities and remaining budget. `GET|POST /ai/consent/` serves the consent dialog and records grant or revocation in `AIConsent`. The switch is seeded off. When off, content saves do not enqueue embedding work, queued embedding jobs recheck the switch before inference, and model calls fail closed. The per-user `ai.enabled_capabilities` list also gates the UI, workers, and gateway.

Uncached requests consume one per-user daily call and burst slot (defaults: 50/day and 6/minute); cache hits do not consume provider-call quota but each request is audited. Cache keys include user ID, capability, prompt version, and normalized input hash. Audit rows never hold prompt or response text. If audit persistence fails, the gateway returns an error instead of returning an untracked success.

Embedding rows are keyed by content type, object ID, and model. Background tasks skip unchanged content hashes. Nearest-neighbor queries constrain both owner and live topic/entry rows in SQL before vector ordering.

## G4.2 summaries and explanations

`POST /ai/entries/<id>/summarize/` checks the learner's ownership and the
`ai`/`ai_summaries` flags, then stores one pending `Summary` and dispatches
`services.llm.tasks.generate_entry_summary` after commit. A source hash over the
entry title and Markdown body makes unchanged requests idempotent. The task
checks the owner, live state, request ID, and source hash before and after the
gateway call; a changed note is left stale and must be regenerated explicitly.
The gateway caches and audits the model call, validates the summary contract,
and rejects output over `ai.summary_max_words`.

The note list polls `GET /ai/entries/<id>/summary/` every two seconds while a
summary is pending. Non-HTMX requests render a complete status page with a
manual refresh link. `POST /ai/entries/<id>/explain/` accepts one concept and a
reading level, scopes context to the selected owned note or topic, truncates it
to `ai.context_max_chars`, and does not save chat history. Both routes stay
hidden while their feature flags are off; the global `ai` flag remains the kill
switch. Explanations are cached by owner, prompt version, context, concept,
level, locale, and configured token bound. The disclosure appears beside each
action before the learner submits it.

The `ai_summaries` and `ai_assistant` flags and the `ai.summary_max_words`
(150) and `ai.assistant_max_tokens` (800) settings are seeded disabled/defaulted
by migration. To enable the feature, an operator must deliberately enable the
global and capability flags and configure consent as usual.

## G4.3 learner-reviewed suggestions

Entry saves enqueue delayed tag suggestion work only when `ai` and
`ai_tagging` are enabled. Workers compare the queued source hash with the live
entry before and after the gateway call. Suggestions remain separate from
accepted tag assignments; accept and dismiss are owner-scoped, and dismissed
slugs are retained to prevent the same suggestion from returning. Tag search,
filters, and counts see only accepted assignments.

The `ai_quizzes` flag gates quiz and card generation. Generated quiz questions,
choices, and open-answer rubrics pass the versioned gateway schema and a second
database validation before being written. Generated card proposals are stored
separately; only selected, optionally edited proposals create cards linked to
their source entry. Open responses in generated quizzes are graded together in
one bounded `grade` gateway call against their stored rubrics. Grade and
feedback are stored on the immutable attempt snapshot. Both switches are seeded off; the
`ai.quiz_default_count` setting defaults to five questions. Model quality
metrics require a permitted paid evaluation run; this environment has no Claude
CLI, so recorded deterministic tests do not claim those quality thresholds.
The offline fixture check lives at `evals/llm/test_g43_suggestions_assessment_eval.py`;
it measures only the checked-in labeled fixtures and schema invariants.

## G4.4 recommendations, gaps, and objectives

The dashboard's Study next panel reads only the signed-in learner's saved
recommendations. Refreshing suggestions sends recent owned topic and entry
titles, recent activity counts, and identifiers retrieved from that learner's
embedding rows through the gateway. Every returned identifier is checked again
against live owner-scoped content before persistence. Dismissals are durable and
the same item does not return.

Knowledge gaps reuse the deterministic G3.6 needs-review evidence and the
configured `ai.gap_severity_threshold`. Each result links to the learner's own
quiz result, confidence assessment, or review session where that source exists.
Learning objectives can always be added and edited manually; AI suggestions are
flagged separately and require explicit acceptance.

The `ai_recommendations`, `ai_gap_analysis`, and `ai_objectives` flags default
off. Configure `ai.recommendation_count` (5) and
`ai.gap_severity_threshold` (0.6) before enabling those capabilities.

The checked-in labeled cases in `evals/llm/g44_quality.json` measure
recommendation relevance, topic-level gap agreement, and objective concept
coverage/actionability. Run `python manage.py run_ai_quality_evals --live` to
score these alongside the capability probes; the three `ai.eval.threshold.*`
settings default to 0.8, 0.7, and 0.85. This sends the labeled prompts through
the configured local model adapter. The scores have not been measured in this
checkout because its Claude Code CLI is unavailable; the corpus and thresholds
make that quality check reproducible when an adapter is configured.

## G4.5 evaluation, usage, and cost controls

`python manage.py run_ai_quality_evals --self-test` checks the versioned
golden contract fixture for every gateway capability and verifies that a
deliberately malformed response is rejected. The command writes per-capability
scores to `AIQualityRun`, reads `ai.eval.threshold.<capability>`, and exits
nonzero below threshold. CI runs this offline contract check as a release gate;
the enabled `ai.quality_eval` beat row runs it nightly. Set `ai.eval.live=True`
to have the nightly run call each local adapter with a labeled probe and score
grounding, source coverage, answer keys, grade agreement, objective actionability,
and embedding order. Those live checks fail closed when an adapter is missing.
The offline score measures contract validity only. G4.4 adds labeled live
quality metrics for recommendation relevance, gap agreement, and objective
coverage/actionability; these run only with `--live` and the configured local
model adapter. Their thresholds are independently configurable.

`/ai/usage/` is linked from Settings and shows each learner's last 30 days of
audited calls, cache rate, tokens, configured cost estimates, and budget state.
Settings also links to consent management. `/ai/costs/` requires the
`llm.costs.view` domain permission (the `ai-operator` role is seeded for
operator assignment) and groups the same privacy-minimized ledger by date,
capability, and user. It also shows the latest score, threshold, result, suite,
model, and time for each recorded quality evaluation. The audit contains no
prompt or generated text.

Cost estimates are unset until an operator fills `ai.model_rates` with exact
model names and `input_usd_per_million` / `output_usd_per_million` rates. Set
`ai.cost_budget_usd` and `ai.cost_alert_fraction` (0.8) to enable rolling
30-day alerts. The nightly task stores a daily `LLMCostAlert`, logs the alert
once, and the usage page shows recent alerts to the affected learner. A missing
rate never becomes a made-up zero-cost estimate.

## Checks

The service tests validate the ten JSON Schema pairs against recorded fixtures; cover prompt-injection boundaries, isolation, consent, quota, cache, audit, failure envelopes, owner-scoped pgvector queries, after-save enqueueing, tag suggestion freshness, and generated assessment validation; and enforce the AST rule that provider clients stay in this package.
