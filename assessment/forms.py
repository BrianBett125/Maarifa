from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from core.config import max_editor_chars
from core import rendering
from core.rendering import RenderInputTooLarge
from learning_logs.models import Topic

from .cloze import ClozeSyntaxError, parse_cloze
from .models import Card, Deck


def _validate_markdown(value, label):
    limit = max_editor_chars()
    if len(value) > limit:
        raise ValidationError(
            _('%(label)s must be %(limit)s characters or fewer.')
            % {'label': label, 'limit': f'{limit:,}'}
        )
    try:
        rendering.check_renderable(value)
    except RenderInputTooLarge as exc:
        raise ValidationError(str(exc)) from exc
    return value


class DeckForm(forms.ModelForm):
    class Meta:
        model = Deck
        fields = ('name', 'topic')
        widgets = {
            'name': forms.TextInput(attrs={'maxlength': 120}),
        }

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.fields['name'].strip = False
        self.fields['topic'].queryset = Topic.objects.filter(owner=owner).order_by('text')

    def clean_name(self):
        value = self.cleaned_data['name'].strip()
        if not value:
            raise ValidationError(_('A deck name is required.'))
        return value

    def clean_topic(self):
        topic = self.cleaned_data.get('topic')
        if topic and topic.owner_id != self.owner.pk:
            raise ValidationError(_('Choose a topic you own.'))
        return topic


class CardCreateForm(forms.Form):
    kind = forms.ChoiceField(choices=Card.Kind.choices, initial=Card.Kind.BASIC)
    front_md = forms.CharField(
        label=_('Front'),
        strip=False,
        widget=forms.Textarea(attrs={'rows': 8, 'aria-label': _('Card front')}),
    )
    back_md = forms.CharField(
        label=_('Back'),
        required=False,
        strip=False,
        widget=forms.Textarea(attrs={'rows': 8, 'aria-label': _('Card back')}),
    )

    def clean_front_md(self):
        value = self.cleaned_data['front_md']
        if not value.strip():
            raise ValidationError(_('Enter a card front.'))
        return _validate_markdown(value, _('Card front'))

    def clean_back_md(self):
        value = self.cleaned_data.get('back_md', '')
        return _validate_markdown(value, _('Card back'))

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get('kind')
        front = cleaned.get('front_md')
        back = cleaned.get('back_md', '')
        if kind == Card.Kind.BASIC and not back.strip():
            self.add_error('back_md', _('Enter a card back.'))
        elif kind == Card.Kind.CLOZE and front:
            try:
                parse_cloze(front)
            except ClozeSyntaxError as exc:
                self.add_error('front_md', str(exc))
        return cleaned


class CardEditForm(forms.ModelForm):
    class Meta:
        model = Card
        fields = ('front_md', 'back_md')
        widgets = {
            'front_md': forms.Textarea(attrs={'rows': 8, 'aria-label': _('Card front')}),
            'back_md': forms.Textarea(attrs={'rows': 8, 'aria-label': _('Card back')}),
        }

    def clean_front_md(self):
        value = self.cleaned_data['front_md']
        if not value.strip():
            raise ValidationError(_('Enter a card front.'))
        return _validate_markdown(value, _('Card front'))

    def clean_back_md(self):
        value = self.cleaned_data['back_md']
        if not value.strip():
            raise ValidationError(_('Enter a card back.'))
        return _validate_markdown(value, _('Card back'))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['front_md'].strip = False
        self.fields['back_md'].strip = False


class CardFromSelectionForm(forms.Form):
    deck = forms.ModelChoiceField(queryset=Deck.objects.none(), label=_('Deck'))
    front_md = forms.CharField(
        label=_('Selected text'),
        strip=False,
        widget=forms.Textarea(attrs={'rows': 5, 'aria-label': _('Selected text')}),
    )
    back_md = forms.CharField(
        label=_('Answer'),
        strip=False,
        widget=forms.Textarea(attrs={'rows': 5, 'aria-label': _('Card answer')}),
    )

    def __init__(self, *args, owner, entry, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.entry = entry
        self.fields['deck'].queryset = Deck.objects.filter(owner=owner)
        self.initial.setdefault('front_md', entry.body_markdown[:1000])

    def clean_front_md(self):
        value = self.cleaned_data['front_md']
        if not value.strip():
            raise ValidationError(_('Select or enter text for the card front.'))
        if len(value) > 10_000:
            raise ValidationError(_('Selected text must be 10,000 characters or fewer.'))
        return _validate_markdown(value, _('Selected text'))

    def clean_back_md(self):
        value = self.cleaned_data['back_md']
        if not value.strip():
            raise ValidationError(_('Enter a card answer.'))
        return _validate_markdown(value, _('Card answer'))

