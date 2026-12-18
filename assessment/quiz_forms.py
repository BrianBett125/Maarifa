"""Server-side forms for the manual quiz and confidence flows."""

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from core.config import max_editor_chars
from core.rendering import RenderInputTooLarge, check_renderable
from learning_logs.models import Topic

from .models import Quiz, Question


class QuizForm(forms.ModelForm):
    class Meta:
        model = Quiz
        fields = ('title', 'topic')
        widgets = {'title': forms.TextInput(attrs={'maxlength': 200})}

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.instance.owner = owner
        self.fields['title'].strip = False
        self.fields['topic'].queryset = Topic.objects.filter(
            owner=owner, deleted_at__isnull=True,
        ).order_by('text')

    def clean_title(self):
        title = self.cleaned_data['title'].strip()
        if not title:
            raise ValidationError(_('A quiz title is required.'))
        return title

    def save(self, commit=True):
        quiz = super().save(commit=False)
        quiz.owner = self.owner
        if commit:
            quiz.save()
        return quiz


class QuestionForm(forms.Form):
    kind = forms.ChoiceField(choices=Question.Kind.choices, initial=Question.Kind.MULTIPLE_CHOICE)
    prompt_md = forms.CharField(
        label=_('Question'), strip=False,
        widget=forms.Textarea(attrs={'rows': 4, 'aria-label': _('Question prompt')}),
    )
    explanation_md = forms.CharField(
        label=_('Explanation or model answer'), required=False, strip=False,
        widget=forms.Textarea(attrs={'rows': 5, 'aria-label': _('Explanation or model answer')}),
    )
    choice_options = forms.CharField(
        label=_('Choices, one per line'), required=False, strip=False,
        widget=forms.Textarea(attrs={'rows': 6, 'aria-label': _('Multiple-choice options')}),
        help_text=_('Enter one choice on each line. For multiple-choice questions, mark the correct choice number below.'),
    )
    correct_choice = forms.IntegerField(
        label=_('Correct choice number'), required=False, min_value=1,
        widget=forms.NumberInput(attrs={'min': 1, 'step': 1}),
    )

    def clean_prompt_md(self):
        value = self.cleaned_data['prompt_md']
        if not value.strip():
            raise ValidationError(_('Enter a question prompt.'))
        try:
            return check_renderable(value)
        except RenderInputTooLarge as exc:
            raise ValidationError(str(exc)) from exc

    def clean_explanation_md(self):
        value = self.cleaned_data.get('explanation_md', '')
        if len(value) > max_editor_chars():
            raise ValidationError(_('The explanation is too long.'))
        try:
            return check_renderable(value)
        except RenderInputTooLarge as exc:
            raise ValidationError(str(exc)) from exc

    def clean_choice_options(self):
        raw = self.cleaned_data.get('choice_options', '')
        if len(raw) > max_editor_chars():
            raise ValidationError(_('The choice list is too long.'))
        choices = [line.strip() for line in raw.splitlines() if line.strip()]
        if any(len(choice) > 500 for choice in choices):
            raise ValidationError(_('Each choice must be 500 characters or fewer.'))
        if len({choice.casefold() for choice in choices}) != len(choices):
            raise ValidationError(_('Choices must be distinct.'))
        return choices

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get('kind')
        choices = cleaned.get('choice_options', [])
        correct = cleaned.get('correct_choice')
        if kind == Question.Kind.MULTIPLE_CHOICE:
            if len(choices) < 2:
                self.add_error('choice_options', _('Add at least two choices.'))
            if correct is None or not 1 <= correct <= len(choices):
                self.add_error('correct_choice', _('Choose one of the listed choices as correct.'))
        elif kind == Question.Kind.OPEN:
            if choices:
                self.add_error('choice_options', _('Open-ended questions do not use choices.'))
            if not cleaned.get('explanation_md', '').strip():
                self.add_error('explanation_md', _('Add a model answer so you can self-grade this question.'))
        return cleaned


class ConfidenceForm(forms.Form):
    confidence = forms.TypedChoiceField(
        label=_('How confident are you?'),
        choices=(
            (1, _('1 — Not confident yet')),
            (2, _('2 — A little confident')),
            (3, _('3 — Somewhat confident')),
            (4, _('4 — Quite confident')),
            (5, _('5 — Very confident')),
        ),
        coerce=int,
        widget=forms.RadioSelect,
    )
    token = forms.UUIDField(widget=forms.HiddenInput)
