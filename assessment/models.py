from uuid import uuid4

from django.contrib.auth.models import User
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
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
    learning_step = models.PositiveSmallIntegerField(default=0)
    relearning = models.BooleanField(default=False)
    due_at = models.DateTimeField(null=True, blank=True)
    buried_until = models.DateField(null=True, blank=True)
    reps = models.PositiveIntegerField(default=0)
    lapses = models.PositiveIntegerField(default=0)
    last_reviewed_at = models.DateTimeField(null=True, blank=True)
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


class CardProposal(models.Model):
    class Status(models.TextChoices):
        SUGGESTED = 'suggested', _('Suggested')
        ACCEPTED = 'accepted', _('Accepted')
        DISMISSED = 'dismissed', _('Dismissed')

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='card_proposals')
    entry = models.ForeignKey('learning_logs.Entry', on_delete=models.CASCADE, related_name='card_proposals')
    front_md = models.TextField()
    back_md = models.TextField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SUGGESTED)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['pk']
        indexes = [models.Index(fields=['owner', 'entry', 'status'], name='assess_card_proposal_idx')]


class ReviewSession(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='review_sessions')
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    initial_count = models.PositiveSmallIntegerField(default=0)
    catch_up = models.BooleanField(default=False)
    queue_card_ids = models.JSONField(default=list)

    class Meta:
        ordering = ['-started_at', '-pk']
        constraints = [models.UniqueConstraint(fields=['owner'], condition=models.Q(finished_at__isnull=True), name='assess_one_active_session')]


class ReviewLog(models.Model):
    class Grade(models.TextChoices):
        AGAIN = 'again', _('Again')
        HARD = 'hard', _('Hard')
        GOOD = 'good', _('Good')
        EASY = 'easy', _('Easy')

    session = models.ForeignKey(ReviewSession, on_delete=models.CASCADE, related_name='logs')
    card = models.ForeignKey(Card, on_delete=models.PROTECT, related_name='review_logs')
    # Immutable scope at review time. Numeric snapshots preserve attribution even
    # if a card is later moved or its topic is removed.
    scope_deck_id = models.PositiveBigIntegerField(null=True, blank=True)
    scope_topic_id = models.PositiveBigIntegerField(null=True, blank=True)
    token = models.UUIDField()
    grade = models.CharField(max_length=8, choices=Grade.choices)
    reviewed_at = models.DateTimeField(default=timezone.now)
    interval_before = models.PositiveIntegerField(default=0)
    interval_after = models.PositiveIntegerField(default=0)
    ease_before = models.DecimalField(max_digits=4, decimal_places=2)
    ease_after = models.DecimalField(max_digits=4, decimal_places=2)
    state_before = models.CharField(max_length=12)
    state_after = models.CharField(max_length=12)
    step_before = models.PositiveSmallIntegerField(default=0)
    step_after = models.PositiveSmallIntegerField(default=0)
    lapses_before = models.PositiveIntegerField(default=0)
    lapses_after = models.PositiveIntegerField(default=0)
    reps_before = models.PositiveIntegerField(default=0)
    reps_after = models.PositiveIntegerField(default=0)
    due_before = models.DateTimeField(null=True, blank=True)
    due_after = models.DateTimeField(null=True, blank=True)
    last_reviewed_before = models.DateTimeField(null=True, blank=True)
    last_reviewed_after = models.DateTimeField(null=True, blank=True)
    relearning_before = models.BooleanField(default=False)
    relearning_after = models.BooleanField(default=False)
    suspended_from_before = models.CharField(max_length=12, blank=True, default='')
    suspended_from_after = models.CharField(max_length=12, blank=True, default='')
    duration_ms = models.PositiveIntegerField(default=0)
    undone_at = models.DateTimeField(null=True, blank=True)
    undo_token = models.UUIDField(null=True, blank=True)

    class Meta:
        ordering = ['reviewed_at', 'pk']
        constraints = [models.UniqueConstraint(fields=['session', 'token'], name='assess_review_session_token_unique')]


class Quiz(models.Model):
    class Source(models.TextChoices):
        MANUAL = 'manual', _('Manual')
        AI = 'ai', _('AI generated')

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='assessment_quizzes')
    title = models.CharField(max_length=200)
    topic = models.ForeignKey(
        'learning_logs.Topic', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='quizzes',
    )
    source = models.CharField(max_length=8, choices=Source.choices, default=Source.MANUAL)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['title', 'pk']
        indexes = [models.Index(fields=['owner', 'updated_at'], name='assess_quiz_owner_updated_idx')]

    def clean(self):
        super().clean()
        if self.topic_id and self.topic.owner_id != self.owner_id:
            raise ValidationError({'topic': _('Choose a topic you own.')})


class Question(models.Model):
    class Kind(models.TextChoices):
        MULTIPLE_CHOICE = 'mc', _('Multiple choice')
        OPEN = 'open', _('Open ended')

    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name='questions')
    kind = models.CharField(max_length=4, choices=Kind.choices)
    prompt_md = models.TextField()
    explanation_md = models.TextField(blank=True)
    grading_rubric = models.TextField(blank=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['position', 'pk']
        constraints = [models.UniqueConstraint(fields=['quiz', 'position'], name='assess_question_position_unique')]

    def clean(self):
        super().clean()
        if self.kind == self.Kind.MULTIPLE_CHOICE and self.pk:
            choices = self.choices.all()
            if choices.count() < 2 or choices.filter(is_correct=True).count() != 1:
                raise ValidationError(_('Multiple-choice questions need at least two choices and exactly one correct choice.'))
        elif self.kind == self.Kind.OPEN and self.pk and self.choices.exists():
            raise ValidationError(_('Open-ended questions cannot have choices.'))


class Choice(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='choices')
    text = models.CharField(max_length=500)
    is_correct = models.BooleanField(default=False)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['position', 'pk']
        constraints = [
            models.UniqueConstraint(
                fields=['question'], condition=models.Q(is_correct=True),
                name='assess_choice_one_correct',
            ),
            models.UniqueConstraint(fields=['question', 'position'], name='assess_choice_position_unique'),
        ]

    def clean(self):
        super().clean()
        if self.question_id and self.question.kind != Question.Kind.MULTIPLE_CHOICE:
            raise ValidationError({'question': _('Choices belong to multiple-choice questions.')})
        if not self.text.strip():
            raise ValidationError({'text': _('Choice text cannot be blank.')})


class QuizAttempt(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.PROTECT, related_name='attempts')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='quiz_attempts')
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    score = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    answers = models.JSONField(default=dict)
    shuffle_seed = models.PositiveBigIntegerField()
    source_topic_id = models.PositiveBigIntegerField(null=True, blank=True)
    question_count = models.PositiveSmallIntegerField(default=0)
    missed_count = models.PositiveSmallIntegerField(default=0)
    start_token = models.UUIDField(default=uuid4)

    class Meta:
        ordering = ['-started_at', '-pk']
        indexes = [models.Index(fields=['user', 'source_topic_id', 'finished_at'], name='assess_attempt_topic_idx')]
        constraints = [
            models.UniqueConstraint(fields=['user', 'start_token'], name='assess_attempt_start_token_unique'),
            models.CheckConstraint(
                condition=models.Q(score__isnull=True) | (models.Q(score__gte=0) & models.Q(score__lte=1)),
                name='assess_attempt_score_range',
            ),
            models.CheckConstraint(
                condition=models.Q(missed_count__lte=models.F('question_count')),
                name='assess_attempt_misses_lte_questions',
            ),
        ]

    def clean(self):
        super().clean()
        if self.quiz_id and self.user_id and self.quiz.owner_id != self.user_id:
            raise ValidationError({'quiz': _('You can only attempt a quiz you own.')})
        if (
            self.source_topic_id
            and self.user_id
        ):
            from learning_logs.models import Topic

            if not Topic.objects.filter(pk=self.source_topic_id, owner_id=self.user_id).exists():
                raise ValidationError({'source_topic_id': _('The quiz topic must belong to the quiz owner.')})

    @property
    def score_percent(self):
        return int((self.score or 0) * 100)

    def save(self, *args, **kwargs):
        if self.pk and QuizAttempt.objects.filter(pk=self.pk, finished_at__isnull=False).exists():
            raise ValidationError(_('Completed quiz attempts are immutable.'))
        super().save(*args, **kwargs)


class SelfAssessment(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='self_assessments')
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    confidence = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(default=timezone.now)
    token = models.UUIDField(default=uuid4)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['user', 'content_type', 'object_id', '-created_at'], name='assess_confidence_latest_idx')]
        constraints = [
            models.CheckConstraint(condition=models.Q(confidence__gte=1, confidence__lte=5), name='assess_confidence_range'),
            models.UniqueConstraint(fields=['user', 'token'], name='assess_confidence_token_unique'),
        ]

    def clean(self):
        super().clean()
        if (
            not isinstance(self.confidence, int)
            or isinstance(self.confidence, bool)
            or not 1 <= self.confidence <= 5
        ):
            raise ValidationError({'confidence': _('Confidence must be between 1 and 5.')})
        if not self.content_type_id:
            raise ValidationError({'content_type': _('Choose a topic or entry.')})
        model = self.content_type.model_class()
        if model is None or model._meta.label_lower not in {'learning_logs.topic', 'learning_logs.entry'}:
            raise ValidationError({'content_type': _('Confidence can only be recorded for a topic or entry.')})
        owner_filter = {'owner': self.user} if model._meta.model_name == 'topic' else {
            'topic__owner': self.user,
            'topic__deleted_at__isnull': True,
        }
        if not model.objects.filter(
            pk=self.object_id, deleted_at__isnull=True, **owner_filter,
        ).exists():
            raise ValidationError({'object_id': _('Choose content you own.')})

