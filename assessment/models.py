from django.contrib.auth.models import User
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Deck(models.Model):
    owner = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='assessment_decks'
    )
    name = models.CharField(max_length=120)
    topic = models.ForeignKey(
        'learning_logs.Topic',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='assessment_decks',
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name', 'pk']
        indexes = [models.Index(fields=['owner', 'name'], name='assess_deck_owner_name_idx')]

    def __str__(self):
        return self.name


class Card(models.Model):
    class Kind(models.TextChoices):
        BASIC = 'basic', _('Basic')
        CLOZE = 'cloze', _('Cloze')

    class State(models.TextChoices):
        NEW = 'new', _('New')
        LEARNING = 'learning', _('Learning')
        REVIEW = 'review', _('Review')
        SUSPENDED = 'suspended', _('Suspended')

    deck = models.ForeignKey(Deck, on_delete=models.CASCADE, related_name='cards')
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.BASIC)
    front_md = models.TextField()
    back_md = models.TextField()
    front_html = models.TextField(blank=True, editable=False)
    back_html = models.TextField(blank=True, editable=False)
    source_entry = models.ForeignKey(
        'learning_logs.Entry',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='flashcards',
    )
    state = models.CharField(max_length=12, choices=State.choices, default=State.NEW)
    suspended_from_state = models.CharField(
        max_length=12, choices=State.choices, blank=True, default=''
    )
    ease = models.DecimalField(
        max_digits=4, decimal_places=2, default=2.50, validators=[MinValueValidator(1)]
    )
    interval_days = models.PositiveIntegerField(default=0)
    due_at = models.DateTimeField(null=True, blank=True)
    buried_until = models.DateField(null=True, blank=True)
    reps = models.PositiveIntegerField(default=0)
    lapses = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['pk']
        indexes = [
            models.Index(fields=['deck', 'state', 'id'], name='assess_card_deck_state_idx'),
            models.Index(fields=['state', 'due_at'], name='assess_card_state_due_idx'),
            models.Index(fields=['source_entry'], name='assess_card_source_idx'),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ease__gte=1), name='assess_card_ease_min'
            ),
        ]

    def save(self, *args, **kwargs):
        update_fields = kwargs.get('update_fields')
        if update_fields is None or 'front_md' in update_fields or 'back_md' in update_fields:
            from core.config import render_markdown

            self.front_html = render_markdown(self.front_md)
            self.back_html = render_markdown(self.back_md)
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'front_html', 'back_html'}
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.deck.name}: {self.front_md[:50]}'

