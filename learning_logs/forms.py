from django import forms

from core import rendering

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
        try:
            rendering.check_renderable(value)
        except rendering.RenderInputTooLarge as exc:
            raise forms.ValidationError(str(exc)) from exc
        return value

