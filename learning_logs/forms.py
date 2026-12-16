from django import forms
from django.template.defaultfilters import filesizeformat
from django.utils.translation import gettext as _

from core import media, rendering
from core.config import allowed_media_types, max_upload_bytes, max_editor_chars

from .models import Attachment, Topic, Entry, EntryTemplate

class TopicForm(forms.ModelForm):
    tag_names = forms.CharField(required=False, label='Tags')
    version = forms.IntegerField(min_value=1, required=False, widget=forms.HiddenInput)

    def __init__(self, *args, require_version=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['version'].required = require_version

    class Meta:
        model = Topic
        fields = ['text']
        labels = {'text': ''}
        # The reference omits the visible label, which left the control with no
        # accessible name (axe: CRITICAL 'label'). An aria-label names it for
        # screen readers without adding anything visible.
        widgets = {'text': forms.TextInput(attrs={'aria-label': 'Topic text'})}

class EntryForm(forms.ModelForm):
    tag_names = forms.CharField(required=False, label='Tags')
    version = forms.IntegerField(min_value=1, required=False, widget=forms.HiddenInput)

    def __init__(self, *args, require_version=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['version'].required = require_version

    class Meta:
        model = Entry
        # ``body_markdown`` is the authoring field: the raw Markdown the author
        # types. ``body_html`` is derived by ``Entry.save`` and is never edited
        # directly, so it is not a form field.
        fields = ['title', 'body_markdown']
        labels = {'body_markdown': ''}
        widgets = {
            'title': forms.TextInput(attrs={'aria-label': 'Entry title'}),
            'body_markdown': forms.Textarea(
                attrs={'cols': 80, 'aria-label': 'Entry text'}
            )
        }

    def clean_body_markdown(self):
        """Reject a body the renderer will not render, as a field error.

        ``Entry.save`` renders ``body_markdown`` through ``core.config``
        ``render_markdown``, which raises ``RenderInputTooLarge`` past the
        Phase 13 bounds (``core.rendering``). Without this check that raise
        reaches the view during ``save`` and surfaces as a 500; validating here
        turns it into the same inline form error any other bad input produces.
        The bound itself stays in ``core.rendering`` -- this only surfaces it.
        """
        value = self.cleaned_data['body_markdown']
        limit = max_editor_chars()
        if len(value) > limit:
            raise forms.ValidationError(
                f'Entry text must be {limit:,} characters or fewer.', code='max_chars'
            )
        try:
            rendering.check_renderable(value)
        except rendering.RenderInputTooLarge as exc:
            raise forms.ValidationError(str(exc), code='render_bound') from exc
        from core.config import settings
        from .links import MAX_LINK_LABEL_LENGTH, extract_link_refs

        max_links = settings.get('links.max_per_entry', default=200)
        try:
            max_links = max(0, min(5000, int(max_links)))
        except (TypeError, ValueError):
            max_links = 200
        refs = extract_link_refs(value)
        if len(refs) > max_links:
            raise forms.ValidationError(
                _('An entry can contain at most %(count)s unique links.')
                % {'count': max_links},
                code='max_links',
            )
        if any(len(label) > MAX_LINK_LABEL_LENGTH for label in refs.values()):
            raise forms.ValidationError(
                _('Link labels must be %(count)s characters or fewer.')
                % {'count': MAX_LINK_LABEL_LENGTH},
                code='link_label_too_long',
            )
        return value


class EntryTemplateForm(forms.ModelForm):
    """A user-owned reusable Markdown structure."""

    class Meta:
        model = EntryTemplate
        fields = ['name', 'description', 'body_markdown']
        widgets = {
            'name': forms.TextInput(attrs={'maxlength': 120}),
            'description': forms.TextInput(attrs={'maxlength': 500}),
            'body_markdown': forms.Textarea(attrs={'rows': 8, 'aria-label': 'Template text'}),
        }

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if not name:
            raise forms.ValidationError(_('A template name is required.'))
        return name

    def clean_description(self):
        return self.cleaned_data['description'].strip()

    def clean_body_markdown(self):
        value = self.cleaned_data['body_markdown']
        limit = max_editor_chars()
        if len(value) > limit:
            raise forms.ValidationError(
                _('Template text must be %(limit)s characters or fewer.') % {'limit': f'{limit:,}'},
                code='max_chars',
            )
        try:
            rendering.check_renderable(value)
        except rendering.RenderInputTooLarge as exc:
            raise forms.ValidationError(str(exc), code='render_bound') from exc
        return value


class AttachmentForm(forms.ModelForm):
    """Validate an uploaded file against the operator-set media policy (Phase 16).

    The enforcement lives in the pure ``core.media`` policy; this form only
    resolves the two ``Setting`` values through ``core.config`` (so an operator
    raising ``media.max_upload_mb`` or narrowing ``media.allowed_types`` changes
    what is accepted with no code change) and surfaces a policy rejection as the
    same inline field error any other bad input produces. Only ``file`` is a form
    field: ``entry`` and the recorded metadata are set by the view once the file
    has passed.
    """

    class Meta:
        model = Attachment
        fields = ['file']
        labels = {'file': ''}
        widgets = {
            'file': forms.ClearableFileInput(attrs={'aria-label': 'Attach a file'})
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        media_types = sorted(allowed_media_types())
        self.fields['file'].widget.attrs['accept'] = ','.join(
            media_types
        )
        self.fields['file'].help_text = (
            f'Allowed: {", ".join(media_types)}. '
            f'Maximum size: {filesizeformat(max_upload_bytes())}.'
        )

    def clean_file(self):
        """Reject a file the media policy does not allow.

        ``check_upload`` raises ``DisallowedType`` or ``UploadTooLarge`` -- both
        ``ValueError`` -- whose message already reads as a user-facing sentence.
        Without this check the rejection would have no defined home: the view
        would have to special-case it, and the type/size rules would live in two
        places. Here they live once, in ``core.media``.
        """
        uploaded = self.cleaned_data['file']
        try:
            media.check_upload(
                getattr(uploaded, 'content_type', '') or '',
                uploaded.size,
                allowed_media_types(),
                max_upload_bytes(),
            )
        except media.UploadPolicyError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return uploaded
        return uploaded

