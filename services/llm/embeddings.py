"""Local-only multilingual embedding generation using FastEmbed/ONNX."""

from functools import lru_cache
import math
import time

from django.conf import settings

from .errors import ModelUnavailable

DEFAULT_EMBEDDING_MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
EMBEDDING_DIMENSIONS = 384


@lru_cache(maxsize=1)
def _model():
    try:
        from fastembed import TextEmbedding

        return TextEmbedding(
            model_name=getattr(settings, 'LLM_EMBEDDING_MODEL', DEFAULT_EMBEDDING_MODEL),
            cache_dir=getattr(settings, 'LLM_EMBEDDING_CACHE_DIR', None),
            local_files_only=getattr(settings, 'LLM_EMBEDDING_LOCAL_FILES_ONLY', False),
        )
    except Exception as exc:
        raise ModelUnavailable('The local embedding model is unavailable.') from exc


def embed_texts(texts, *, model=None):
    """Return finite 384-d local vectors; user text never reaches a network API."""
    model = model or _model()
    try:
        vectors = [list(map(float, vector)) for vector in model.embed(texts)]
    except Exception as exc:
        raise ModelUnavailable('The local embedding model could not encode the text.') from exc
    if len(vectors) != len(texts) or any(
        len(vector) != EMBEDDING_DIMENSIONS
        or any(not math.isfinite(value) for value in vector)
        for vector in vectors
    ):
        raise ModelUnavailable('The local embedding model returned invalid vectors.')
    return {'vectors': vectors, 'dim': EMBEDDING_DIMENSIONS}


class FastEmbedAdapter:
    """Swappable local-only embedding adapter implementing the gateway port."""

    def generate(self, capability, payload, schema):
        del capability, schema
        started = time.monotonic()
        return {
            'output': embed_texts(payload['texts']),
            'model': getattr(settings, 'LLM_EMBEDDING_MODEL', DEFAULT_EMBEDDING_MODEL),
            'input_tokens': 0,
            'output_tokens': 0,
            'latency_ms': max(0, round((time.monotonic() - started) * 1000)),
        }
