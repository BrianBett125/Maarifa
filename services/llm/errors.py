"""Typed failures returned by the language-model gateway."""


class LLMError(Exception):
    """An expected, user-safe gateway failure."""

    code = 'model_unavailable'


class InvalidInput(LLMError):
    code = 'invalid_input'


class QuotaExceeded(LLMError):
    code = 'quota_exceeded'

    def __init__(self, message, *, retry_after_s):
        super().__init__(message)
        self.retry_after_s = retry_after_s


class ModelUnavailable(LLMError):
    code = 'model_unavailable'
