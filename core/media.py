"""Pure upload policy for entry attachments (plan §1.4, Phase 16).

Everything here is deterministic and free of ORM and Django-config access:
given the same ``(content_type, size, allowed, limit)`` the verdict is
identical, which is what makes it cheap to test exhaustively. ``core.config``
reads the two ``Setting`` rows (``media.allowed_types``, ``media.max_upload_mb``)
and hands the resolved values to these functions, so the policy itself never
reads configuration and the read path never reimplements the rule.

The policy is deliberately fail-closed: a content type not on the allow-list is
rejected, and the size limit is inclusive (a file exactly at the limit passes,
one byte over is refused). This is where the acceptance criteria live -- "a
disallowed type is rejected" and "a 60 MB file is rejected" -- so the tests here
are the proof the operator-set limits actually gate an upload.

The checksum lives here too: it is a plain SHA-256 over the file's bytes, a
deterministic fingerprint Phase 17's scanner later confirms. Keeping it out of
the view is what lets it be tested without a request.
"""

import hashlib

# The default allow-list, mirrored by the seed migration that writes the
# ``media.allowed_types`` row. It covers what the plan names -- "images, PDFs,
# and documents" -- and nothing executable, so a fresh database is safe before
# an operator narrows it. A test pins the seeded row against this constant so
# the two cannot drift.
DEFAULT_ALLOWED_TYPES = frozenset(
    {
        'image/png',
        'image/jpeg',
        'image/gif',
        'image/webp',
        'application/pdf',
        'text/plain',
        'text/markdown',
        'application/msword',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'application/vnd.oasis.opendocument.text',
    }
)

# The default ceiling, mirrored by the Phase 7a seed. Ten megabytes is the row
# the operator edits to raise or lower the limit with no deploy.
DEFAULT_MAX_UPLOAD_MB = 10

_CHECKSUM_CHUNK = 64 * 1024


class UploadPolicyError(ValueError):
    """A file fails an upload policy. Carries a user-facing message."""


class DisallowedType(UploadPolicyError):
    """The file's content type is not on the allow-list."""


class UploadTooLarge(UploadPolicyError):
    """The file is larger than the configured limit."""


def normalize_content_type(raw):
    """A content type reduced to its bare, comparable form.

    Browsers send a MIME type with optional parameters (``text/plain;
    charset=utf-8``), differing case, and surrounding space. Comparing the
    stored allow-list against the raw header would then reject a legitimate
    ``text/plain`` that carried a charset. This strips the parameters, lowercases,
    and trims, so the comparison is on the type itself. ``None`` and ``''``
    normalize to ``''``, which never matches an allow-list entry.
    """
    if not raw:
        return ''
    return raw.split(';', 1)[0].strip().lower()


def normalized_allowed(raw_types):
    """Coerce a stored ``media.allowed_types`` value into a set of bare types.

    The Setting is operator-entered, so it is validated here rather than trusted:
    a value that is not a list of non-empty strings is a misconfiguration and
    raises ``ValueError`` (the read path turns that into the safe default). An
    empty list is honoured as ``allow nothing`` -- fail-closed -- rather than
    treated as a mistake that silently re-broadens the policy.
    """
    if not isinstance(raw_types, (list, tuple)):
        raise ValueError('allowed types must be a list of content-type strings')
    allowed = set()
    for item in raw_types:
        if not isinstance(item, str) or not item.strip():
            raise ValueError('each allowed type must be a non-empty string')
        allowed.add(normalize_content_type(item))
    return frozenset(allowed)


def is_allowed_type(content_type, allowed_types):
    """Whether ``content_type`` is on ``allowed_types`` (both normalized)."""
    return normalize_content_type(content_type) in allowed_types


def max_bytes(max_upload_mb):
    """The byte ceiling for a value expressed in whole megabytes."""
    return int(max_upload_mb) * 1024 * 1024


def check_upload(content_type, size, allowed_types, max_size_bytes):
    """Raise :class:`UploadPolicyError` unless the upload is within policy.

    Type is checked before size so a disallowed type is reported as such even
    when it is also oversized -- the more specific fault is the more useful one.
    The size limit is inclusive: a file exactly at ``max_size_bytes`` passes.
    """
    normalized = normalize_content_type(content_type)
    if normalized not in allowed_types:
        raise DisallowedType(
            f'Files of type {normalized or "unknown"!r} are not allowed.'
        )
    if size > max_size_bytes:
        raise UploadTooLarge(
            f'File is {size / (1024 * 1024):.1f} MB; the limit is '
            f'{max_size_bytes / (1024 * 1024):.1f} MB.'
        )


def checksum(fileobj):
    """The SHA-256 hex digest of ``fileobj``'s bytes, leaving it rewound.

    Reads in chunks so a large upload never lands whole in memory, and seeks
    back to the start so the caller can hand the same object to the storage
    backend and have it written in full. ``fileobj`` must be open in binary
    mode; an uploaded file is.
    """
    digest = hashlib.sha256()
    for chunk in iter(lambda: fileobj.read(_CHECKSUM_CHUNK), b''):
        digest.update(chunk)
    fileobj.seek(0)
    return digest.hexdigest()
