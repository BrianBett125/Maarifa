from django import forms
from .models import Topic, Entry

class TopicForm(forms.ModelForm):
    class Meta:
        model = Topic
        fields = ['text']
        labels = {'text': ''}
        # The reference omits the visible label, which left the control with no
        # accessible name (axe: CRITICAL 'label'). An aria-label names it for
        # screen readers without adding anything visible.
        widgets = {'text': forms.TextInput(attrs={'aria-label': 'Topic text'})}

class EntryForm(forms.ModelForm):
    class Meta:
        model = Entry
        # ``body_markdown`` is the authoring field: the raw Markdown the author
        # types. ``body_html`` is derived by ``Entry.save`` and is never edited
        # directly, so it is not a form field.
        fields = ['body_markdown']
        labels = {'body_markdown': ''}
        widgets = {
            'body_markdown': forms.Textarea(
                attrs={'cols': 80, 'aria-label': 'Entry text'}
            )
        }

