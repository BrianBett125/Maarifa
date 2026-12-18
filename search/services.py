"""PostgreSQL search with explicit owner and live-row fences."""
import html
import re
from dataclasses import dataclass

from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.contrib.postgres.search import SearchHeadline, SearchQuery, SearchRank
from django.db.models import Q, Value, Case, When, FloatField, F, CharField, TextField
from django.db.models.lookups import Lookup
from django.db.models.functions import Greatest
from django.utils import timezone
from django.utils.html import strip_tags

from core.config import settings
from learning_logs.models import ContentTag, Entry, Topic
from .models import SearchDocument

FILTER_RE = re.compile(r'(?<!\S)(tag|topic|state):("[^"]+"|\S+)', re.I)


class IndexedWordSimilarity(Lookup):
    """Emit the indexable ``query <% column`` form for pg_trgm word matches."""

    lookup_name = 'indexed_word_similarity'

    def as_sql(self, compiler, connection):
        lhs, lhs_params = self.process_lhs(compiler, connection)
        rhs, rhs_params = self.process_rhs(compiler, connection)
        return f'{rhs} <%% {lhs}', [*rhs_params, *lhs_params]


CharField.register_lookup(IndexedWordSimilarity)
TextField.register_lookup(IndexedWordSimilarity)


@dataclass
class ParsedQuery:
    text: str
    filters: dict


def parse_query(raw):
    filters = {}
    def take(match):
        filters[match.group(1).lower()] = match.group(2).strip('"')
        return ' '
    return ParsedQuery(FILTER_RE.sub(take, raw).strip(), filters)


def _live_objects(user, topic_ct, entry_ct, filters):
    topics = Topic.objects.filter(owner=user)
    entries = Entry.objects.filter(topic__owner=user, topic__deleted_at__isnull=True)
    if filters.get('topic'):
        topics = topics.filter(text__icontains=filters['topic'])
        entries = entries.filter(topic__text__icontains=filters['topic'])
    if filters.get('state'):
        topics = topics.filter(workflow_state__name__iexact=filters['state'])
        entries = entries.filter(workflow_state__name__iexact=filters['state'])
    if filters.get('tag'):
        ids = ContentTag.objects.filter(
            tag__owner=user, tag__name__iexact=filters['tag'],
            status=ContentTag.Status.ACCEPTED,
        ).values('content_type_id', 'object_id')
        topics = topics.filter(pk__in=ids.filter(content_type=topic_ct).values('object_id'))
        entries = entries.filter(pk__in=ids.filter(content_type=entry_ct).values('object_id'))
    return topics, entries


def search_documents(user, raw_query, *, filters=None, combine_full_text_and_fuzzy=False):
    parsed = parse_query(raw_query)
    filters = {**parsed.filters, **(filters or {})}
    query_text = parsed.text
    if len(raw_query) > 200:
        query_text = query_text[:200]
    if len(query_text) < settings.get('search.min_query_length', scope=user, default=2):
        return SearchDocument.objects.none()
    topic_ct = ContentType.objects.get_for_model(Topic)
    entry_ct = ContentType.objects.get_for_model(Entry)
    topics, entries = _live_objects(user, topic_ct, entry_ct, filters)
    eligible = Q(content_type=topic_ct, object_id__in=topics.values('pk')) | Q(
        content_type=entry_ct, object_id__in=entries.values('pk')
    )
    docs = SearchDocument.objects.filter(owner=user).filter(eligible)
    query = SearchQuery(query_text, search_type='websearch', config='simple')
    threshold = float(settings.get('search.fuzzy_threshold', scope=user, default=0.3))
    # Set the word-similarity threshold before evaluating the queryset.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('pg_trgm.word_similarity_threshold', %s, true)",
            [str(threshold)],
        )
    from django.contrib.postgres.search import TrigramWordSimilarity
    if combine_full_text_and_fuzzy:
        # The palette needs an exact-first result set at each keystroke. Keep
        # FTS probing, but materialize one indexed trigram candidate query so
        # the final bounded fetch does not repeat fuzzy matching work.
        has_full_text_match = docs.filter(tsv=query).exists()
        if has_full_text_match:
            docs = docs.filter(tsv=query).annotate(fuzzy=Value(0.0, output_field=FloatField()))
        else:
            if connection.in_atomic_block:
                with connection.cursor() as cursor:
                    cursor.execute('SET LOCAL enable_seqscan = off')
                    cursor.execute('SET LOCAL enable_indexscan = off')
            candidate_ids = list(SearchDocument.objects.filter(owner=user).filter(
                Q(title__indexed_word_similarity=query_text)
                | Q(body_text__indexed_word_similarity=query_text)
            ).values_list('pk', flat=True))
            if connection.in_atomic_block:
                with connection.cursor() as cursor:
                    cursor.execute('SET LOCAL enable_indexscan = on')
                    cursor.execute('SET LOCAL enable_seqscan = on')
            docs = docs.filter(pk__in=candidate_ids).annotate(fuzzy=Greatest(
                TrigramWordSimilarity(query_text, 'title'),
                TrigramWordSimilarity(query_text, 'body_text'),
            ))
    else:
        has_full_text_match = docs.filter(tsv=query).exists()
        if has_full_text_match:
            docs = docs.filter(tsv=query).annotate(fuzzy=Value(0.0, output_field=FloatField()))
        else:
            # PostgreSQL can use the trigram indexes when the query is the left
            # operand of <% (see IndexedWordSimilarity above).
            docs = docs.filter(
                Q(title__indexed_word_similarity=query_text)
                | Q(body_text__indexed_word_similarity=query_text)
            ).annotate(fuzzy=Greatest(
                TrigramWordSimilarity(query_text, 'title'),
                TrigramWordSimilarity(query_text, 'body_text'),
            ))
    docs = docs.annotate(rank=SearchRank(F('tsv'), query, cover_density=True))
    docs = docs.annotate(
        score=Greatest(F('rank'), Value(0.0, output_field=FloatField())),
        recent_boost=Case(
            When(updated_at__gte=timezone.now() - timezone.timedelta(days=7), then=Value(.05)),
            When(updated_at__gte=timezone.now() - timezone.timedelta(days=30), then=Value(.02)),
            default=Value(0.0), output_field=FloatField(),
        ),
    )
    docs = docs.annotate(score=F('score') + F('recent_boost') + F('fuzzy'))
    snippet_len = int(settings.get('search.snippet_length', scope=user, default=200))
    max_words = max(8, min(48, snippet_len // 5))
    docs = docs.annotate(snippet=SearchHeadline(
        Case(When(body_text='', then=F('title')), default=F('body_text'), output_field=TextField()),
        query, config='simple', start_sel='⟦', stop_sel='⟧',
        max_words=max_words, min_words=min(8, max_words), short_word=2,
    ))
    return docs.order_by('-score', '-updated_at', 'pk')


def safe_snippet(value):
    """Escape all database output; only generated highlight markers become markup."""
    pieces = re.split(r'(⟦|⟧)', value or '')
    out, marked = [], False
    for piece in pieces:
        if piece == '⟦':
            out.append('<mark>')
            marked = True
        elif piece == '⟧':
            out.append('</mark>')
            marked = False
        else:
            out.append(html.escape(strip_tags(piece), quote=True))
    if marked:
        out.append('</mark>')
    return ''.join(out)
