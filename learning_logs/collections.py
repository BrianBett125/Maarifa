"""Owner-scoped collections and bookmarks for learner content."""

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max

from core.config import settings

from .models import Bookmark, Collection, CollectionItem, Entry, Topic


TARGET_MODELS = {'topic': Topic, 'entry': Entry}


def target_for(owner, kind, object_id):
    model = TARGET_MODELS.get(kind)
    if model is None:
        raise ValidationError('Unsupported collection item type.')
    lookup = {'pk': object_id, 'owner': owner} if model is Topic else {'pk': object_id, 'topic__owner': owner}
    return model.objects.select_related('topic').get(**lookup) if model is Entry else model.objects.get(**lookup)


def _target_type(kind):
    model = TARGET_MODELS.get(kind)
    if model is None:
        raise ValidationError('Unsupported collection item type.')
    return ContentType.objects.get_for_model(model)


def _max_depth():
    try:
        return max(1, int(settings.get('collections.max_depth', default=4)))
    except (TypeError, ValueError):
        return 4


def _collection_depth(parent):
    depth = 0
    while parent is not None:
        depth += 1
        parent = parent.parent
    return depth


def _subtree_height(collection):
    children = list(collection.children.all())
    return 1 + max((_subtree_height(child) for child in children), default=0)


@transaction.atomic
def create_collection(owner, name, parent=None):
    name = name.strip()
    if not name:
        raise ValidationError('A collection name is required.')
    if parent is not None:
        parent = Collection.objects.select_for_update().get(pk=parent.pk, owner=owner)
        if _collection_depth(parent) + 1 > _max_depth():
            raise ValidationError('Maximum collection depth reached.')
    max_position = Collection.objects.filter(owner=owner, parent=parent).aggregate(v=Max('position'))['v']
    position = (max_position if max_position is not None else -1) + 1
    return Collection.objects.create(owner=owner, name=name[:120], parent=parent, position=position)


@transaction.atomic
def move_collection(owner, collection_id, direction, parent_id=None):
    collection = Collection.objects.select_for_update().get(pk=collection_id, owner=owner)
    if direction in {'up', 'down'}:
        siblings = list(Collection.objects.select_for_update().filter(owner=owner, parent=collection.parent).order_by('position', 'pk'))
        index = next(i for i, sibling in enumerate(siblings) if sibling.pk == collection.pk)
        other_index = index - 1 if direction == 'up' else index + 1
        if 0 <= other_index < len(siblings):
            other = siblings[other_index]
            collection.position, other.position = other.position, collection.position
            collection.save(update_fields=['position'])
            other.save(update_fields=['position'])
        return collection
    if direction != 'into':
        raise ValidationError('Invalid collection move.')
    parent = Collection.objects.select_for_update().get(pk=parent_id, owner=owner)
    cursor = parent
    while cursor is not None:
        if cursor.pk == collection.pk:
            raise ValidationError('A collection cannot move beneath itself.')
        cursor = cursor.parent
    if _collection_depth(parent) + _subtree_height(collection) > _max_depth():
        raise ValidationError('Maximum collection depth reached.')
    collection.parent = parent
    max_position = Collection.objects.filter(owner=owner, parent=parent).aggregate(v=Max('position'))['v']
    collection.position = (max_position if max_position is not None else -1) + 1
    collection.save(update_fields=['parent', 'position'])
    return collection


@transaction.atomic
def add_item(owner, collection_id, kind, object_id):
    collection = Collection.objects.select_for_update().get(pk=collection_id, owner=owner)
    target = target_for(owner, kind, object_id)
    content_type = _target_type(kind)
    existing = CollectionItem.objects.filter(collection=collection, content_type=content_type, object_id=target.pk).first()
    if existing:
        return existing
    try:
        cap = max(1, int(settings.get('collections.max_items', default=500)))
    except (TypeError, ValueError):
        cap = 500
    if collection.items.count() >= cap:
        raise ValidationError('Collection item limit reached.')
    max_position = collection.items.aggregate(v=Max('position'))['v']
    position = (max_position if max_position is not None else -1) + 1
    return CollectionItem.objects.create(collection=collection, content_type=content_type, object_id=target.pk, position=position)


@transaction.atomic
def toggle_bookmark(owner, kind, object_id):
    target = target_for(owner, kind, object_id)
    content_type = _target_type(kind)
    row, created = Bookmark.objects.get_or_create(owner=owner, content_type=content_type, object_id=target.pk)
    if not created:
        row.delete()
        return False
    return True


def live_items(collection):
    rows = list(collection.items.select_related('content_type'))
    live = []
    for row in rows:
        kind = row.content_type.model
        try:
            row.target = target_for(collection.owner, kind, row.object_id)
        except (ValidationError, TARGET_MODELS.get(kind, Topic).DoesNotExist):
            continue
        live.append(row)
    return live
