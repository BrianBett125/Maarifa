from datetime import date, timedelta

from django import forms
from django.utils import timezone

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


class ScheduleGenerateForm(forms.Form):
    WEEKDAYS = [
        ('0', 'Monday'), ('1', 'Tuesday'), ('2', 'Wednesday'),
        ('3', 'Thursday'), ('4', 'Friday'), ('5', 'Saturday'), ('6', 'Sunday'),
    ]
    days = forms.MultipleChoiceField(
        choices=WEEKDAYS, widget=forms.CheckboxSelectMultiple,
        label='Available days',
    )
    minutes_per_day = forms.IntegerField(
        min_value=1, max_value=1440, label='Minutes available per day',
        widget=forms.NumberInput(attrs={'min': 1, 'max': 1440, 'data-schedule-minutes': ''}),
    )
    deadline = forms.DateField(
        widget=forms.DateInput(attrs={
            'type': 'date', 'data-schedule-deadline': '',
            'data-schedule-today': '',
        }),
    )

    def __init__(self, *args, roadmap, initial_cadence=None, **kwargs):
        super().__init__(*args, **kwargs)
        cadence = initial_cadence or {}
        self.roadmap = roadmap
        today = timezone.localdate()
        self.fields['deadline'].widget.attrs['data-schedule-today'] = today.isoformat()
        self.fields['days'].initial = [str(day) for day in cadence.get('days', range(5))]
        self.fields['minutes_per_day'].initial = cadence.get('minutes_per_day', 45)
        initial_deadline = cadence.get('deadline') or roadmap.deadline
        if isinstance(initial_deadline, str):
            try:
                initial_deadline = date.fromisoformat(initial_deadline)
            except ValueError:
                initial_deadline = None
        if initial_deadline is None or initial_deadline < today or initial_deadline > today + timedelta(days=730):
            initial_deadline = today + timedelta(days=30)
        self.fields['deadline'].initial = initial_deadline

    def clean_days(self):
        days = sorted({int(day) for day in self.cleaned_data['days']})
        if not days:
            raise forms.ValidationError('Choose at least one available day.')
        return days

    def clean_deadline(self):
        deadline = self.cleaned_data['deadline']
        if deadline < timezone.localdate():
            raise forms.ValidationError('Choose today or a future date.')
        if deadline > timezone.localdate() + timedelta(days=730):
            raise forms.ValidationError('Choose a deadline within the next two years.')
        return deadline

    def clean(self):
        cleaned = super().clean()
        days = cleaned.get('days')
        deadline = cleaned.get('deadline')
        if days and deadline:
            today = timezone.localdate()
            available = any(
                day.weekday() in days
                for offset in range((deadline - today).days + 1)
                for day in [today + timedelta(days=offset)]
            )
            if not available:
                raise forms.ValidationError('Choose an available day on or before the deadline.')
        return cleaned
