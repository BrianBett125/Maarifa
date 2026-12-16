"""The bridge from a template to the config engine (frontend.md Phase F5).

A template must never reimplement a read path. ``{% if user.is_staff %}`` and a
hand-rolled ``role == 'moderator'`` check both drift from the backend the moment
it changes, and neither is the source of truth ``core.config`` is. This module
is the one place a template asks the security and feature questions, and every
tag here delegates to the existing ``core.config`` functions rather than
deciding anything itself:

* ``feature_enabled`` -- ``core.config.feature_enabled`` (Phase 8).
* ``has`` / ``has_role`` -- ``core.config.has`` / ``has_role`` (Phase 10).
* ``workflow_state`` -- ``core.config.workflow_for`` (Phase 9b).

So a control a template shows and the route that control calls are judged by the
same rows: hide the button by the flag, and the view that the button posts to is
gated by the same flag. The two cannot disagree.

The ``field_control`` filter is the form counterpart: it renders a bound field's
control with the ``aria-invalid`` / ``aria-describedby`` wiring Django's widgets
leave out, reusing the same ``aria-invalid`` the field CSS keys on. It lives here
because the theme app owns the UI primitives every form composes.

Usage::

    {% load maarifa %}
    {% feature_enabled "attachments" as show_attachments %}
    {% has "topic.publish" as can_publish %}
    {% has_role "moderator" as is_moderator %}
    {% workflow_state topic as status %}
    {% if show_attachments and can_publish %}...{% endif %}

Each authorization tag reads the acting user from the template context (the
``django.contrib.auth`` context processor) unless one is passed explicitly, so a
page asks about "me" without the view threading a boolean through.
"""

from django import template
from django.utils.safestring import mark_safe

from core import config
from core.config import WorkflowError

register = template.Library()


@register.simple_tag
def linked_markdown(entry, user):
    """Render an entry with owner-scoped internal links when the flag is on."""
    if not config.feature_enabled('internal_links', user=user):
        return mark_safe(entry.body_html)
    from learning_logs.links import EntryLinkResolver

    return mark_safe(config.render_markdown(
        entry.body_markdown,
        link_resolver=getattr(entry, 'link_resolver', None) or EntryLinkResolver(user, entry),
    ))


# ---------------------------------------------------------------------------
# Authorization and feature reads
# ---------------------------------------------------------------------------


def _subject(context, user):
    """The acting user: an explicit ``user`` argument, else the request's user.

    ``None`` when neither is present (a template rendered without the auth
    context processor), which the read paths treat as "holds nothing" rather
    than raising -- an authorization question always has a verdict.
    """
    return user if user is not None else context.get('user')


@register.simple_tag(takes_context=True)
def feature_enabled(context, key, user=None, space=None):
    """Whether the feature ``key`` is on for the acting user (Phase 8).

    Reads ``core.config.feature_enabled``, so ``{% if show_attachments %}`` in a
    template and the ``Http404`` the gated route raises come from one answer. An
    unknown key is off, matching the read path's ``default=False``.
    """
    subject = _subject(context, user)
    # Static design-system fixtures sometimes render the shell with a tiny
    # authenticated stand-in instead of a persisted Django user. Such a subject
    # cannot match a rollout, so the safe result is off without touching DB.
    if (
        subject is not None
        and getattr(subject, 'is_authenticated', False)
        and not getattr(subject, 'pk', None)
    ):
        return False
    return config.feature_enabled(key, user=subject, space=space)


@register.simple_tag(takes_context=True)
def has(context, codename, user=None, space=None):
    """Whether the acting user holds the permission ``codename`` (Phase 10).

    Delegates to ``core.config.has``. ``space`` may be a space instance or its
    id; with none, only global grants count.
    """
    return config.has(_subject(context, user), codename, space=space)


@register.simple_tag(takes_context=True)
def has_role(context, name, user=None, space=None):
    """Whether the acting user holds the role ``name`` (Phase 10).

    Delegates to ``core.config.has_role``; the role counterpart to ``has`` for a
    control that names a role (``moderator``) rather than a permission.
    """
    return config.has_role(_subject(context, user), name, space=space)


@register.simple_tag
def workflow_state(instance):
    """The effective lifecycle state name of ``instance``, or ``None``.

    A model carrying a ``workflow_state`` FK reports that state's name. An
    entity whose lifecycle has not started (the FK unset) reports the workflow's
    initial state -- which is where ``core.config.transition`` treats it as
    sitting -- so a new topic shows "Draft" rather than a blank.

    An object with no workflow, or whose definition has no initial state,
    reports ``None`` instead of raising: a status badge must not 500 a page.
    """
    state = getattr(instance, 'workflow_state', None)
    if state is not None:
        return state.name
    entity = getattr(instance, 'workflow_entity', None)
    if not entity:
        return None
    try:
        machine = config.workflow_for(entity)
    except WorkflowError:
        return None
    return machine.initial.name if machine.initial is not None else None


@register.simple_tag(takes_context=True)
def workflow_transitions(context, instance, user=None):
    """The allowed next moves for the signed-in actor and this entity."""
    actor = _subject(context, user)
    if actor is None or not getattr(actor, 'is_authenticated', False):
        return ()
    entity = getattr(instance, 'workflow_entity', None)
    if not entity:
        return ()
    try:
        machine = config.workflow_for(entity)
    except WorkflowError:
        return ()
    current = getattr(instance, 'workflow_state', None)
    return machine.allowed(
        current.name if current is not None else None,
        policy=config.policy_for(actor),
    )


# ---------------------------------------------------------------------------
# Form controls
# ---------------------------------------------------------------------------


@register.filter
def field_control(field):
    """Render a bound field's control with its accessible error state wired.

    Django's widgets emit neither ``aria-invalid`` nor ``aria-describedby``, so
    a field in error is visibly wrong but announced as fine. This adds both: the
    ``aria-invalid="true"`` that ``.mf-field [aria-invalid="true"]`` in
    ``components.css`` already keys on, and a ``describedby`` pointing at the
    ``-help`` and ``-error`` elements the field partial renders (see
    ``accounts/templates/registration/_field.html``). The rendered widget is
    ``SafeString``, so its markup is not escaped a second time.

    Returns the control unchanged when the field is valid and unhelped, so the
    common case carries no empty attributes.
    """
    described = []
    if field.help_text:
        described.append(f'{field.auto_id}-help')
    if field.errors:
        described.append(f'{field.auto_id}-error')

    attrs = {}
    if field.errors:
        attrs['aria-invalid'] = 'true'
    if described:
        attrs['aria-describedby'] = ' '.join(described)

    # Exactly one element may carry ``autofocus``. On a submitted form with
    # errors the ``role="alert"`` summary takes the focus (see the auth
    # templates), so the widget's own autofocus -- Django's ``AuthenticationForm``
    # sets one on the username input -- must be dropped. Two autofocus elements
    # is invalid HTML and the winner then depends on document order. On a clean
    # load no summary renders, so the first field keeps the focus it deserves.
    form = getattr(field, 'form', None)
    if form is not None and form.errors:
        attrs['autofocus'] = False

    return field.as_widget(attrs=attrs)
