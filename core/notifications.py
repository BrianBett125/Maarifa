"""Pure notification-template logic (plan §1.4, Phase 11).

Message wording is data: a task resolves a ``NotificationTemplate`` row instead
of holding a string literal. This module holds the part of that contract that is
deterministic and free of ORM access, so the storage contract
(``core.models.NotificationTemplate``) and the read path
(``core.config.render_notification``) share one definition of a valid template
and one renderer -- the same split ``core.values``, ``core.flags``,
``core.workflows``, and ``core.rbac`` provide for their concerns.

What lives here:

* ``NotificationChannel`` -- the delivery channels a template targets.
* ``PLACEHOLDER_RE`` / ``extract_variables`` -- the closed placeholder grammar.
* ``validate_template`` -- the write-time gate (``NotificationTemplate.clean``):
  a placeholder with no declared variable, or a declared variable the message
  never uses, is a write error rather than a silently dead string.
* ``render`` -- the read-time substitution, given the row and a context.
* ``template_cache_key`` -- the one Redis key a template row is cached under.

The grammar is deliberately closed: ``{{ name }}`` where ``name`` is a plain
identifier. There is no expression evaluation, no filters, and no tag language.
A general templating engine is exactly the "reimplement the application in data"
the plan forbids; a missing variable fails the render rather than emitting an
empty string, so a misconfigured row is loud.
"""

import re
from dataclasses import dataclass

from django.db import models

# A placeholder is ``{{ name }}`` with optional inner whitespace, where ``name``
# is a plain identifier. ``\Z`` (not ``$``) so a stray newline cannot slip a
# malformed placeholder past a match. Anything the regex does not recognise --
# ``{% if %}``, ``{{ a + b }}``, ``{{{ x }}}`` -- is left verbatim and is caught
# by ``validate_template`` as a variable the row did not declare.
PLACEHOLDER_RE = re.compile(r'\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}')

# A declared variable name must itself be a plain identifier, so a declared list
# cannot smuggle a placeholder name the regex would never produce.
_VARIABLE_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*\Z')


class NotificationChannel(models.TextChoices):
    """Where a rendered notification is delivered (plan §1.4, Phase 11).

    The channel is a fixed enumeration -- unlike a template's wording, a new
    delivery channel is a code change, not an operator change -- so it is
    choices on the field rather than a table the way roles and workflows are.
    """

    EMAIL = 'email', 'Email'
    PUSH = 'push', 'Push'
    IN_APP = 'in_app', 'In-app'


class TemplateRenderError(ValueError):
    """A template could not be rendered (a placeholder had no value)."""


def template_cache_key(key, locale="en"):
    """The Redis key for one template row.

    Caching the *row*, not a rendered message, keeps invalidation exact: a write
    clears precisely this key (see ``NotificationTemplate.save``), so editing a
    template changes the rendered message with no deploy.
    """
    return f'core.config.notification:{key}:{locale}'


def extract_variables(*texts):
    """The placeholder names used across ``texts``, as a set.

    The one place the placeholder grammar is parsed, so validation and rendering
    cannot disagree about what a placeholder is.
    """
    names = set()
    for text in texts:
        if isinstance(text, str):
            names.update(PLACEHOLDER_RE.findall(text))
    return names


def validate_template(subject, body, variables):
    """Raise ``ValueError`` unless the template row is coherent.

    The single definition of a valid template: ``NotificationTemplate.clean``
    calls it at write time, so the admin and any programmatic writer share the
    gate. Rules:

    * ``body`` is a non-empty string; ``subject`` is a string (empty is allowed,
      for a channel with no subject line).
    * ``variables`` is a list of unique plain-identifier names -- the contract
      the renderer relies on.
    * every ``{{ placeholder }}`` in ``subject`` or ``body`` is declared in
      ``variables`` (so a typo is a write error, not a message that ships with a
      literal ``{{ tpoic }}``).
    * every declared variable is used in ``subject`` or ``body`` (so an unused
      declaration -- usually a leftover after a wording edit -- is caught).

    A template with no placeholders and no declared variables is valid: a static
    message needs no context.
    """
    if not isinstance(body, str) or not body.strip():
        raise ValueError('body must be a non-empty string')
    if not isinstance(subject, str):
        raise ValueError('subject must be a string')

    if not isinstance(variables, list):
        raise ValueError('variables must be a list of names')
    declared = []
    for name in variables:
        if not isinstance(name, str) or not _VARIABLE_NAME_RE.match(name):
            raise ValueError(
                f'variable names must be plain identifiers, got {name!r}'
            )
        if name in declared:
            raise ValueError(f'duplicate variable {name!r}')
        declared.append(name)
    declared_set = set(declared)

    used = extract_variables(subject, body)
    undeclared = used - declared_set
    if undeclared:
        raise ValueError(
            'undeclared placeholder(s): ' + ', '.join(sorted(undeclared))
        )
    unused = declared_set - used
    if unused:
        raise ValueError(
            'declared but unused variable(s): ' + ', '.join(sorted(unused))
        )


def render_text(text, context):
    """Substitute every placeholder in ``text`` from ``context``.

    Raises :class:`TemplateRenderError` when a placeholder has no entry in
    ``context``: a notification with a missing value is a fault the caller must
    see, not a message that quietly ships with ``{{ topic_title }}`` in it.
    """

    def replace(match):
        name = match.group(1)
        if context is None or name not in context:
            raise TemplateRenderError(f'no value for placeholder {name!r}')
        return str(context[name])

    return PLACEHOLDER_RE.sub(replace, text)


@dataclass(frozen=True)
class RenderedNotification:
    """A template resolved against a context, ready to hand to a channel."""

    channel: str
    subject: str
    body: str


def render(channel, subject, body, context):
    """Render ``subject`` and ``body`` against ``context`` for ``channel``.

    The one read-time entry point: ``core.config.render_notification`` resolves
    the row and calls this. ``context`` is a plain mapping; a value may be of any
    type and is stringified with ``str``.
    """
    return RenderedNotification(
        channel=channel,
        subject=render_text(subject, context),
        body=render_text(body, context),
    )


__all__ = [
    'NotificationChannel',
    'PLACEHOLDER_RE',
    'RenderedNotification',
    'TemplateRenderError',
    'extract_variables',
    'render',
    'render_text',
    'template_cache_key',
    'validate_template',
]
