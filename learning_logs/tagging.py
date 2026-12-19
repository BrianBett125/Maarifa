"""Owner-scoped tag normalization and assignment services."""

import hashlib
import unicodedata

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.utils.text import slugify

from core.config import settings

from .models import ContentTag, Entry, Tag, Topic


TAGGABLE_MODELS = (Topic, Entry)


def normalize_name(value):
    """Normalize a display name using the phase's Unicode rules."""
    if not isinstance(value, str):
        raise ValidationError("Tag names must be text.")
    name = " ".join(unicodedata.normalize("NFKC", value).split())
    if not name:
        raise ValidationError("Tag names cannot be empty.")
    maximum = _positive_setting("tags.max_length", 40)
    if len(name) > maximum:
        raise ValidationError(f"Tag names must be {maximum} characters or fewer.")
    return name


def _slug_for(name):
    key = name.casefold()
    slug = slugify(key, allow_unicode=True)
    if not slug:
        slug = f"emoji-{hashlib.sha256(key.encode()).hexdigest()[:16]}"
    return slug[:64].rstrip("-")


def _positive_setting(key, default):
    try:
        value = int(settings.get(key, default=default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


@transaction.atomic
def get_or_create_tag(owner, value):
    """Return a canonical owner tag using the shared normalization rules."""
    return _tag_for_name(owner, normalize_name(value))


def _tag_for_name(owner, name):
    slug = _slug_for(name)
    existing = Tag.objects.filter(owner=owner, slug=slug).first()
    if existing:
        if normalize_name(existing.name).casefold() == name.casefold():
            return existing
        suffix = hashlib.sha256(name.casefold().encode()).hexdigest()[:10]
        slug = f"{slug[:53]}-{suffix}"
    try:
        return Tag.objects.get_or_create(
            owner=owner, slug=slug, defaults={"name": name}
        )[0]
    except IntegrityError:
        return Tag.objects.get(owner=owner, slug=slug)


def _content_type_for(obj):
    if not isinstance(obj, TAGGABLE_MODELS):
        raise ValidationError("Tags can only be assigned to topics and entries.")
    return ContentType.objects.get_for_model(obj, for_concrete_model=True)


def _owner_for(obj):
    return obj.owner if isinstance(obj, Topic) else obj.topic.owner


@transaction.atomic
def set_tags(obj, names):
    """Replace manual assignments after validating ownership and limits."""
    content_type = _content_type_for(obj)
    if obj.deleted_at is not None or (
        isinstance(obj, Entry) and obj.topic.deleted_at is not None
    ):
        raise ValidationError("Tags can only be changed on live content.")
    owner = _owner_for(obj)
    normalized = []
    seen = set()
    for raw_name in names:
        name = normalize_name(raw_name)
        key = name.casefold()
        if key not in seen:
            normalized.append(name)
            seen.add(key)
    maximum = _positive_setting("tags.max_per_item", 10)
    if len(normalized) > maximum:
        raise ValidationError(f"An item can have at most {maximum} tags.")

    tags = [_tag_for_name(owner, name) for name in normalized]
    existing = list(
        ContentTag.objects.select_for_update().filter(
            content_type=content_type, object_id=obj.pk
        )
    )
    desired_ids = {tag.pk for tag in tags}
    manual_ids = {
        assignment.tag_id
        for assignment in existing
        if assignment.source == ContentTag.Source.MANUAL
    }
    ContentTag.objects.filter(
        content_type=content_type,
        object_id=obj.pk,
        source=ContentTag.Source.MANUAL,
        tag_id__in=manual_ids - desired_ids,
    ).delete()
    assigned_ids = set()
    for assignment in existing:
        if assignment.tag_id in desired_ids:
            assigned_ids.add(assignment.tag_id)
            if assignment.source != ContentTag.Source.MANUAL:
                assignment.source = ContentTag.Source.MANUAL
                assignment.status = ContentTag.Status.ACCEPTED
                assignment.save(update_fields=["source", "status"])
    for tag in tags:
        if tag.pk in assigned_ids:
            continue
        assignment, created = ContentTag.objects.get_or_create(
            tag=tag,
            content_type=content_type,
            object_id=obj.pk,
            defaults={"source": ContentTag.Source.MANUAL},
        )
        if not created and assignment.source != ContentTag.Source.MANUAL:
            assignment.source = ContentTag.Source.MANUAL
            assignment.status = ContentTag.Status.ACCEPTED
            assignment.save(update_fields=["source", "status"])
    return tags


@transaction.atomic
def rename_tag(owner, tag_id, value):
    tag = Tag.objects.select_for_update().get(pk=tag_id, owner=owner)
    name = normalize_name(value)
    slug = _slug_for(name)
    collision = Tag.objects.filter(owner=owner, slug=slug).exclude(pk=tag.pk).first()
    if collision:
        if collision.name.casefold() == name.casefold():
            raise ValidationError("A tag with that name already exists.")
        suffix = hashlib.sha256(name.casefold().encode()).hexdigest()[:10]
        slug = f"{slug[:53]}-{suffix}"
        if Tag.objects.filter(owner=owner, slug=slug).exclude(pk=tag.pk).exists():
            raise ValidationError("A tag with that name already exists.")
    tag.name, tag.slug = name, slug
    tag.save(update_fields=["name", "slug"])
    return tag


@transaction.atomic
def merge_tags(owner, source_id, target_id):
    if source_id == target_id:
        raise ValidationError("Choose a different tag to merge into.")
    locked = list(
        Tag.objects.select_for_update()
        .filter(owner=owner, pk__in=[source_id, target_id])
        .order_by("pk")
    )
    if len(locked) != 2:
        raise Tag.DoesNotExist
    source, target = (
        next(tag for tag in locked if tag.pk == pk) for pk in (source_id, target_id)
    )
    assignments = list(
        ContentTag.objects.select_for_update().filter(tag=source).order_by("pk")
    )
    for assignment in assignments:
        duplicate = ContentTag.objects.filter(
            tag=target,
            content_type=assignment.content_type,
            object_id=assignment.object_id,
        ).first()
        if duplicate:
            if assignment.source == ContentTag.Source.MANUAL:
                duplicate.source = ContentTag.Source.MANUAL
                duplicate.save(update_fields=["source"])
            assignment.delete()
        else:
            assignment.tag = target
            assignment.save(update_fields=["tag"])
    source.delete()
    return target


@transaction.atomic
def delete_tag(owner, tag_id):
    tag = Tag.objects.select_for_update().get(pk=tag_id, owner=owner)
    tag.delete()


def suggestions(owner, query, *, limit=10):
    query = " ".join(unicodedata.normalize("NFKC", query).split())
    if len(query) < 1:
        return Tag.objects.none()
    return Tag.objects.filter(owner=owner, name__icontains=query).order_by(
        "name", "pk"
    )[:limit]


def tags_for_object(owner, obj, *, manual_only=False):
    content_type = _content_type_for(obj)
    assignments = ContentTag.objects.filter(
        tag__owner=owner,
        content_type=content_type,
        object_id=obj.pk,
        status=ContentTag.Status.ACCEPTED,
    )
    if manual_only:
        assignments = assignments.filter(source=ContentTag.Source.MANUAL)
    return list(Tag.objects.filter(assignments__in=assignments).order_by("name", "pk"))


def tags_for_objects(owner, objects):
    objects = list(objects)
    if not objects:
        return {}
    content_type = _content_type_for(objects[0])
    rows = (
        ContentTag.objects.filter(
            tag__owner=owner,
            content_type=content_type,
            object_id__in=[obj.pk for obj in objects],
            status=ContentTag.Status.ACCEPTED,
        )
        .select_related("tag")
        .order_by("tag__name", "tag_id")
    )
    result = {obj.pk: [] for obj in objects}
    for row in rows:
        result[row.object_id].append(row.tag)
    return result


def filter_topics(queryset, owner, slugs):
    """Apply AND semantics using one indexed EXISTS predicate per selected slug."""
    slugs = list(dict.fromkeys(slugs))
    if not slugs:
        return queryset
    tag_ids = list(
        Tag.objects.filter(owner=owner, slug__in=slugs).values_list("slug", flat=True)
    )
    if len(tag_ids) != len(slugs):
        return queryset.none()
    content_type = ContentType.objects.get_for_model(Topic)
    for slug in slugs:
        assignment = ContentTag.objects.filter(
            content_type=content_type,
            object_id=OuterRef("pk"),
            tag__owner=owner,
            tag__slug=slug,
            status=ContentTag.Status.ACCEPTED,
        )
        queryset = queryset.filter(Exists(assignment))
    return queryset


def filter_entries(queryset, owner, slugs):
    """Filter live entries by all selected owner tags."""
    slugs = list(dict.fromkeys(slugs))
    if not slugs:
        return queryset
    if Tag.objects.filter(owner=owner, slug__in=slugs).count() != len(slugs):
        return queryset.none()
    content_type = ContentType.objects.get_for_model(Entry)
    for slug in slugs:
        assignment = ContentTag.objects.filter(
            content_type=content_type,
            object_id=OuterRef("pk"),
            tag__owner=owner,
            tag__slug=slug,
            status=ContentTag.Status.ACCEPTED,
        )
        queryset = queryset.filter(Exists(assignment))
    return queryset


def live_assignment_counts(owner):
    """Count only assignments whose topic or entry is still live."""
    topic_type = ContentType.objects.get_for_model(Topic)
    entry_type = ContentType.objects.get_for_model(Entry)
    live_topics = Topic.objects.filter(owner=owner).values("pk")
    live_entries = Entry.objects.filter(topic__owner=owner).values("pk")
    rows = (
        ContentTag.objects.filter(tag__owner=owner)
        .filter(
            Q(content_type=topic_type, object_id__in=live_topics)
            | Q(content_type=entry_type, object_id__in=live_entries),
            status=ContentTag.Status.ACCEPTED,
        )
        .values("tag_id")
        .annotate(total=Count("pk"))
    )
    return {row["tag_id"]: row["total"] for row in rows}
