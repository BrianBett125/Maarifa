from django import forms
from django.utils.translation import gettext_lazy as _

from .limits import export_formats
from learning_logs.models import Topic


class ExportForm(forms.Form):
    format = forms.ChoiceField(label=_('Format'))
    scope = forms.ChoiceField(label=_('Scope'), choices=[
        ('all', _('All my active data')), ('topic', _('One topic and its notes')),
    ])
    topic = forms.ModelChoiceField(
        label=_('Topic'), queryset=Topic.objects.none(), required=False,
        help_text=_('Choose a topic when exporting only one topic.'),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields['topic'].queryset = Topic.objects.filter(owner=user, deleted_at__isnull=True)
        available = export_formats(user)
        labels = {'json': _('JSON'), 'markdown': _('Markdown ZIP'), 'pdf': _('PDF')}
        self.fields['format'].choices = [(fmt, labels[fmt]) for fmt in available]
        if not available:
            self.fields['format'].choices = [('', _('No export formats are currently enabled'))]
            self.fields['format'].disabled = True

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('scope') == 'topic' and not cleaned.get('topic'):
            self.add_error('topic', _('Choose a topic for this export.'))
        return cleaned


class ImportUploadForm(forms.Form):
    file = forms.FileField(label=_('Import file'))

    def clean_file(self):
        uploaded = self.cleaned_data['file']
        if uploaded.size == 0:
            raise forms.ValidationError(_('Choose a non-empty file.'))
        return uploaded


class ImportConfirmForm(forms.Form):
    duplicate_strategy = forms.ChoiceField(
        label=_('When imported content already exists'),
        choices=[('skip', _('Skip duplicates')), ('merge', _('Merge into matching items')),
                 ('rename', _('Import duplicates with new names'))],
    )
