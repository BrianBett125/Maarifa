import uuid

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from assessment.models import Card, Deck
from core.values import ScopeType, ValueType
from core.models import FeatureFlag, Setting
from core.rbac import assign_owner_role
from learning_logs.models import Bookmark, Collection, Entry, Topic
from learning_logs.tagging import get_or_create_tag
from api.authentication import issue_token
from api.models import ApiToken


@pytest.fixture(autouse=True)
def api_cache():
    with override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "api-g51-tests",
            },
        }
    ):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture
def api_enabled(db):
    for key in ("rest_api", "tags", "collections", "bookmarks", "flashcards", "search"):
        FeatureFlag.objects.update_or_create(
            key=key,
            defaults={"enabled": True, "rollout": {}, "description": "API test flag."},
        )
    cache.clear()


@pytest.fixture
def api_user(db, api_enabled):
    user = User.objects.create_user(
        username=f"api-{uuid.uuid4().hex[:10]}", password="strong-pass-123"
    )
    assign_owner_role(user)
    return user


@pytest.fixture
def other_api_user(db, api_enabled):
    user = User.objects.create_user(
        username=f"other-api-{uuid.uuid4().hex[:10]}", password="strong-pass-123"
    )
    assign_owner_role(user)
    return user


@pytest.fixture
def api_client(api_user):
    raw, digest, prefix = issue_token()
    ApiToken.objects.create(
        user=api_user,
        name="test client",
        key_hash=digest,
        prefix=prefix,
        scopes="write",
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
    return client


@pytest.fixture
def owned_content(api_user, other_api_user):
    topic = Topic.objects.create(owner=other_api_user, text="Private topic")
    entry = Entry.objects.create(
        topic=topic, title="Private note", body_markdown="Secret body"
    )
    tag = get_or_create_tag(other_api_user, "Private")
    collection = Collection.objects.create(
        owner=other_api_user, name="Private collection"
    )
    from django.contrib.contenttypes.models import ContentType

    bookmark = Bookmark.objects.create(
        owner=other_api_user,
        content_type=ContentType.objects.get_for_model(topic),
        object_id=topic.pk,
    )
    deck = Deck.objects.create(owner=other_api_user, name="Private deck")
    card = Card.objects.create(deck=deck, front_md="Question", back_md="Answer")
    return {
        "topic": topic,
        "entry": entry,
        "tag": tag,
        "collection": collection,
        "bookmark": bookmark,
        "deck": deck,
        "card": card,
    }


def set_user_limit(user, limit):
    Setting.objects.update_or_create(
        key="api.rate_limit_per_min",
        scope_type=ScopeType.USER,
        scope_id=user.pk,
        defaults={"value": limit, "value_type": ValueType.INT},
    )
