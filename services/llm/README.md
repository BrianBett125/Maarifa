# LLM gateway

This Django app is the only project entry point for model calls. Product code must call `services.llm.gateway.call()` and must not import a model provider or embedding library directly. Version 1 capability inputs and outputs are in [`contracts/llm/v1/`](../../contracts/llm/v1/); prompts live beside the Claude adapter under `prompts/<capability>@1.md`.

## Model adapters

- Text generation invokes the local Claude Code CLI in print mode. It has no shell, file, browser, or MCP tools, gets user JSON on stdin, and runs in `/tmp` with a filtered environment. `LLM_CLAUDE_EXECUTABLE`, `LLM_CLAUDE_MODEL`, and `LLM_CLAUDE_TIMEOUT_SECONDS` configure the process. This checkout has no Claude Code binary, so the adapter is tested with a fake process and fails with a typed error when the binary is missing.
- Embeddings use local ONNX inference with FastEmbed and `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`. It returns 384-dimensional vectors. `LLM_EMBEDDING_CACHE_DIR` selects a persistent weight cache; `LLM_EMBEDDING_LOCAL_FILES_ONLY=True` prevents a download when weights are absent. The model is Apache-2.0 licensed and listed by FastEmbed as multilingual. No text-embedding API is configured.
- Both adapters are replaceable through the `generate(capability, payload, schema)` port. Outputs are validated by the service even when a provider also validates them.

## Privacy, consent, quotas, and audit

Text generation requires both the global `ai` kill switch and a saved per-user consent. `GET /ai/status/` returns the authenticated learner's feature and remaining-budget state. `GET|POST /ai/consent/` serves the consent dialog and records grant or revocation. The switch is seeded off. When off, content saves do not enqueue embedding work and model calls fail closed.

Uncached requests consume one per-user daily call and burst slot; cache hits do not consume provider-call quota but each request is audited. Cache keys include user ID, capability, prompt version, and normalized input hash. Audit rows never hold prompt or response text. If audit persistence fails, the gateway returns an error instead of returning an untracked success.

Embedding rows are keyed by content type, object ID, and model. Background tasks skip unchanged content hashes. Nearest-neighbor queries constrain both owner and live topic/entry rows in SQL before vector ordering.

## Checks

The service tests validate the nine JSON Schema pairs against recorded fixtures; cover prompt-injection boundaries, isolation, consent, quota, cache, audit, failure envelopes, owner-scoped pgvector queries, and after-save enqueueing; and enforce the AST rule that provider clients stay in this package.
