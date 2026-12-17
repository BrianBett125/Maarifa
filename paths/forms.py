from django import forms

from core.config import settings
from learning_logs.models import Entry
from .models import Lesson, Module, Roadmap


class RoadmapForm(forms.ModelForm):
    class Meta:
        model = Roadmap
        fields = ('title', 'description', 'deadline')
        widgets = {'deadline': forms.DateInput(attrs={'type': 'date'})}


class ModuleForm(forms.ModelForm):
    class Meta:
        model = Module
        fields = ('title',)


class LessonForm(forms.ModelForm):
    class Meta:
        model = Lesson
        fields = ('title', 'objective', 'estimate_minutes', 'due_date', 'entry')
        widgets = {'due_date': forms.DateInput(attrs={'type': 'date'}), 'estimate_minutes': forms.NumberInput(attrs={'min': 1})}

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.fields['entry'].queryset = Entry.objects.filter(topic__owner=owner).select_related('topic')
        self.fields['estimate_minutes'].initial = settings.get(
            'paths.default_lesson_minutes', default=30
        )

    def clean_estimate_minutes(self):
        value = self.cleaned_data['estimate_minutes']
        if not 1 <= value <= 10000:
            raise forms.ValidationError('Choose an estimate from 1 to 10000 minutes.')
        return value

    def clean_entry(self):
        entry = self.cleaned_data.get('entry')
        if entry and entry.topic.owner_id != self.owner.pk:
            raise forms.ValidationError('Choose an entry you own.')
        return entry

    def save(self, commit=True):
        lesson = super().save(commit=False)
        if lesson.entry_id:
            lesson.entry_unavailable = False
        if commit:
            lesson.save()
            self.save_m2m()
        return lesson


class PrerequisiteForm(forms.Form):
    from_lesson = forms.ModelChoiceField(queryset=Lesson.objects.none(), label='Prerequisite lesson')
    hard = forms.BooleanField(required=False, initial=True)

    def __init__(self, *args, roadmap, current_lesson, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['from_lesson'].queryset = Lesson.objects.filter(
            module__roadmap=roadmap
        ).exclude(pk=current_lesson.pk).select_related('module')
