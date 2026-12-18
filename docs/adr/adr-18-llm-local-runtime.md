# ADR-18: G4.1 uses the local Claude Code runtime

**Status:** Accepted for G4.1  
**Date:** 2026-12-18

## Decision

Text generation runs through the locally installed Claude Code CLI in noninteractive print mode. The subprocess receives only a small allowlist of environment variables, runs outside the repository, has no built-in or MCP tools, and does not persist a session. User content is written to standard input as JSON, not placed in process arguments. The CLI is selected through a swappable adapter and its structured result is validated again against Maarifa's versioned JSON Schema.

No hosted model SDK or direct model endpoint is used. This follows `CLAUDE.md`; the hosted API option in OD-1 needs explicit authorization and was not selected. The global `ai` feature flag remains off by default, and each user must consent before text-generation capabilities can receive their learning content. If the CLI is missing or fails, the gateway returns a typed `model_unavailable` result.

Embeddings use FastEmbed with the local ONNX model `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384 dimensions, Apache-2.0). Inference runs in the application process. Model weights may be downloaded by FastEmbed on first use; learner text is not sent to an embedding endpoint. Operators can set `LLM_EMBEDDING_CACHE_DIR` and `LLM_EMBEDDING_LOCAL_FILES_ONLY=True` after provisioning the weights.

## Consequences

- The web worker host must have Claude Code installed and authenticated before the `ai` flag is enabled. This checkout does not have the CLI installed, so local adapter behavior is verified with a controlled fake executable; a live model round trip is not verified here.
- The first embedding on a fresh host can download the configured model weights. Production can provision the cache ahead of time and enable local-files-only mode.
- Audit rows store capability, model, prompt version, token counts when reported, duration, cache state, typed error, and request ID. They never store prompts or generated text.
- Cache entries are user-scoped to avoid returning one learner's private result to another learner, in addition to the capability, prompt version, and normalized input hash.
- The local CLI does not report a reliable cost estimate under this runtime choice; the contract returns `cost_estimate: null` until a trustworthy source exists.

## References

- [G4.1 plan](../../plan.md#1032-g41-gateway-contract-embeddings-and-the-isolation-guard)
- [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference)
- [FastEmbed supported models](https://qdrant.github.io/fastembed/examples/Supported_Models/)
- [pgvector-python Django integration](https://github.com/pgvector/pgvector-python)
